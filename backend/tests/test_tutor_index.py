"""Embeddings through the Bedrock wrapper, and the per-lecture search index (build, lazy build, failures)."""
import json

import pytest

from conftest import make_pdf
from fakes import FakeBedrockRuntime, FakeContext, client_error
from studypartner import storage as keys
from studypartner.bedrock import BedrockClient, estimate_embedding_cost
from studypartner.config import Config
from studypartner.errors import BudgetExceeded, ProcessingError, TransientError
from studypartner.tutor import index as tutor_index
from studypartner.util import today_utc
from tutor_fakes import (add_lecture, api, bedrock_runtime, build_index, fake_embedding,  # noqa: F401
                         make_slide, stochastic_slides, tutor)

USER = "33333333-3333-4333-8333-333333333333"
COURSE = "44444444-4444-4444-8444-444444444444"


# --- the Bedrock wrapper -------------------------------------------------------------------

def test_embeddings_use_the_titan_request_shape_and_count_tokens_and_cost(bedrock, bedrock_runtime, repo, cfg):
    result = bedrock.embed_texts(["Markov chains are memoryless.", "Poisson arrivals."])
    assert len(result.vectors) == 2 and all(len(vector) == 512 for vector in result.vectors)
    assert result.vectors[0] == pytest.approx(fake_embedding("Markov chains are memoryless."))
    assert result.model_id == cfg.embedding_model_id == "amazon.titan-embed-text-v2:0"
    assert result.dimensions == 512 and result.retries == 0 and result.latency_ms >= 0
    assert result.input_tokens == 7 + 4                       # what the model reported per text
    assert result.cost_usd == pytest.approx(11 / 1000 * 0.00002)

    request = bedrock_runtime.embedding_requests[0]
    assert request["modelId"] == "amazon.titan-embed-text-v2:0"
    assert request["contentType"] == "application/json" and request["accept"] == "application/json"
    assert json.loads(request["body"]) == {
        "inputText": "Markov chains are memoryless.", "dimensions": 512, "normalize": True}
    # The cost reaches the daily spend guard: once for the whole list, not once per text.
    assert repo.get_daily_spend(today_utc()) == pytest.approx(result.cost_usd)
    assert repo.storage.get_json(keys.db_spend_key(today_utc()))[0]["model_invocations"] == 1
    assert bedrock_runtime.requests == []                     # no chat-model call was made


def test_embedding_price_and_model_are_configurable(repo, bedrock_runtime):
    cfg = Config.from_env({"EMBEDDING_MODEL_ID": "cohere.embed-v4", "EMBEDDING_DIMENSIONS": "256",
                           "PRICE_EMBEDDING_PER_1K_USD": "0.0001", "TUTOR_DAILY_LIMIT": "5",
                           "TUTOR_MAX_OUTPUT_TOKENS": "400", "TUTOR_TOP_K": "4", "TUTOR_MIN_SIMILARITY": "0.3"})
    assert (cfg.tutor_daily_limit, cfg.tutor_max_output_tokens, cfg.tutor_top_k) == (5, 400, 4)
    assert cfg.tutor_min_similarity == 0.3
    assert estimate_embedding_cost(2000, cfg) == pytest.approx(0.0002)
    result = BedrockClient(cfg, repo, client=bedrock_runtime).embed_texts(["hello world"])
    assert len(result.vectors[0]) == 256 and bedrock_runtime.embedding_requests[0]["modelId"] == "cohere.embed-v4"
    defaults = Config()
    assert defaults.price_embedding_per_1k_usd == 0.00002 and defaults.tutor_daily_limit == 30
    assert Config.from_env({"TUTOR_DAILY_LIMIT": "junk"}).tutor_daily_limit == 30


def test_a_missing_token_count_is_estimated_instead_of_counted_as_free(bedrock, bedrock_runtime):
    bedrock_runtime.report_token_count = False
    assert bedrock.embed_texts(["x" * 400]).input_tokens == 100


def test_the_budget_guard_also_stops_embeddings(bedrock, bedrock_runtime, repo, cfg):
    repo.add_daily_spend(today_utc(), cfg.daily_budget_usd)
    with pytest.raises(BudgetExceeded):
        bedrock.embed_texts(["anything"])
    assert bedrock_runtime.embedding_requests == []


def test_embedding_errors_are_retried_or_reported_like_chat_errors(cfg, repo, bedrock_runtime):
    sleeps = []
    bedrock = BedrockClient(cfg, repo, client=bedrock_runtime, sleep=sleeps.append, jitter=lambda: 1.0)
    bedrock_runtime.embedding_errors += [client_error("ThrottlingException", 429),
                                         client_error("ServiceUnavailableException", 503)]
    result = bedrock.embed_texts(["one"])
    assert result.retries == 2 and sleeps == [2.0, 4.0] and len(bedrock_runtime.embedding_requests) == 3

    bedrock_runtime.embedding_errors += [client_error("ThrottlingException", 429)] * 10
    with pytest.raises(TransientError):
        bedrock.embed_texts(["two"])
    assert len(bedrock_runtime.embedding_requests) == 3 + 1 + cfg.bedrock_max_retries

    bedrock_runtime.embedding_errors[:] = [client_error("AccessDeniedException", 403, message="arn:aws:secret")]
    with pytest.raises(ProcessingError) as error:
        bedrock.embed_texts(["three"])
    assert error.value.reason == "bedrock_AccessDeniedException" and "arn:aws" not in error.value.user_message


def test_texts_embedded_before_a_failure_are_still_paid_for(bedrock, bedrock_runtime, repo):
    bedrock_runtime.embedding_errors += [None, client_error("AccessDeniedException", 403)]
    with pytest.raises(ProcessingError):
        bedrock.embed_texts(["first text is fine", "second text is refused"])
    assert repo.get_daily_spend(today_utc()) == pytest.approx(4 / 1000 * 0.00002)


# --- what is indexed -----------------------------------------------------------------------

def test_retrieval_text_holds_the_topic_of_a_slide_and_is_trimmed():
    slide = make_slide(
        3, "Stationary distributions", "A stationary distribution does not change. " + "More detail. " * 200,
        key_takeaways=["Solve pi P = pi.", "It is a long-run average."],
        definitions=[{"term": "Ergodic", "definition": "every state can be reached"}],
        formulas=[{"latex": "\\pi P = \\pi", "meaning": "unchanged by one step", "variables": []},
                  {"latex": "x^2", "meaning": "", "variables": []}],
        visual_description="A two-state diagram.")
    text = tutor_index.text_for_retrieval(slide, 1500)
    assert text.startswith("Stationary distributions\nA stationary distribution does not change.")
    for expected in ("Key takeaways: Solve pi P = pi. | It is a long-run average.",
                     "Definitions: Ergodic: every state can be reached",
                     "Formulas: unchanged by one step | x^2", "Visual: A two-state diagram."):
        assert expected in text, expected
    assert len(text) <= 1500 and len(tutor_index.text_for_retrieval(slide, 200)) <= 200
    long_only = make_slide(1, "T", "word " * 2000)
    assert len(tutor_index.text_for_retrieval(long_only)) < 700             # only the opening is embedded


@pytest.mark.parametrize("kind,indexed", [
    ("title", False), ("section", False), ("filler", False), ("TITLE", False),
    ("content", True), ("incremental", True), (None, True), ("", True), ("something-new", True),
])
def test_only_content_slides_are_indexed(kind, indexed):
    slide = make_slide(2, "Markov chains", "A chain moves between states.")
    if kind is not None:
        slide["slide_kind"] = kind                            # a missing slide_kind means "content"
    assert tutor_index.is_indexable(slide) is indexed


def test_notice_slides_and_broken_documents_are_not_indexed():
    from studypartner.validation import notice_slide

    assert not tutor_index.is_indexable(notice_slide(4, "text", "*could not be generated*", "failed"))
    assert not tutor_index.is_indexable(make_slide(5, "Empty", ""))
    assert not tutor_index.is_indexable(None) and not tutor_index.is_indexable({"title": "no number"})
    entries = tutor_index.index_entries([make_slide(9, "Nine", "nine text"), None,
                                         make_slide(2, "Two", "two text", slide_kind="section"),
                                         make_slide(1, "One", "one text")], 1500)
    assert [entry["slide_number"] for entry in entries] == [1, 9]
    assert entries[0] == {"slide_number": 1, "title": "One", "text_for_retrieval": "One\none text"}


# --- building --------------------------------------------------------------------------------

def test_the_index_is_built_and_stored_compactly(tutor, repo, storage, s3, bedrock_runtime, cfg):
    lecture_id = add_lecture(repo, storage, USER, COURSE, "Stochastic Modeling", stochastic_slides())
    before = repo.get_lecture(USER, lecture_id)["updated_at"]
    summary = build_index(tutor, USER, lecture_id)
    assert summary["status"] == "ready" and summary["items"] == 4 and summary["reused"] is False
    assert summary["input_tokens"] > 0 and summary["cost_usd"] > 0

    document = s3.json(f"users/{USER}/lectures/{lecture_id}/embeddings.json")
    assert tutor_index.index_key(USER, lecture_id) == f"users/{USER}/lectures/{lecture_id}/embeddings.json"
    assert document["model_id"] == cfg.embedding_model_id and document["dims"] == 512
    assert document["version"] == 1 and document["built_at"] and document["input_tokens"] == summary["input_tokens"]
    assert [item["slide_number"] for item in document["items"]] == [2, 3, 4, 5]      # the title slide is skipped
    for item in document["items"]:
        assert set(item) == {"slide_number", "title", "text_for_retrieval", "vector"}
        assert len(item["vector"]) == 512 and len(item["text_for_retrieval"]) <= cfg.tutor_index_text_chars
        assert all(value == round(value, 4) for value in item["vector"])            # rounded floats
    assert document["items"][0]["title"] == "Markov chains"
    assert document["items"][1]["vector"] == pytest.approx(
        fake_embedding(document["items"][1]["text_for_retrieval"]), abs=1e-4)
    assert bedrock_runtime.embedded_texts() == [item["text_for_retrieval"] for item in document["items"]]
    assert len(s3.objects[tutor_index.index_key(USER, lecture_id)]["Body"]) < 4 * 6000   # ~4 KB per slide

    lecture = repo.get_lecture(USER, lecture_id)
    assert lecture["tutor_index_status"] == "ready"
    assert lecture["tutor_index"]["items"] == 4 and lecture["tutor_index"]["model_id"] == cfg.embedding_model_id
    assert lecture["tutor_index"]["built_at"] == document["built_at"] and lecture["tutor_index"]["reason"] is None
    assert lecture["updated_at"] == before and lecture["status"] == "completed"      # nothing else changed


def test_building_twice_costs_nothing_and_a_changed_slide_is_embedded_again(tutor, repo, storage, bedrock_runtime):
    lecture_id = add_lecture(repo, storage, USER, COURSE, "Lecture", stochastic_slides())
    build_index(tutor, USER, lecture_id)
    calls, spent = len(bedrock_runtime.embedding_requests), repo.get_daily_spend(today_utc())
    again = build_index(tutor, USER, lecture_id)
    assert again["reused"] is True and again["status"] == "ready" and again["cost_usd"] == 0
    assert len(bedrock_runtime.embedding_requests) == calls and repo.get_daily_spend(today_utc()) == spent

    storage.put_json(keys.slide_key(USER, lecture_id, 3), make_slide(3, "Stationary distributions", "Rewritten."))
    assert build_index(tutor, USER, lecture_id)["reused"] is False
    assert len(bedrock_runtime.embedding_requests) == calls + 4


def test_a_different_embedding_model_makes_the_old_vectors_unusable(tutor, repo, storage, cfg):
    lecture_id = add_lecture(repo, storage, USER, COURSE, "Lecture", stochastic_slides())
    build_index(tutor, USER, lecture_id)
    document = tutor_index.load_index(storage, USER, lecture_id)
    assert tutor_index.has_vectors(document, cfg)
    assert not tutor_index.has_vectors(document, Config(embedding_model_id="another-model"))
    assert not tutor_index.has_vectors(document, Config(embedding_dimensions=256))
    assert not tutor_index.has_vectors(None, cfg)


def test_without_the_embedding_model_a_keyword_only_index_is_written(tutor, repo, storage, s3, bedrock_runtime):
    bedrock_runtime.embeddings_enabled = False                # AccessDeniedException, like a locked-down account
    lecture_id = add_lecture(repo, storage, USER, COURSE, "Lecture", stochastic_slides())
    summary = build_index(tutor, USER, lecture_id)
    assert summary["status"] == "keyword_only" and summary["reason"] == "bedrock_AccessDeniedException"
    assert len(bedrock_runtime.embedding_requests) == 1       # stopped at the first refusal
    document = s3.json(tutor_index.index_key(USER, lecture_id))
    assert document["model_id"] == "" and document["dims"] == 0 and len(document["items"]) == 4
    assert all(item["vector"] == [] and item["text_for_retrieval"] for item in document["items"])
    lecture = repo.get_lecture(USER, lecture_id)
    assert lecture["tutor_index_status"] == "keyword_only" and lecture["status"] == "completed"
    assert lecture["tutor_index"]["reason"] == "bedrock_AccessDeniedException"


def test_budget_and_throttling_also_end_in_a_keyword_only_index(tutor, repo, storage, bedrock_runtime, cfg):
    lecture_id = add_lecture(repo, storage, USER, COURSE, "Lecture", stochastic_slides())
    bedrock_runtime.embedding_errors += [client_error("ThrottlingException", 429)] * 10
    assert build_index(tutor, USER, lecture_id)["reason"] == "transient_error"
    bedrock_runtime.embedding_errors.clear()
    repo.add_daily_spend(today_utc(), cfg.daily_budget_usd)
    assert build_index(tutor, USER, lecture_id)["reason"] == "budget_exceeded"
    assert repo.get_lecture(USER, lecture_id)["tutor_index_status"] == "keyword_only"


def test_unfinished_and_deleted_lectures_get_no_index(tutor, repo, storage, s3, bedrock_runtime):
    processing = add_lecture(repo, storage, USER, COURSE, "Busy", stochastic_slides(), status="processing")
    assert build_index(tutor, USER, processing)["status"] == "not_ready"
    assert build_index(tutor, USER, "55555555-5555-4555-8555-555555555555")["status"] == "gone"
    assert bedrock_runtime.embedding_requests == []

    doomed = add_lecture(repo, storage, USER, COURSE, "Doomed", stochastic_slides())
    real_invoke = bedrock_runtime.invoke_model

    def delete_meanwhile(**request):                          # the student deletes the lecture while it is embedded
        storage.delete_prefix(keys.lecture_prefix(USER, doomed))
        return real_invoke(**request)

    bedrock_runtime.invoke_model = delete_meanwhile
    build_index(tutor, USER, doomed)
    assert s3.keys(keys.lecture_prefix(USER, doomed)) == []   # no orphaned embeddings.json


def test_a_lecture_with_nothing_to_index_gets_an_empty_ready_index(tutor, repo, storage, s3, bedrock_runtime):
    lecture_id = add_lecture(repo, storage, USER, COURSE, "Only a cover",
                             [make_slide(1, "Welcome", "Cover slide.", slide_kind="title")])
    assert build_index(tutor, USER, lecture_id)["status"] == "ready"
    assert s3.json(tutor_index.index_key(USER, lecture_id))["items"] == []
    assert bedrock_runtime.embedding_requests == []


def test_a_corrupt_index_is_treated_as_missing(storage):
    storage.put(tutor_index.index_key(USER, "lec"), b"{not json", "application/json")
    assert tutor_index.load_index(storage, USER, "lec") is None
    storage.put_json(tutor_index.index_key(USER, "lec"), {"items": "nope"})
    assert tutor_index.load_index(storage, USER, "lec") is None
    storage.put_json(tutor_index.index_key(USER, "lec"), {"items": [{"slide_number": 1, "text_for_retrieval": "a"},
                                                                     {"slide_number": "x"}, "junk"]})
    assert tutor_index.load_index(storage, USER, "lec")["items"] == [{"slide_number": 1, "text_for_retrieval": "a"}]


# --- in the processing pipeline ----------------------------------------------------------------

def test_new_lectures_are_indexed_in_the_finalize_step(pipeline, course, s3, bedrock_runtime, capsys):
    client, course_id = course
    user_id = client.user["user_id"]
    lecture_id = pipeline.process(client, course_id, make_pdf(["text", "math", "text"]), title="Secret title")["lecture_id"]
    result = client.get(f"/lectures/{lecture_id}")[1]
    assert result["status"] == "completed"
    assert result["metrics"]["model_invocations"] == 4        # 3 slides + the guide: embeddings are not chat calls
    assert result["metrics"]["input_tokens"] == 4000
    assert "tutor_index_status" not in result                 # internal, not part of the Lecture object

    document = s3.json(tutor_index.index_key(user_id, lecture_id))
    assert [item["slide_number"] for item in document["items"]] == [1, 2, 3]
    assert all(len(item["vector"]) == 512 for item in document["items"])
    record = pipeline.processor.repo.get_lecture(user_id, lecture_id)
    assert record["tutor_index_status"] == "ready" and record["lease"] is None
    # The index is built after the study guide, and its (tiny) cost reaches the daily budget.
    assert len(bedrock_runtime.embedding_requests) == 3 and len(bedrock_runtime.guide_requests()) == 1
    assert pipeline.processor.repo.get_daily_spend(today_utc()) == pytest.approx(
        4 * 0.00018 + document["estimated_cost_usd"])

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    (built,) = [line for line in lines if line["event"] == "tutor_index_built"]
    assert built["lecture_id"] == lecture_id and built["status"] == "ready" and built["items"] == 3
    assert built["input_tokens"] == document["input_tokens"] and built["model_id"] == document["model_id"]
    events = [line["event"] for line in lines]
    assert events.index("tutor_index_built") > events.index("lecture_completed")
    assert "Secret title" not in json.dumps(lines) and "This slide introduces" not in json.dumps(lines)


def test_a_failing_index_build_never_fails_the_lecture(pipeline, course, s3, storage, bedrock_runtime, capsys):
    client, course_id = course
    user_id = client.user["user_id"]
    real_put = storage.put_json

    def broken_put(key, document, **kwargs):
        if key.endswith("embeddings.json"):
            raise RuntimeError("disk on fire: " + json.dumps(document)[:50])
        return real_put(key, document, **kwargs)

    storage.put_json = broken_put
    lecture_id = pipeline.process(client, course_id, make_pdf(["text", "text"]))["lecture_id"]
    assert client.get(f"/lectures/{lecture_id}/status")[1] == {
        "status": "completed", "slide_count": 2, "processed_slides": 2, "error_message": None,
        "queue_position": None}
    assert client.get(f"/lectures/{lecture_id}/study-guide")[0] == 200
    record = pipeline.processor.repo.get_lecture(user_id, lecture_id)
    assert record["tutor_index_status"] == "failed" and record["tutor_index"]["reason"] == "RuntimeError"
    assert record["attempts"] == {} and pipeline.lambda_client.pending == []       # no retry, no re-run
    assert tutor_index.index_key(user_id, lecture_id) not in s3.objects
    out = capsys.readouterr().out
    assert '"event":"tutor_index_failed"' in out and "disk on fire" not in out


def test_the_embedding_model_being_unavailable_does_not_fail_the_lecture(pipeline, course, bedrock_runtime):
    bedrock_runtime.embeddings_enabled = False
    client, course_id = course
    lecture_id = pipeline.process(client, course_id, make_pdf(["text"]))["lecture_id"]
    assert client.get(f"/lectures/{lecture_id}/status")[1]["status"] == "completed"
    record = pipeline.processor.repo.get_lecture(client.user["user_id"], lecture_id)
    assert record["tutor_index_status"] == "keyword_only"


def test_too_little_time_left_postpones_the_index_instead_of_risking_the_timeout(pipeline, course, bedrock_runtime):
    client, course_id = course
    lecture_id = pipeline.upload(client, course_id, make_pdf(["text"]))["lecture_id"]
    pipeline.start(client, lecture_id)
    pipeline.step()                                                              # the batch
    # Enough time for the study guide, then only 60 s left: no embedding call is started.
    pipeline.step(FakeContext(remaining_ms=[300_000, 300_000, 60_000]))
    assert client.get(f"/lectures/{lecture_id}/status")[1]["status"] == "completed"
    assert bedrock_runtime.embedding_requests == []
    record = pipeline.processor.repo.get_lecture(client.user["user_id"], lecture_id)
    assert record["tutor_index_status"] == "keyword_only" and record["tutor_index"]["reason"] == "transient_error"


def test_the_embed_message_builds_the_index_of_an_existing_lecture(processor, repo, storage, s3, bedrock_runtime,
                                                                   lambda_client):
    lecture_id = add_lecture(repo, storage, USER, COURSE, "Old lecture", stochastic_slides())
    message = {"type": "embed", "user_id": USER, "lecture_id": lecture_id}
    assert processor.handle(message, FakeContext()) == {"handled": 1}
    assert repo.get_lecture(USER, lecture_id)["tutor_index_status"] == "ready"
    assert len(s3.json(tutor_index.index_key(USER, lecture_id))["items"]) == 4
    assert bedrock_runtime.requests == [] and lambda_client.pending == []        # no chat calls, no chain
    calls = len(bedrock_runtime.embedding_requests)
    processor.handle(message, FakeContext())                                     # delivered twice: free
    assert len(bedrock_runtime.embedding_requests) == calls
    record = repo.get_lecture(USER, lecture_id)
    assert record["status"] == "completed" and record["lease"] is None and record["attempts"] == {}


def test_odd_embed_messages_are_harmless(processor, repo, storage, bedrock_runtime):
    assert processor.handle({"type": "embed", "user_id": "../../db", "lecture_id": "x"}, FakeContext()) == {"handled": 0}
    assert processor.handle({"type": "embed", "user_id": USER, "lecture_id": "missing"}, FakeContext()) == {"handled": 1}
    failed = add_lecture(repo, storage, USER, COURSE, "Failed", stochastic_slides(), status="failed")
    processor.handle({"type": "embed", "user_id": USER, "lecture_id": failed}, FakeContext())
    assert repo.get_lecture(USER, failed)["status"] == "failed" and "tutor_index_status" not in repo.get_lecture(USER, failed)
    assert bedrock_runtime.embedding_requests == []


def test_the_default_fake_has_no_embedding_model(cfg, repo):
    """Documents why the older pipeline tests keep their exact numbers (see fakes.FakeBedrockRuntime)."""
    with pytest.raises(ProcessingError):
        BedrockClient(cfg, repo, client=FakeBedrockRuntime()).embed_texts(["x"])
    assert repo.get_daily_spend(today_utc()) == 0
