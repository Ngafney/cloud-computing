#!/usr/bin/env python3
"""Single-slide Bedrock test (SPEC.md section 20, steps 3 and 4).

Renders ONE page of a PDF, sends it to Amazon Bedrock with the same prompt the
app uses, and prints the explanation, token usage, latency and estimated cost.
One run costs a fraction of a cent.

    python scripts/bedrock_smoke_test.py path/to/lecture.pdf --page 1
    python scripts/bedrock_smoke_test.py lecture.pdf --page 3 --mode text
    python scripts/bedrock_smoke_test.py lecture.pdf --model-id amazon.nova-lite-v1:0 --profile studypartner

Needs: pip install -r scripts/requirements.txt   and AWS credentials (CloudShell has them).
"""
from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402

_common.use_backend_code()

ACCESS_HINT = """Bedrock refused the request (access denied). Things to check:
  1. Bedrock console -> Model catalog -> Amazon Nova Lite: is the model available/enabled in {region}?
  2. Does your role allow the action bedrock:InvokeModel?
  3. "{model}" may be an inference profile that routes to other US regions. A lab account
     can block that. Try the direct model instead:  --model-id amazon.nova-lite-v1:0"""
NOT_FOUND_HINT = """Bedrock does not know the model "{model}" in {region}. Things to check:
  - Spelling. Common IDs: us.amazon.nova-lite-v1:0 (inference profile), amazon.nova-lite-v1:0 (direct).
  - The region (--region). This project uses us-east-1."""
VALIDATION_HINT = """Bedrock rejected the request for model "{model}".
  - If the message mentions "on-demand throughput", use the inference profile instead:
        --model-id us.amazon.nova-lite-v1:0
  - If it mentions the image or the input, try --mode text or a smaller --image-max-px."""
THROTTLE_HINT = """Bedrock is throttling requests (the account's quota is low or busy).
Wait a minute and run the command again."""


def explain_failure(exc: BaseException, model: str, region: str) -> str:
    hint = _common.credential_hint(exc)
    if hint:
        return hint
    cause = _common.root_cause(exc)
    code = _common.aws_error_code(cause)
    detail = f"\n\nAWS said: {code}: {cause}" if code else f"\n\nDetails: {type(cause).__name__}: {cause}"
    if code == "AccessDeniedException":
        return ACCESS_HINT.format(model=model, region=region) + detail
    if code == "ResourceNotFoundException":
        return NOT_FOUND_HINT.format(model=model, region=region) + detail
    if code == "ValidationException":
        return VALIDATION_HINT.format(model=model, region=region) + detail
    if code in ("ThrottlingException", "TooManyRequestsException", "ServiceQuotaExceededException"):
        return THROTTLE_HINT + detail
    return "The Bedrock call failed." + detail


def main() -> int:
    parser = argparse.ArgumentParser(description="Explain one PDF page with Amazon Bedrock and show cost/latency.")
    parser.add_argument("pdf", help="path to a lecture PDF")
    parser.add_argument("--page", type=int, default=1, help="page number, starting at 1 (default: 1)")
    parser.add_argument("--mode", choices=["multimodal", "text"], default="multimodal",
                        help="multimodal = send the slide image + text (default); text = text only")
    parser.add_argument("--model-id", default=None, help="Bedrock model or inference profile ID")
    parser.add_argument("--image-max-px", type=int, default=None, help="longest side of the slide image (default 1024)")
    parser.add_argument("--max-tokens", type=int, default=None, help="output token limit (default 2000)")
    parser.add_argument("--save-image", default=None, help="also save the rendered slide image to this file")
    parser.add_argument("--raw", action="store_true", help="print the model's raw reply as well")
    _common.add_aws_arguments(parser)
    args = parser.parse_args()

    try:
        from studypartner import pdf as pdf_tools
        from studypartner import prompts, validation
        from studypartner.bedrock import BedrockClient
        from studypartner.config import Config
        from studypartner.errors import InvalidModelOutput, PdfError
    except ImportError as exc:
        _common.fail(f"{exc}\nInstall the script requirements first:  pip install -r scripts/requirements.txt")

    defaults = Config()
    model_id = args.model_id or defaults.bedrock_model_id
    cfg = dataclasses.replace(
        defaults, region=args.region, bedrock_model_id=model_id, text_model_id=model_id,
        image_max_px=args.image_max_px or defaults.image_max_px,
        slide_max_output_tokens=args.max_tokens or defaults.slide_max_output_tokens,
        bedrock_max_retries=2,
    )

    path = Path(args.pdf)
    if not path.is_file():
        _common.fail(f"File not found: {path}")
    try:
        document = pdf_tools.open_pdf(path.read_bytes())
    except PdfError as exc:
        _common.fail(exc.user_message)
    if not 1 <= args.page <= document.page_count:
        _common.fail(f"--page must be between 1 and {document.page_count} for this PDF.")

    page = document[args.page - 1]
    text = pdf_tools.extract_text(page)
    complexity = pdf_tools.analyse_page(page, text)
    image = None
    if args.mode == "multimodal":
        image = pdf_tools.render_page_jpeg(page, cfg.image_max_px, cfg.jpeg_quality)
        if args.save_image:
            Path(args.save_image).write_bytes(image)

    print(f"PDF            : {path.name} ({document.page_count} pages)")
    print(f"Page           : {args.page}")
    print(f"Mode           : {args.mode}")
    print(f"Model          : {model_id}  (region {args.region})")
    print(f"Extracted text : {len(text)} characters")
    if image is not None:
        print(f"Slide image    : {len(image) / 1024:.0f} KB JPEG, longest side <= {cfg.image_max_px} px")
    print(f"Hybrid score   : {complexity.score} ({', '.join(complexity.reasons) or 'plain text slide'}) -> "
          f"hybrid mode would use {'multimodal' if complexity.needs_multimodal(cfg.hybrid_threshold) else 'text'}")
    print("\nCalling Amazon Bedrock ...")

    session = _common.make_session(args.profile, args.region)
    try:
        from botocore.config import Config as BotoConfig

        runtime = session.client("bedrock-runtime", config=BotoConfig(
            retries={"max_attempts": 1, "mode": "standard"}, read_timeout=cfg.bedrock_read_timeout_s))
        messages = prompts.build_slide_messages(
            slide_number=args.page, total_slides=document.page_count, lecture_title=path.stem,
            slide_text=text, image_jpeg=image, max_text_chars=cfg.slide_text_max_chars)
        # repo=None: no spend guard and no metrics store, just one call.
        result = BedrockClient(cfg, repo=None, client=runtime).converse(
            model_id=model_id, system=prompts.SLIDE_SYSTEM_PROMPT, messages=messages,
            max_tokens=cfg.slide_max_output_tokens)
    except Exception as exc:
        _common.fail(explain_failure(exc, model_id, args.region))

    print("\n" + "=" * 78)
    try:
        slide = validation.parse_slide(result.text, args.page, args.mode)
    except InvalidModelOutput as exc:
        slide = None
        print(f"The model replied, but not with usable JSON ({exc}). Raw reply:\n")
        print(result.text)
    if slide is not None:
        print(f"TITLE: {slide['title']}\n")
        print(slide["explanation"])
        if slide["definitions"]:
            print("\nDEFINITIONS")
            for item in slide["definitions"]:
                print(f"  - {item['term']}: {item['definition']}")
        if slide["formulas"]:
            print("\nFORMULAS")
            for item in slide["formulas"]:
                print(f"  - {item['latex']}  ({item['meaning']})")
        if slide["worked_examples"]:
            print("\nWORKED EXAMPLES")
            for item in slide["worked_examples"]:
                print(f"  - [{item['source']}] {item['title']}: {item['problem']} -> {item['answer']}")
        if slide["key_takeaways"]:
            print("\nKEY TAKEAWAYS")
            for item in slide["key_takeaways"]:
                print(f"  - {item}")
        if slide["visual_description"]:
            print(f"\nVISUAL: {slide['visual_description']}")
        if slide["unreadable_notes"]:
            print(f"\nUNREADABLE / AMBIGUOUS: {slide['unreadable_notes']}")
        if args.raw:
            print("\nRAW REPLY\n" + result.text)
    print("=" * 78)

    print("\nRecord these numbers in PROGRESS.md:")
    print(f"  Input tokens   : {result.input_tokens}")
    print(f"  Output tokens  : {result.output_tokens}")
    print(f"  Latency        : {result.latency_ms} ms")
    print(f"  Stop reason    : {result.stop_reason}")
    print(f"  Estimated cost : ${result.cost_usd:.6f}  "
          f"(at ${cfg.price_input_per_1k_usd}/1K input and ${cfg.price_output_per_1k_usd}/1K output tokens;")
    print("                   verify the prices on https://aws.amazon.com/bedrock/pricing/)")
    print(f"  30 slides at this rate: about ${result.cost_usd * 30:.4f} and "
          f"{result.latency_ms * 30 / 1000:.0f} s of model time (the study guide adds one larger call).")
    if result.stop_reason == "max_tokens":
        print("\nNote: the reply hit the output token limit. Consider a higher --max-tokens.")
    return 0 if slide is not None else 2


if __name__ == "__main__":
    sys.exit(main())
