"""POST /chat: the AI tutor (SPEC sections 2.7 and 6, "AI Tutor Pipeline").

    question -> check scope and ownership -> take one of today's question slots
             -> retrieve slides (embeddings, or keywords as a fallback)
             -> grounded prompt (+ at most one slide image) -> Bedrock
             -> validate the citations -> answer + metrics

The request runs inside the API function, so everything is bounded: one model
call, a short read timeout, at most a dozen slides in the prompt and a capped
answer length. Nothing about the conversation is stored: the browser keeps the
history and sends the last few turns along.
"""
from __future__ import annotations

import dataclasses
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import storage as keys
from ..bedrock import BedrockClient
from ..config import Config
from ..errors import (ApiError, BadRequest, BudgetExceeded, InvalidModelOutput, LimitReached, NotFound,
                      ProcessingError, TransientError)
from ..util import is_valid_id, log_event, today_utc
from . import answer as answers
from . import index as tutor_index
from . import prompts, retrieval
from .answer import Citation, SourceRef
from .prompts import Source
from .usage import TutorUsage

MAX_SOURCES = 12                # slides in one prompt, whatever the question asks for
MAX_PREVIOUS_SLIDES = 4         # slides carried over from the previous answer
EMBEDDING_RETRY_S = 600.0       # after "embedding model unavailable": use keywords this long, then try again
INDEX_CACHE_SIZE = 64
BUDGET_CODE = "ai_budget_reached"
BUDGET_MESSAGE = (
    "Today's AI budget for StudyPartner has been used up, so the tutor is paused to protect the "
    "project's budget. Please try again tomorrow."
)


class Conflict(ApiError):
    status = 409
    code = "conflict"


class Unavailable(ApiError):
    status = 503
    code = "tutor_unavailable"


def tutor_model_config(cfg: Config) -> Config:
    """The Bedrock settings for a chat request: it must finish inside one 30 s API call."""
    return dataclasses.replace(cfg, bedrock_read_timeout_s=cfg.tutor_read_timeout_s,
                               bedrock_max_retries=cfg.tutor_max_retries)


# --- the request ---------------------------------------------------------------------

@dataclass(frozen=True)
class ChatRequest:
    question: str
    scope_type: str             # "lecture" or "course"
    scope_id: str
    history: List[dict] = field(default_factory=list)   # [{"role", "content", "citations": [(lecture_id, n)]}]


def _citation_pairs(value: Any) -> List[Citation]:
    pairs: List[Citation] = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and isinstance(item.get("lecture_id"), str) \
                and isinstance(item.get("slide_number"), int) and not isinstance(item["slide_number"], bool):
            pairs.append((item["lecture_id"], item["slide_number"]))
    return pairs[:MAX_SOURCES]


def parse_request(body: dict, cfg: Config) -> ChatRequest:
    """Validate the POST /chat body. Raises BadRequest with a message the student can act on."""
    question = body.get("question")
    if not isinstance(question, str) or not question.strip():
        raise BadRequest("'question' is required.")
    question = question.strip()
    if len(question) > cfg.tutor_max_question_chars:
        raise BadRequest(f"'question' must be at most {cfg.tutor_max_question_chars:,} characters.")

    scope = body.get("scope")
    if not isinstance(scope, dict) or scope.get("type") not in ("lecture", "course"):
        raise BadRequest("'scope' must be {\"type\": \"lecture\", \"lecture_id\": ...} or "
                         "{\"type\": \"course\", \"course_id\": ...}.")
    id_field = "lecture_id" if scope["type"] == "lecture" else "course_id"
    scope_id = scope.get(id_field)
    if not isinstance(scope_id, str) or not scope_id:
        raise BadRequest(f"'scope.{id_field}' is required.")

    raw_history = body.get("history")
    if raw_history is None:
        raw_history = []
    if not isinstance(raw_history, list):
        raise BadRequest("'history' must be a list of {role, content} turns.")
    history = []
    for turn in raw_history:
        if not isinstance(turn, dict) or turn.get("role") not in ("user", "assistant") \
                or not isinstance(turn.get("content"), str):
            raise BadRequest("Each 'history' turn needs a 'role' (\"user\" or \"assistant\") and text 'content'.")
        content = turn["content"].strip()[:cfg.tutor_history_chars]
        if content:
            history.append({"role": turn["role"], "content": content,
                            "citations": _citation_pairs(turn.get("citations"))})
    history = history[-cfg.tutor_history_turns:] if cfg.tutor_history_turns > 0 else []
    return ChatRequest(question=question, scope_type=scope["type"], scope_id=scope_id, history=history)


# --- retrieval results -----------------------------------------------------------------

@dataclass(eq=False)
class _LectureData:
    lecture: dict
    document: Optional[dict] = None             # the stored index, if there is one
    norms: Optional[List[float]] = None         # vector lengths, when the index has usable vectors
    slides: Optional[Dict[int, dict]] = None    # every slide explanation, when they had to be loaded
    items: List[dict] = field(default_factory=list)     # searchable text, when ranked by keyword


@dataclass
class Retrieved:
    sources: List[Source]
    mode: str
    outline: str = ""
    image: Optional[bytes] = None
    image_source: Optional[Source] = None
    embedding_tokens: int = 0
    embedding_cost_usd: float = 0.0
    named_slides: int = 0
    lectures: int = 0


class TutorService:
    def __init__(self, cfg: Config, storage: Any, repo: Any, bedrock: BedrockClient, invoker: Any = None,
                 clock: Callable[[], float] = time.time):
        """`bedrock` should be built with `tutor_model_config(cfg)`; `invoker` starts lazy index builds."""
        self.cfg = cfg
        self.storage = storage
        self.repo = repo
        self.bedrock = bedrock
        self.invoker = invoker
        self.usage = TutorUsage(repo)
        self._clock = clock
        self._embeddings_blocked_until = 0.0
        self._index_cache: Dict[Tuple[str, str], Tuple[str, dict, Optional[List[float]]]] = {}

    # --- entry point ---------------------------------------------------------
    def chat(self, user_id: str, body: dict) -> dict:
        request = parse_request(body, self.cfg)
        lectures, scope_label = self._resolve_scope(user_id, request)

        day = today_utc()
        used = self.usage.reserve(user_id, day, self.cfg.tutor_daily_limit)     # 429 when none is left
        answered = False
        try:
            deadline = time.monotonic() + self.cfg.tutor_time_budget_s
            started = time.perf_counter()
            found = self._retrieve(user_id, request, lectures, deadline)
            messages = prompts.build_tutor_messages(
                question=request.question, sources=found.sources, scope_label=scope_label,
                outline=found.outline, history=request.history, image_jpeg=found.image,
                image_slide=found.image_source, context_chars=self.cfg.tutor_context_chars,
                history_chars=self.cfg.tutor_history_chars)
            retrieval_ms = int((time.perf_counter() - started) * 1000)

            model_id = self.cfg.bedrock_model_id if found.image is not None else self.cfg.text_model_id
            result = self.bedrock.converse(
                model_id=model_id, system=prompts.TUTOR_SYSTEM_PROMPT, messages=messages,
                max_tokens=self.cfg.tutor_max_output_tokens, deadline=deadline)
            reply = answers.parse_reply(
                result.text,
                [SourceRef(s.lecture_id, s.lecture_title, s.slide_number) for s in found.sources],
                stop_reason=result.stop_reason)
            answered = True
        except BudgetExceeded:
            raise LimitReached(BUDGET_MESSAGE, code=BUDGET_CODE) from None
        except ProcessingError as exc:      # the chat model itself cannot be used
            log_event("tutor_failed", reason=exc.reason)
            raise Unavailable("The AI tutor is not available right now. Please tell the project owner.") from None
        except InvalidModelOutput:
            log_event("tutor_failed", reason="invalid_model_output")
            raise Unavailable("The tutor could not put an answer together this time. Please ask again.",
                              code="try_again") from None
        finally:
            if not answered:    # our problem, not the student's: the question does not count
                try:
                    self.usage.release(user_id, day)
                except Exception as exc:
                    log_event("tutor_usage_failed", stage="release", error=type(exc).__name__)

        titles = {lecture["lecture_id"]: lecture.get("title") or "" for lecture in lectures}
        cost = round(result.cost_usd + found.embedding_cost_usd, 8)
        usage = {
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "embedding_tokens": found.embedding_tokens,
            "retrieval_ms": retrieval_ms,
            "inference_ms": result.latency_ms,
            "estimated_cost_usd": cost,
            "retrieval_mode": found.mode,
            "retrieved_slides": len(found.sources),
            "image_attached": found.image is not None,
        }
        # SPEC section 13: numbers only. Never the question, the answer or a title.
        log_event("tutor_request", scope=request.scope_type, lectures=found.lectures,
                  named_slides=found.named_slides, history_turns=len(request.history),
                  citations=len(reply.citations), dropped_citations=reply.dropped_citations,
                  supported=reply.supported, json_reply=reply.was_json, stop_reason=result.stop_reason,
                  retries=result.retries, model_id=model_id, **usage)
        try:
            self.usage.record(
                user_id, day, retrieval_mode=found.mode, image_attached=found.image is not None,
                supported=reply.supported, estimated_cost_usd=cost,
                input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                embedding_tokens=found.embedding_tokens, retrieved_slides=len(found.sources),
                retrieval_ms=retrieval_ms, inference_ms=result.latency_ms)
        except Exception as exc:    # the answer is paid for: never lose it over bookkeeping
            log_event("tutor_usage_failed", stage="record", error=type(exc).__name__)

        return {
            "answer": reply.answer,
            "citations": [{"lecture_id": lecture_id, "lecture_title": titles.get(lecture_id, ""),
                           "slide_number": number} for lecture_id, number in reply.citations],
            "supported": reply.supported,
            "usage": usage,
            "remaining_today": max(0, self.cfg.tutor_daily_limit - used),
        }

    # --- scope and ownership -------------------------------------------------
    def _resolve_scope(self, user_id: str, request: ChatRequest) -> Tuple[List[dict], str]:
        """The completed lectures to search (oldest first) and a label for the prompt.

        Records are read from the caller's own prefix (`users/{user_id}/...`),
        so somebody else's course or lecture simply does not exist: 404.
        """
        if request.scope_type == "lecture":
            lecture = self.repo.get_lecture(user_id, request.scope_id) if is_valid_id(request.scope_id) else None
            if lecture is None:
                raise NotFound("Lecture not found.")
            if lecture.get("status") != "completed":
                raise Conflict("This lecture is not ready yet. The tutor can answer questions about it "
                               "as soon as it has been processed.", code="lecture_not_ready")
            return [lecture], f"one lecture, \"{lecture.get('title') or 'Untitled'}\""

        course = self.repo.get_course(user_id, request.scope_id) if is_valid_id(request.scope_id) else None
        if course is None:
            raise NotFound("Course not found.")
        lectures = [lecture for lecture in self.repo.list_lectures(user_id)
                    if lecture.get("course_id") == request.scope_id and lecture.get("status") == "completed"]
        if not lectures:
            raise Conflict("This course has no processed lectures yet. Upload a lecture and wait until "
                           "it is ready, then ask again.", code="tutor_not_ready")
        lectures.sort(key=lambda lecture: lecture.get("created_at") or "")
        lectures = lectures[-self.cfg.tutor_max_lectures:]      # the newest ones, still oldest first
        return lectures, f"the whole course \"{course.get('name') or 'Untitled'}\" ({len(lectures)} lectures)"

    # --- retrieval -----------------------------------------------------------
    def _retrieve(self, user_id: str, request: ChatRequest, lectures: List[dict],
                  deadline: Optional[float]) -> Retrieved:
        cfg, question = self.cfg, request.question
        data = self._load_indexes(user_id, lectures)
        vector, embedding_tokens, embedding_cost = self._embed_question(question, deadline)

        by_keyword = [entry for entry in data if vector is None or entry.norms is None]
        self._prepare_keyword_lectures(user_id, by_keyword, embeddings_work=vector is not None)

        semantic_items: List[tuple] = []
        keyword_documents: List[Tuple[str, int, str]] = []
        for entry in data:
            lecture_id = entry.lecture["lecture_id"]
            if entry in by_keyword:
                keyword_documents.extend((lecture_id, item["slide_number"], item["text_for_retrieval"])
                                         for item in entry.items)
            else:
                for item, norm in zip(entry.document["items"], entry.norms):
                    semantic_items.append((lecture_id, item["slide_number"], item["vector"], norm))
        semantic_lectures, keyword_lectures = len(data) - len(by_keyword), len(by_keyword)

        semantic_hits = retrieval.rank_semantic(vector, semantic_items) if semantic_items else []
        keyword_hits = retrieval.rank_keyword(question, keyword_documents) if keyword_documents else []

        previous = self._previous_citations(request.history, lectures)
        named = self._named_slides(question, lectures, previous,
                                   retrieval.lecture_order(semantic_hits, keyword_hits))
        carried = [pair for pair in previous if pair not in named][:MAX_PREVIOUS_SLIDES]
        anchors = named + carried
        ranked_budget = cfg.tutor_top_k if not named else max(2, cfg.tutor_top_k // 2)
        hits = retrieval.select_hits(
            semantic_hits, keyword_hits, top_k=ranked_budget + len(anchors),
            min_similarity=cfg.tutor_min_similarity, fallback_k=cfg.tutor_fallback_k,
            has_anchor=bool(anchors))
        ranked = [(hit.lecture_id, hit.slide_number) for hit in hits
                  if (hit.lecture_id, hit.slide_number) not in anchors][:ranked_budget]

        origins = [(pair, "named") for pair in named] + [(pair, "previous") for pair in carried] \
            + [(pair, "retrieved") for pair in ranked]
        sources = self._load_sources(user_id, data, origins[:MAX_SOURCES])

        found = Retrieved(
            sources=sources, mode=retrieval.retrieval_mode(semantic_lectures, keyword_lectures),
            outline=self._outline(data, request.scope_type),
            embedding_tokens=embedding_tokens, embedding_cost_usd=embedding_cost,
            named_slides=len(named), lectures=len(lectures))

        named_sources = [source for source in sources if source.origin == "named"]
        ranked_sources = [source for source in sources if source.origin == "retrieved"]
        candidate = named_sources[0] if named_sources else (ranked_sources[0] if ranked_sources else None)
        if candidate is not None and retrieval.should_attach_image(
                question, explicit_slide=bool(named_sources),
                top_hit_method=candidate.slide.get("processing_method")):
            found.image = self._render_slide(user_id, candidate.lecture_id, candidate.slide_number)
            found.image_source = candidate if found.image is not None else None
        return found

    def _load_indexes(self, user_id: str, lectures: List[dict]) -> List[_LectureData]:
        """Each lecture's stored index: one S3 read per lecture, in parallel, cached while unchanged."""
        entries = [_LectureData(lecture) for lecture in lectures]
        missing = []
        for entry in entries:
            lecture = entry.lecture
            built_at = (lecture.get("tutor_index") or {}).get("built_at")
            cached = self._index_cache.get((user_id, lecture["lecture_id"]))
            if cached and built_at and cached[0] == built_at and lecture.get("tutor_index_status") in (
                    tutor_index.STATUS_READY, tutor_index.STATUS_KEYWORD_ONLY):
                entry.document, entry.norms = cached[1], cached[2]
            else:
                missing.append(entry)
        if missing:
            def load(entry: _LectureData) -> Optional[dict]:
                return tutor_index.load_index(self.storage, user_id, entry.lecture["lecture_id"])

            with ThreadPoolExecutor(max_workers=min(8, len(missing))) as pool:
                documents = list(pool.map(load, missing))
            for entry, document in zip(missing, documents):
                if document is None:
                    continue
                entry.document = document
                if tutor_index.has_vectors(document, self.cfg):
                    entry.norms = [retrieval.vector_norm(item["vector"]) for item in document["items"]]
                if len(self._index_cache) >= INDEX_CACHE_SIZE:
                    self._index_cache.pop(next(iter(self._index_cache)))
                self._index_cache[(user_id, entry.lecture["lecture_id"])] = (
                    str(document.get("built_at") or ""), document, entry.norms)
        return entries

    def _prepare_keyword_lectures(self, user_id: str, entries: List[_LectureData], *,
                                  embeddings_work: bool) -> None:
        """Get the searchable text of lectures that cannot be ranked by embeddings.

        A lecture with an index uses the text stored in it. A lecture without
        one (processed before the tutor existed) has its slide explanations
        read directly, this once, and its index is requested in the background.
        An index without vectors is rebuilt as soon as embeddings work again.
        """
        now = self._clock()

        def prepare(entry: _LectureData) -> None:
            lecture_id = entry.lecture["lecture_id"]
            if entry.document is None:
                slides = tutor_index.load_slides(self.storage, user_id, lecture_id)
                entry.slides = {slide["slide_number"]: slide for slide in slides
                                if isinstance(slide.get("slide_number"), int)}
                entry.items = tutor_index.index_entries(slides, self.cfg.tutor_index_text_chars)
            else:
                entry.items = entry.document["items"]
            if entry.document is None or embeddings_work:
                try:
                    tutor_index.request_build(self.repo, self.invoker, entry.lecture, now=now,
                                              has_index=entry.document is not None)
                except Exception as exc:    # the question is still answered from keywords
                    log_event("tutor_index_request_failed", lecture_id=lecture_id, error=type(exc).__name__)

        if len(entries) <= 1:
            for entry in entries:
                prepare(entry)
            return
        with ThreadPoolExecutor(max_workers=min(4, len(entries))) as pool:
            list(pool.map(prepare, entries))

    def _embed_question(self, question: str, deadline: Optional[float]) -> Tuple[Optional[List[float]], int, float]:
        """(vector, tokens, cost), or (None, 0, 0.0) when keywords must be used instead."""
        if self._clock() < self._embeddings_blocked_until:
            return None, 0, 0.0
        try:
            result = self.bedrock.embed_texts([question], deadline=deadline)
            return result.vectors[0], result.input_tokens, result.cost_usd
        except BudgetExceeded:
            raise
        except ProcessingError as exc:      # model not enabled or not allowed: stop asking for a while
            self._embeddings_blocked_until = self._clock() + EMBEDDING_RETRY_S
            log_event("tutor_embeddings_unavailable", reason=exc.reason, retry_in_s=int(EMBEDDING_RETRY_S))
        except Exception as exc:            # throttled, timed out, ...: keywords for this question only
            log_event("tutor_embedding_skipped", error=type(exc).__name__)
        return None, 0, 0.0

    def _previous_citations(self, history: List[dict], lectures: List[dict]) -> List[Citation]:
        """The slides the tutor cited in its last answer, so "give me another example" has a subject."""
        last = next((turn for turn in reversed(history) if turn["role"] == "assistant"), None)
        if last is None:
            return []
        counts = {lecture["lecture_id"]: int(lecture.get("slide_count") or 0) for lecture in lectures}
        cited = [(lecture_id, number) for lecture_id, number in last.get("citations") or []
                 if 1 <= number <= counts.get(lecture_id, 0)]
        if not cited:   # an older client that does not send citations: read the [Slide N] markers
            everything = [SourceRef(lecture["lecture_id"], lecture.get("title") or "", number)
                          for lecture in lectures
                          for number in range(1, counts[lecture["lecture_id"]] + 1)]
            cited = answers.inline_citations(last["content"], everything)
        unique: List[Citation] = []
        for pair in cited:
            if pair not in unique:
                unique.append(pair)
        return unique

    def _named_slides(self, question: str, lectures: List[dict], previous: List[Citation],
                      ranked_lectures: List[str]) -> List[Citation]:
        """Slides the question names ("slide 14", "lecture 2 slide 4"). They are always retrieved."""
        by_id = {lecture["lecture_id"]: lecture for lecture in lectures}
        named: List[Citation] = []
        for reference in retrieval.parse_slide_references(question):
            targets = retrieval.lectures_for_reference(reference, lectures)
            if not targets and len(lectures) == 1:
                targets = lectures
            elif not targets and reference.lecture_number is None:
                # "slide 14" in a whole-course question: the lecture we were just talking about,
                # otherwise the lectures that match the question best.
                talked_about = [by_id[lecture_id] for lecture_id, _ in previous if lecture_id in by_id]
                best = [by_id[lecture_id] for lecture_id in ranked_lectures if lecture_id in by_id]
                targets = (talked_about or best or list(reversed(lectures)))[:2]
            for lecture in targets:
                for number in reference.slide_numbers:
                    pair = (lecture["lecture_id"], number)
                    if 1 <= number <= int(lecture.get("slide_count") or 0) and pair not in named:
                        named.append(pair)
        return named[:retrieval.MAX_REFERENCED_SLIDES]

    def _load_sources(self, user_id: str, data: List[_LectureData],
                      wanted: List[Tuple[Citation, str]]) -> List[Source]:
        """Fetch the full slide explanations for the chosen slides (a handful of S3 reads)."""
        by_id = {entry.lecture["lecture_id"]: entry for entry in data}
        to_fetch = [pair for pair, _ in wanted
                    if by_id[pair[0]].slides is None or pair[1] not in by_id[pair[0]].slides]
        fetched = dict(zip(to_fetch, self.storage.get_json_many(
            keys.slide_key(user_id, lecture_id, number) for lecture_id, number in to_fetch)))
        sources = []
        for (lecture_id, number), origin in wanted:
            slide = (by_id[lecture_id].slides or {}).get(number) or fetched.get((lecture_id, number))
            if isinstance(slide, dict) and slide.get("slide_number") == number:
                sources.append(Source(lecture_id=lecture_id, slide=slide, origin=origin,
                                      lecture_title=by_id[lecture_id].lecture.get("title") or "Untitled"))
        return sources

    @staticmethod
    def _outline(data: List[_LectureData], scope_type: str) -> str:
        """What else exists, so "what should I focus on?" has the big picture."""
        if scope_type == "lecture" and data:
            entry = data[0]
            if entry.document is not None:
                titles = [(item["slide_number"], item.get("title") or "") for item in entry.document["items"]]
            else:
                titles = sorted((number, slide.get("title") or "")
                                for number, slide in (entry.slides or {}).items()
                                if tutor_index.is_indexable(slide))
            return "\n".join(f"Slide {number}: {title}" for number, title in titles)
        return "\n".join(f"Lecture \"{entry.lecture.get('title') or 'Untitled'}\" "
                         f"({int(entry.lecture.get('slide_count') or 0)} slides)" for entry in data)

    def _render_slide(self, user_id: str, lecture_id: str, slide_number: int) -> Optional[bytes]:
        """One page of the original PDF as a JPEG, or None if that is not possible."""
        try:
            data = self.storage.get_bytes(keys.pdf_key(user_id, lecture_id))
            if data is None:
                return None
            # Imported here: PyMuPDF is slow to load and most questions need no image.
            from .. import pdf as pdf_tools

            document = pdf_tools.open_pdf(data)
            try:
                if not 1 <= slide_number <= document.page_count:
                    return None
                return pdf_tools.render_page_jpeg(document[slide_number - 1], self.cfg.image_max_px,
                                                  self.cfg.jpeg_quality)
            finally:
                document.close()
        except Exception as exc:    # the answer is still useful without the picture
            log_event("tutor_image_failed", lecture_id=lecture_id, error=type(exc).__name__)
            return None


def build_tutor(cfg: Config, storage: Any, repo: Any) -> TutorService:
    """The tutor as the API function uses it: real Bedrock and Lambda clients, created on first use."""
    from ..invoker import LambdaInvoker

    return TutorService(cfg, storage, repo, BedrockClient(tutor_model_config(cfg), repo),
                        LambdaInvoker(cfg.process_function_name, cfg.region))
