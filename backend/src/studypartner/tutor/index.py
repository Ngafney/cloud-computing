"""The tutor's search index: one small JSON file per lecture.

    users/{user_id}/lectures/{lecture_id}/embeddings.json
    {
      "version": 1, "model_id": "amazon.titan-embed-text-v2:0", "dims": 512,
      "built_at": "...", "source_hash": "...", "input_tokens": 1234, "estimated_cost_usd": 0.00002,
      "items": [{"slide_number": 3, "title": "...", "text_for_retrieval": "...", "vector": [0.0123, ...]}]
    }

Why a file and not a vector database: a lecture has at most 50 slides, so the
index stays under 300 KB, is read with one S3 request and is scored in memory
(see retrieval.py). OpenSearch would cost money every hour and is blocked in
the lab account anyway (SPEC section 5: "do not provision a dedicated vector
database until the application requires one").

When the embedding model cannot be used, the file is still written, without
vectors ("model_id": "", "vector": []). The tutor then searches the same text
by keyword, so it keeps working.

Building the index never fails a lecture: every error ends in a status on the
lecture record (`tutor_index_status`) and a log line.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import storage as keys
from ..config import Config
from ..errors import BudgetExceeded, ProcessingError, TransientError
from ..util import log_event, now_iso

INDEX_VERSION = 1
INDEX_FILENAME = "embeddings.json"
VECTOR_DECIMALS = 4     # 512 numbers x ~8 characters: about 4 KB per slide

STATUS_READY = "ready"                  # text and vectors
STATUS_KEYWORD_ONLY = "keyword_only"    # text only: the embedding model could not be used
STATUS_BUILDING = "building"            # requested by the API, the processing function is on it
STATUS_FAILED = "failed"

# Slides without teaching content are left out of the index (set by the slide
# explainer; a slide without `slide_kind` is ordinary content).
NON_CONTENT_KINDS = frozenset({"title", "section", "filler"})


def index_key(user_id: str, lecture_id: str) -> str:
    return keys.lecture_prefix(user_id, lecture_id) + INDEX_FILENAME


# --- what goes into the index -------------------------------------------------------

def _one_line(value: Any) -> str:
    return " ".join(str(value or "").split())


def _is_notice(slide: dict) -> bool:
    """A slide that carries a "could not be explained" notice instead of content."""
    number = slide.get("slide_number")
    return (slide.get("title") == f"Slide {number}" and bool(slide.get("unreadable_notes"))
            and not any(slide.get(field) for field in
                        ("definitions", "formulas", "worked_examples", "key_takeaways", "questions")))


def is_indexable(slide: Any) -> bool:
    """Should this slide be searchable by the tutor?"""
    if not isinstance(slide, dict) or not isinstance(slide.get("slide_number"), int):
        return False
    if str(slide.get("slide_kind") or "content").lower() in NON_CONTENT_KINDS:
        return False
    return bool(_one_line(slide.get("explanation"))) and not _is_notice(slide)


def text_for_retrieval(slide: dict, max_chars: int = 1500) -> str:
    """The text that represents a slide in the index: what it is about, in few words.

    Title, the start of the explanation, the key takeaways, the definitions and
    what each formula means. Whole explanations are not embedded: the opening
    plus the takeaways carry the topic, and shorter input is cheaper.
    """
    parts = [_one_line(slide.get("title"))]
    explanation = _one_line(slide.get("explanation"))
    if explanation:
        parts.append(explanation[:600])
    takeaways = [_one_line(item) for item in slide.get("key_takeaways") or []]
    if any(takeaways):
        parts.append("Key takeaways: " + " | ".join(t for t in takeaways if t))
    definitions = [f"{_one_line(d.get('term'))}: {_one_line(d.get('definition'))}"
                   for d in slide.get("definitions") or [] if isinstance(d, dict)]
    if definitions:
        parts.append("Definitions: " + " | ".join(definitions))
    formulas = [_one_line(f.get("meaning")) or _one_line(f.get("latex"))
                for f in slide.get("formulas") or [] if isinstance(f, dict)]
    if any(formulas):
        parts.append("Formulas: " + " | ".join(f for f in formulas if f))
    visual = _one_line(slide.get("visual_description"))
    if visual:
        parts.append("Visual: " + visual[:200])
    text = "\n".join(part for part in parts if part)
    return text[:max_chars].rstrip()


def index_entries(slides: List[Any], max_chars: int) -> List[dict]:
    """Index rows (without vectors) for the slides worth searching, in slide order."""
    entries = []
    for slide in slides:
        if not is_indexable(slide):
            continue
        text = text_for_retrieval(slide, max_chars)
        if text:
            entries.append({"slide_number": int(slide["slide_number"]),
                            "title": _one_line(slide.get("title"))[:200], "text_for_retrieval": text})
    entries.sort(key=lambda entry: entry["slide_number"])
    return entries


def _source_hash(entries: List[dict]) -> str:
    payload = json.dumps([[e["slide_number"], e["text_for_retrieval"]] for e in entries],
                         ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# --- reading --------------------------------------------------------------------------

def has_vectors(document: Optional[dict], cfg: Config) -> bool:
    """True when the index holds embeddings made with the currently configured model."""
    if not document or document.get("model_id") != cfg.embedding_model_id:
        return False
    if int(document.get("dims") or 0) != cfg.embedding_dimensions:
        return False
    items = document.get("items") or []
    return all(len(item.get("vector") or []) == cfg.embedding_dimensions for item in items)


def clean_index(document: Any) -> Optional[dict]:
    """Validate a stored index; None for anything that is not one."""
    if not isinstance(document, dict) or not isinstance(document.get("items"), list):
        return None
    items = [item for item in document["items"]
             if isinstance(item, dict) and isinstance(item.get("slide_number"), int)
             and isinstance(item.get("text_for_retrieval"), str)]
    return {**document, "items": items}


def load_index(storage: Any, user_id: str, lecture_id: str) -> Optional[dict]:
    try:
        found = storage.get_json(index_key(user_id, lecture_id))
    except ValueError:      # not JSON: treat as missing, it will be rebuilt
        return None
    return clean_index(found[0]) if found else None


def load_slides(storage: Any, user_id: str, lecture_id: str) -> List[dict]:
    """Every stored slide explanation of a lecture, in slide order."""
    slide_keys = sorted(key for key in storage.list_keys(keys.slides_prefix(user_id, lecture_id))
                        if keys.slide_number_from_key(key) is not None)
    slides = [slide for slide in storage.get_json_many(slide_keys) if isinstance(slide, dict)]
    slides.sort(key=lambda slide: slide.get("slide_number") or 0)
    return slides


# --- the status on the lecture record -------------------------------------------------

def set_index_state(repo: Any, user_id: str, lecture_id: str, status: str,
                    details: Optional[dict] = None,
                    only_if: Optional[Callable[[dict], bool]] = None) -> Optional[dict]:
    """Record `tutor_index_status` (and details) on the lecture. None if the lecture is gone.

    Written directly instead of through `update_lecture` so that `updated_at`
    does not change: asking the tutor a question must not push an old lecture
    to the top of "recently updated".
    """
    def mutate(doc: dict) -> Any:
        if only_if is not None and not only_if(doc):
            return False
        doc["tutor_index_status"] = status
        info = dict(doc.get("tutor_index") or {})
        info.update(details or {})
        doc["tutor_index"] = info
        return True

    return repo._update(keys.lecture_key(user_id, lecture_id), mutate)


def request_build(repo: Any, invoker: Any, lecture: dict, *, now: float, has_index: bool,
                  min_interval_s: float = 600.0) -> bool:
    """Ask the processing function to (re)build a lecture's index. Returns True if it was asked.

    At most one request per lecture every `min_interval_s`, however many
    questions arrive meanwhile: the request time is stored on the lecture with
    a conditional write, so only one caller wins.
    """
    if invoker is None:
        return False
    user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]

    def not_asked_recently(doc: dict) -> bool:
        asked = float((doc.get("tutor_index") or {}).get("requested_at") or 0)
        return now - asked >= min_interval_s

    if not not_asked_recently(lecture):
        return False
    status = lecture.get("tutor_index_status") if has_index else STATUS_BUILDING
    saved = set_index_state(repo, user_id, lecture_id, status or STATUS_BUILDING,
                            {"requested_at": round(now, 3)}, only_if=not_asked_recently)
    if saved is None:
        return False
    try:
        invoker.send({"type": "embed", "user_id": user_id, "lecture_id": lecture_id})
    except Exception as exc:    # the tutor still answers (keyword search); try again after the interval
        log_event("tutor_index_request_failed", lecture_id=lecture_id, error=type(exc).__name__)
        return False
    log_event("tutor_index_requested", lecture_id=lecture_id)
    return True


# --- building -------------------------------------------------------------------------

def build_index(storage: Any, repo: Any, bedrock: Any, cfg: Config, user_id: str, lecture_id: str, *,
                slides: Optional[List[dict]] = None, deadline: Optional[float] = None) -> Dict[str, Any]:
    """Build (or refresh) the index of one completed lecture. Returns a small summary.

    Safe to run twice: when the slides and the embedding model are unchanged,
    the existing vectors are kept and nothing is paid for again.
    """
    lecture = repo.get_lecture(user_id, lecture_id)
    if lecture is None:
        return {"status": "gone"}
    if lecture.get("status") != "completed":
        return {"status": "not_ready"}
    if slides is None:
        slides = load_slides(storage, user_id, lecture_id)
    entries = index_entries(slides, cfg.tutor_index_text_chars)
    source_hash = _source_hash(entries)
    key = index_key(user_id, lecture_id)

    existing = load_index(storage, user_id, lecture_id)
    if existing and existing.get("source_hash") == source_hash and has_vectors(existing, cfg):
        _record(repo, storage, key, user_id, lecture_id, STATUS_READY, existing, reused=True)
        return {"status": STATUS_READY, "items": len(entries), "reused": True, "cost_usd": 0.0}

    vectors: Optional[List[List[float]]] = None
    reason: Optional[str] = None
    usage = {"input_tokens": 0, "cost_usd": 0.0, "latency_ms": 0, "retries": 0}
    if entries:
        try:
            result = bedrock.embed_texts([entry["text_for_retrieval"] for entry in entries],
                                         deadline=deadline)
            vectors = [[round(value, VECTOR_DECIMALS) for value in vector] for vector in result.vectors]
            usage = {"input_tokens": result.input_tokens, "cost_usd": result.cost_usd,
                     "latency_ms": result.latency_ms, "retries": result.retries}
        except BudgetExceeded:
            reason = "budget_exceeded"
        except ProcessingError as exc:      # model not enabled / not allowed / request rejected
            reason = exc.reason
        except TransientError:              # throttled or out of time: a later request tries again
            reason = "transient_error"
    else:
        vectors = []

    with_vectors = vectors is not None
    document = {
        "version": INDEX_VERSION,
        "model_id": cfg.embedding_model_id if with_vectors else "",
        "dims": cfg.embedding_dimensions if with_vectors else 0,
        "built_at": now_iso(),
        "source_hash": source_hash,
        "input_tokens": usage["input_tokens"],
        "estimated_cost_usd": usage["cost_usd"],
        "items": [{**entry, "vector": vectors[position] if with_vectors else []}
                  for position, entry in enumerate(entries)],
    }
    storage.put_json(key, document)
    status = STATUS_READY if with_vectors else STATUS_KEYWORD_ONLY
    _record(repo, storage, key, user_id, lecture_id, status, document, reason=reason)
    log_event("tutor_index_built", lecture_id=lecture_id, status=status, items=len(entries),
              skipped_slides=len(slides) - len(entries), model_id=document["model_id"],
              dims=document["dims"], reason=reason, **usage)
    return {"status": status, "items": len(entries), "reused": False, "reason": reason, **usage}


def _record(repo: Any, storage: Any, key: str, user_id: str, lecture_id: str, status: str,
            document: dict, reason: Optional[str] = None, reused: bool = False) -> None:
    details = {
        "built_at": document.get("built_at"), "model_id": document.get("model_id") or "",
        "dims": int(document.get("dims") or 0), "items": len(document.get("items") or []),
        "input_tokens": int(document.get("input_tokens") or 0),
        "estimated_cost_usd": float(document.get("estimated_cost_usd") or 0.0),
        "reason": reason,
    }
    if set_index_state(repo, user_id, lecture_id, status, details) is None and not reused:
        storage.delete(key)     # the lecture was deleted while we worked: leave nothing behind


def build_index_safely(storage: Any, repo: Any, bedrock: Any, cfg: Config, user_id: str,
                       lecture_id: str, **kwargs: Any) -> Tuple[str, Optional[dict]]:
    """`build_index` that cannot raise: a broken index must never fail or re-run a lecture."""
    try:
        summary = build_index(storage, repo, bedrock, cfg, user_id, lecture_id, **kwargs)
        return summary["status"], summary
    except Exception as exc:
        log_event("tutor_index_failed", lecture_id=lecture_id, error=type(exc).__name__)
        try:
            set_index_state(repo, user_id, lecture_id, STATUS_FAILED,
                            {"reason": type(exc).__name__, "failed_at": now_iso()})
        except Exception:
            pass
        return STATUS_FAILED, None
