"""The processing queue: at most two lectures per user are processed at once, the rest wait in line.

There is no queue service (SQS is blocked in the lab account). The line is the
user's own lecture records: `queued` -> `processing` is one conditional write,
and whoever wins it sends the lecture's "start" message (lecture_queue.py).
"""
import json
import time

import pytest

from conftest import Clock, Pipeline, make_pdf
from fakes import FakeContext, client_error
from studypartner import storage as keys
from studypartner.config import LECTURE_CHAIN_HOPS, Config
from studypartner.bedrock import BedrockClient
from studypartner.handlers.api import STALE_MESSAGE, Api
from studypartner.handlers.process import Processor
from studypartner.invoker import LambdaInvoker
from studypartner.lecture_queue import LectureQueue
from studypartner.util import natural_key, now_iso

PROCESSING = ("processing", "generating_study_guide")


def upload_many(pipeline, client, course_id, count, first=1):
    """Create `count` lectures with their PDFs in S3, oldest first. No upload event is delivered yet."""
    ids = []
    for number in range(first, first + count):
        lecture = pipeline.upload(client, course_id, make_pdf(["text"] * number), title=f"Chapter {number}")
        # Uploads in a tight loop can share a millisecond: give them a clear order.
        pipeline.processor.repo.update_lecture(client.user["user_id"], lecture["lecture_id"],
                                               {"created_at": f"2026-01-01T00:00:{number:02d}.000Z"})
        ids.append(lecture["lecture_id"])
    return ids


def deliver_upload_events(pipeline, client, ids):
    for lecture_id in ids:
        pipeline.start(client, lecture_id)


def statuses(repo, client, ids):
    return [repo.get_lecture(client.user["user_id"], lecture_id)["status"] for lecture_id in ids]


def positions(client, course_id):
    lectures = client.get(f"/courses/{course_id}/lectures")[1]["lectures"]
    return {lecture["title"]: lecture["queue_position"] for lecture in lectures}


def starts(messages):
    return [message for message in messages if message["type"] == "start"]


def logged(capsys, event):
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    return [line for line in lines if line["event"] == event]


@pytest.fixture
def four(pipeline, course, repo):
    """Four uploads whose events have arrived: two are being processed, two wait. (client, course_id, ids)"""
    client, course_id = course
    ids = upload_many(pipeline, client, course_id, 4)
    deliver_upload_events(pipeline, client, ids)
    assert statuses(repo, client, ids) == ["processing", "processing", "queued", "queued"]
    return client, course_id, ids


# --- waiting in line -----------------------------------------------------------------------

def test_the_third_upload_waits_in_line_and_nothing_is_done_for_it(pipeline, course, repo, bedrock_runtime, capsys):
    client, course_id = course
    ids = upload_many(pipeline, client, course_id, 4)
    deliver_upload_events(pipeline, client, ids[:2])
    pending = list(pipeline.lambda_client.pending)
    assert [message["type"] for message in pending] == ["batch", "batch"]

    assert pipeline.start(client, ids[2]) == {"handled": 1}        # no error: Lambda must not retry it
    assert pipeline.start(client, ids[3]) == {"handled": 1}
    assert statuses(repo, client, ids) == ["processing", "processing", "queued", "queued"]
    assert pipeline.lambda_client.pending == pending               # no work was started for them
    assert bedrock_runtime.requests == []
    waiting = repo.get_lecture(client.user["user_id"], ids[2])
    assert waiting["lease"] is None and waiting["slide_count"] is None and waiting["upload_seen"] is True
    assert [line["lecture_id"] for line in logged(capsys, "lecture_queued")] == ids[2:]

    # The place in line, oldest upload first, in every response that shows a lecture.
    assert positions(client, course_id) == {"Chapter 1": None, "Chapter 2": None, "Chapter 3": 1, "Chapter 4": 2}
    assert client.get(f"/lectures/{ids[3]}")[1]["queue_position"] == 2
    assert client.get(f"/lectures/{ids[3]}/status")[1] == {
        "status": "queued", "slide_count": None, "processed_slides": 0, "error_message": None,
        "queue_position": 2}
    assert client.get(f"/lectures/{ids[0]}/status")[1]["queue_position"] is None


def test_a_duplicate_upload_event_for_a_waiting_lecture_changes_nothing(pipeline, four, repo, bedrock_runtime):
    client, _, ids = four
    pending = list(pipeline.lambda_client.pending)
    pipeline.start(client, ids[2])
    pipeline.start(client, ids[3])
    assert statuses(repo, client, ids) == ["processing", "processing", "queued", "queued"]
    assert pipeline.lambda_client.pending == pending and bedrock_runtime.requests == []


def test_the_whole_line_is_processed_two_at_a_time_oldest_first(pipeline, course, repo, bedrock_runtime):
    client, course_id = course
    ids = upload_many(pipeline, client, course_id, 5)
    deliver_upload_events(pipeline, client, list(reversed(ids)))    # the events may arrive in any order
    # Slots went to whoever asked first; after that the line is strictly oldest upload first.
    assert statuses(repo, client, ids) == ["queued", "queued", "queued", "processing", "processing"]
    assert positions(client, course_id) == {"Chapter 1": 1, "Chapter 2": 2, "Chapter 3": 3,
                                            "Chapter 4": None, "Chapter 5": None}

    busiest = 0
    while pipeline.lambda_client.pending:
        pipeline.step()
        busiest = max(busiest, sum(status in PROCESSING for status in statuses(repo, client, ids)))
        assert busiest <= 2
        if len(pipeline.invocations) > 60:
            raise AssertionError("the queue did not drain")
        # A student's browser keeps asking for the list; that also starts lectures the chain could not.
        client.get(f"/courses/{course_id}/lectures")
    assert busiest == 2
    assert statuses(repo, client, ids) == ["completed"] * 5
    assert [message["lecture_id"] for message in starts(pipeline.invocations)] == ids[:3]
    assert len(bedrock_runtime.slide_requests()) == 1 + 2 + 3 + 4 + 5      # every slide exactly once
    assert positions(client, course_id) == {f"Chapter {n}": None for n in range(1, 6)}


def test_uploads_without_a_file_do_not_hold_a_slot(pipeline, course, repo):
    client, course_id = course
    user_id = client.user["user_id"]
    for _ in range(3):                                              # upload links that were never used
        status, payload = client.post("/lectures/upload", {
            "course_id": course_id, "title": "Abandoned", "filename": "a.pdf", "file_size": 10})
        assert status == 201
    (lecture_id,) = upload_many(pipeline, client, course_id, 1)
    pipeline.start(client, lecture_id)
    assert repo.get_lecture(user_id, lecture_id)["status"] == "processing"
    view = LectureQueue(pipeline.processor.cfg, repo).view(user_id)
    assert len(view.processing) == 1 and view.waiting == [] and view.free_slots == 1


def test_users_do_not_wait_for_each_other(pipeline, four, sign_in, repo):
    bob = sign_in("bob@example.com")
    bob_course = bob.post("/courses", {"name": "Bob's"})[1]["course_id"]
    (bob_lecture,) = upload_many(pipeline, bob, bob_course, 1)
    pipeline.start(bob, bob_lecture)
    assert repo.get_lecture(bob.user["user_id"], bob_lecture)["status"] == "processing"
    assert bob.get(f"/lectures/{bob_lecture}")[1]["queue_position"] is None


def test_the_limit_is_configurable(storage, repo, bedrock_runtime, lambda_client, s3, course):
    cfg = Config(data_bucket="test-bucket", process_function_name="test-process", max_active_lectures_per_user=1)
    bedrock = BedrockClient(cfg, repo, client=bedrock_runtime, sleep=lambda s: None, jitter=lambda: 0.0)
    pipeline = Pipeline(Processor(cfg, storage, repo, bedrock, LambdaInvoker("test-process", client=lambda_client)),
                        lambda_client, storage, s3)
    client, course_id = course
    ids = upload_many(pipeline, client, course_id, 3)
    deliver_upload_events(pipeline, client, ids)
    assert statuses(repo, client, ids) == ["processing", "queued", "queued"]


# --- a slot becomes free -------------------------------------------------------------------

def test_a_completed_lecture_starts_the_oldest_waiting_one(pipeline, four, repo, capsys):
    client, _, ids = four
    user_id = client.user["user_id"]
    pipeline.step()                                                 # batch of chapter 1 (one slide)
    pipeline.step()                                                 # batch of chapter 2
    capsys.readouterr()
    pipeline.step()                                                 # finalize of chapter 1
    assert statuses(repo, client, ids) == ["completed", "processing", "processing", "queued"]
    # The slot was taken for chapter 3 and its "start" message sent: hop 4 of this chain.
    assert starts(pipeline.lambda_client.pending) == [
        {"type": "start", "user_id": user_id, "lecture_id": ids[2], "hops": 4}]
    claimed = repo.get_lecture(user_id, ids[2])
    assert claimed["started_at"] and claimed["slide_count"] is None and claimed["lease"] is None
    assert [(line["lecture_id"], line["hops"]) for line in logged(capsys, "lecture_dequeued")] == [(ids[2], 4)]

    pipeline.drain()
    assert statuses(repo, client, ids) == ["completed"] * 4
    assert repo.get_lecture(user_id, ids[3])["metrics"]["processing_ms"] is not None


def test_a_failed_lecture_starts_the_oldest_waiting_one(pipeline, four, repo, bedrock_runtime):
    client, _, ids = four
    bedrock_runtime.errors.append(client_error("AccessDeniedException", 403))
    pipeline.step()                                                 # chapter 1's batch fails for good
    assert statuses(repo, client, ids) == ["failed", "processing", "processing", "queued"]
    assert starts(pipeline.lambda_client.pending) == [
        {"type": "start", "user_id": client.user["user_id"], "lecture_id": ids[2], "hops": 3}]
    pipeline.drain()
    assert statuses(repo, client, ids) == ["failed", "completed", "completed", "completed"]


def test_a_lecture_that_cannot_even_be_opened_passes_its_slot_on(pipeline, course, repo, storage):
    client, course_id = course
    user_id = client.user["user_id"]
    ids = upload_many(pipeline, client, course_id, 3)
    deliver_upload_events(pipeline, client, ids)
    storage.put(keys.pdf_key(user_id, ids[2]), b"PK\x03\x04 a zip file renamed to .pdf", "application/pdf")
    pipeline.drain()                                                # chapter 3 gets its turn and fails at once
    assert statuses(repo, client, ids) == ["completed", "completed", "failed"]
    assert "doesn't look like a PDF" in repo.get_lecture(user_id, ids[2])["error_message"]


def test_a_copy_of_an_earlier_lecture_passes_its_slot_on_at_once(pipeline, course, repo, bedrock_runtime):
    client, course_id = course
    data = make_pdf(["text"] * 6)
    pipeline.process(client, course_id, data, title="Original")
    ids = upload_many(pipeline, client, course_id, 2)
    copy = pipeline.upload(client, course_id, data, title="The same file again")["lecture_id"]
    last = upload_many(pipeline, client, course_id, 1, first=3)[0]
    for lecture_id in ids + [copy, last]:
        pipeline.start(client, lecture_id)
    assert statuses(repo, client, ids + [copy, last]) == ["processing", "processing", "queued", "queued"]
    calls = len(bedrock_runtime.requests)
    pipeline.drain()
    assert statuses(repo, client, ids + [copy, last]) == ["completed"] * 4
    assert len(bedrock_runtime.requests) == calls + (1 + 1) + (2 + 1) + (3 + 1)     # the copy cost nothing


def test_deleting_a_lecture_that_is_being_processed_starts_the_next_one(pipeline, four, repo, capsys):
    client, course_id, ids = four
    user_id = client.user["user_id"]
    capsys.readouterr()
    assert client.delete(f"/lectures/{ids[0]}")[0] == 204
    # The API took the slot and sent the message itself: a new chain, so hop 1.
    assert starts(pipeline.lambda_client.pending) == [
        {"type": "start", "user_id": user_id, "lecture_id": ids[2], "hops": 1}]
    assert statuses(repo, client, ids[1:]) == ["processing", "processing", "queued"]
    assert [line["lecture_id"] for line in logged(capsys, "lecture_dequeued")] == [ids[2]]
    assert positions(client, course_id) == {"Chapter 2": None, "Chapter 3": None, "Chapter 4": 1}
    pipeline.drain()
    assert statuses(repo, client, ids[1:]) == ["completed"] * 3
    assert s3_keys_of(pipeline, user_id, ids[0]) == []


def s3_keys_of(pipeline, user_id, lecture_id):
    return pipeline.s3.keys(keys.lecture_prefix(user_id, lecture_id))


def test_deleting_a_waiting_lecture_moves_the_others_up(pipeline, four, repo):
    client, course_id, ids = four
    pending = list(pipeline.lambda_client.pending)
    assert client.delete(f"/lectures/{ids[2]}")[0] == 204
    assert pipeline.lambda_client.pending == pending                # no slot became free
    assert positions(client, course_id) == {"Chapter 1": None, "Chapter 2": None, "Chapter 4": 1}


def test_deleting_a_course_starts_waiting_lectures_of_other_courses(pipeline, course, repo):
    client, course_id = course
    other = client.post("/courses", {"name": "Other"})[1]["course_id"]
    busy = upload_many(pipeline, client, course_id, 2)
    waiting = upload_many(pipeline, client, other, 1, first=3)
    deliver_upload_events(pipeline, client, busy + waiting)
    assert statuses(repo, client, waiting) == ["queued"]
    pipeline.lambda_client.pending.clear()
    assert client.delete(f"/courses/{course_id}")[0] == 204
    assert [message["lecture_id"] for message in starts(pipeline.lambda_client.pending)] == waiting
    pipeline.drain()
    assert statuses(repo, client, waiting) == ["completed"]


def test_a_problem_in_the_queue_never_undoes_a_finished_lecture(pipeline, four, repo, capsys):
    client, _, ids = four

    def broken(*args, **kwargs):
        raise RuntimeError("s3 is having a moment")

    pipeline.processor.queue.claim_waiting = broken
    pipeline.drain()                                                # no exception: nothing is retried
    assert statuses(repo, client, ids) == ["completed", "completed", "queued", "queued"]
    assert logged(capsys, "queue_error")


def test_a_start_message_that_cannot_be_sent_puts_the_lecture_back_in_line(pipeline, four, repo, capsys):
    client, course_id, ids = four
    pipeline.step()
    pipeline.step()
    pipeline.lambda_client.fail_next.append(client_error("TooManyRequestsException", 429, "Invoke"))
    pipeline.step()                                                 # chapter 1 completes; the hand-over fails
    assert statuses(repo, client, ids) == ["completed", "processing", "queued", "queued"]
    assert repo.get_lecture(client.user["user_id"], ids[2])["started_at"] is None
    assert logged(capsys, "queue_start_not_sent")
    pipeline.step()                                                 # chapter 2 completes: both free slots are used
    assert statuses(repo, client, ids) == ["completed", "completed", "processing", "processing"]
    pipeline.drain()
    assert statuses(repo, client, ids) == ["completed"] * 4


# --- taking a slot is one conditional write ----------------------------------------------------

def test_two_lectures_finishing_at_once_start_a_waiting_lecture_only_once(pipeline, four, repo, s3, storage,
                                                                         bedrock_runtime):
    client, _, ids = four
    user_id = client.user["user_id"]
    repo.update_lecture(user_id, ids[0], {"status": "completed"})   # one slot is free
    pipeline.lambda_client.pending.clear()
    other = LectureQueue(pipeline.processor.cfg, repo)              # a second invocation, finishing at the same time
    theirs = []

    def at_the_same_moment(key):
        if key == keys.lecture_key(user_id, ids[2]):                # we are about to take the slot for chapter 3 ...
            theirs.extend(other.claim_waiting(user_id))             # ... and they take it first
        else:
            s3.before_put = at_the_same_moment

    s3.before_put = at_the_same_moment
    pipeline.processor._start_waiting(user_id, hops=3)
    s3.before_put = None

    assert [lecture["lecture_id"] for lecture in theirs] == [ids[2]]
    assert pipeline.lambda_client.pending == []                     # we lost the write: we send nothing
    assert statuses(repo, client, ids) == ["completed", "processing", "processing", "queued"]

    # A late, second "start" for a lecture that is already running does not pay twice.
    start = {"type": "start", "user_id": user_id, "lecture_id": ids[2], "hops": 4}
    pipeline.processor.handle(start, FakeContext())
    pipeline.lambda_client.pending.clear()
    pipeline.processor.handle({**start, "type": "batch", "start": 1, "hops": 5}, FakeContext())
    calls = len(bedrock_runtime.slide_requests())
    assert calls == 3
    pipeline.processor.handle(start, FakeContext())                 # the duplicate
    pipeline.drain()
    assert len(bedrock_runtime.slide_requests()) == calls and len(bedrock_runtime.guide_requests()) == 1


def test_two_free_slots_and_two_finishers_start_two_different_lectures(pipeline, four, repo, s3):
    client, _, ids = four
    user_id = client.user["user_id"]
    for lecture_id in ids[:2]:
        repo.update_lecture(user_id, lecture_id, {"status": "completed"})
    pipeline.lambda_client.pending.clear()
    other = LectureQueue(pipeline.processor.cfg, repo)
    theirs = []

    def at_the_same_moment(key):
        if key == keys.lecture_key(user_id, ids[2]):
            theirs.extend(other.claim_waiting(user_id))
        else:
            s3.before_put = at_the_same_moment

    s3.before_put = at_the_same_moment
    mine = pipeline.processor.queue.claim_waiting(user_id)
    s3.before_put = None
    taken = [lecture["lecture_id"] for lecture in theirs + mine]
    assert sorted(taken) == sorted(ids[2:]) and len(set(taken)) == 2        # each exactly once
    assert statuses(repo, client, ids) == ["completed", "completed", "processing", "processing"]


def test_a_slot_is_never_given_out_twice_when_an_older_upload_joins_the_line(pipeline, course, repo, s3):
    """The one race a conditional write on a single record cannot see: it is undone straight away."""
    client, course_id = course
    user_id = client.user["user_id"]
    ids = upload_many(pipeline, client, course_id, 3)
    repo.update_lecture(user_id, ids[0], {"status": "processing"})
    repo.update_lecture(user_id, ids[2], {"status": "queued", "queued_at": now_iso()})
    queue = LectureQueue(pipeline.processor.cfg, repo)

    def an_older_upload_gets_the_slot_first(key):
        # Another invocation saw chapter 2 (older) join the line and took the last slot for it.
        repo.update_lecture(user_id, ids[1], {"status": "processing", "started_at": now_iso()})

    s3.before_put = an_older_upload_gets_the_slot_first
    assert queue.claim_waiting(user_id) == []
    assert statuses(repo, client, ids) == ["processing", "processing", "queued"]
    assert repo.get_lecture(user_id, ids[2])["started_at"] is None


def test_a_claim_is_not_given_back_once_the_lecture_really_started(pipeline, four, repo):
    client, _, ids = four
    user_id = client.user["user_id"]
    queue = LectureQueue(pipeline.processor.cfg, repo)
    repo.update_lecture(user_id, ids[0], {"status": "completed"})
    (claimed,) = queue.claim_waiting(user_id)
    repo.update_lecture(user_id, claimed["lecture_id"], {"slide_count": 3})        # its first step has run
    assert queue.release(claimed) is False
    assert repo.get_lecture(user_id, claimed["lecture_id"])["status"] == "processing"


def test_the_upload_event_does_the_work_when_someone_else_took_the_slot_for_it(pipeline, course, repo, s3,
                                                                              bedrock_runtime):
    """Otherwise their "start" message would find the lecture busy and nobody would ever begin."""
    client, course_id = course
    user_id = client.user["user_id"]
    (lecture_id,) = upload_many(pipeline, client, course_id, 1)
    other = LectureQueue(pipeline.processor.cfg, repo)
    theirs = []

    def at_the_same_moment(key):
        document = s3.json(key) if key in s3.objects else {}
        if key == keys.lecture_key(user_id, lecture_id) and document.get("status") == "queued":
            theirs.extend(other.claim_waiting(user_id))
        else:
            s3.before_put = at_the_same_moment

    s3.before_put = at_the_same_moment
    pipeline.start(client, lecture_id)
    s3.before_put = None
    assert [lecture["lecture_id"] for lecture in theirs] == [lecture_id]
    assert [message["type"] for message in pipeline.lambda_client.pending] == ["batch"]
    pipeline.drain()
    assert repo.get_lecture(user_id, lecture_id)["status"] == "completed"
    assert len(bedrock_runtime.slide_requests()) == 1


def test_a_lecture_whose_upload_event_is_still_on_its_way_is_left_to_that_event(pipeline, course, repo,
                                                                                  bedrock_runtime):
    """The browser asks for the status right after the upload, so the API can see the file before the event."""
    client, course_id = course
    user_id = client.user["user_id"]
    first, second = upload_many(pipeline, client, course_id, 2)
    assert client.get(f"/lectures/{first}/status")[1]["status"] == "queued"        # the API noticed the file
    assert "upload_seen" not in repo.get_lecture(user_id, first)

    pipeline.start(client, second)                                  # the other upload's event arrives first
    # It does not jump the line, and it does not start the first lecture next to that lecture's own event.
    assert statuses(repo, client, [first, second]) == ["queued", "queued"]
    assert pipeline.lambda_client.pending == []

    pipeline.start(client, first)                                   # now the older lecture's event: both start
    assert statuses(repo, client, [first, second]) == ["processing", "processing"]
    assert sorted(message["type"] for message in pipeline.lambda_client.pending) == ["batch", "start"]
    pipeline.drain()
    assert statuses(repo, client, [first, second]) == ["completed", "completed"]
    assert len(bedrock_runtime.slide_requests()) == 3 and len(bedrock_runtime.guide_requests()) == 2


# --- Lambda stops long chains of self-invocations ---------------------------------------------

def test_a_long_chain_leaves_the_next_lecture_to_the_api(pipeline, four, repo, capsys):
    client, course_id, ids = four
    user_id = client.user["user_id"]
    pipeline.lambda_client.pending.clear()
    late = 16 - LECTURE_CHAIN_HOPS + 1                              # one hop too late for a whole lecture
    pipeline.processor.handle({"type": "batch", "user_id": user_id, "lecture_id": ids[0], "start": 1,
                               "hops": late - 1}, FakeContext())
    capsys.readouterr()
    pipeline.step()                                                 # finalize, as hop `late`
    assert statuses(repo, client, ids) == ["completed", "processing", "queued", "queued"]
    assert pipeline.lambda_client.pending == []                     # no hand-over inside this chain
    assert [line["hops"] for line in logged(capsys, "queue_handoff_deferred")] == [late]

    # The student's browser asks again a few seconds later: the API starts it, as a new chain.
    assert positions(client, course_id)["Chapter 3"] is None
    assert starts(pipeline.lambda_client.pending) == [
        {"type": "start", "user_id": user_id, "lecture_id": ids[2], "hops": 1}]
    pipeline.drain()
    assert statuses(repo, client, ids)[2] == "completed"


def test_a_short_chain_hands_over_directly_and_the_check_can_be_switched_off(storage, repo, bedrock, lambda_client):
    def processor(**overrides):
        cfg = Config(data_bucket="test-bucket", process_function_name="test-process", **overrides)
        return Processor(cfg, storage, repo, bedrock, LambdaInvoker("test-process", client=lambda_client))

    room = 16 - LECTURE_CHAIN_HOPS
    assert processor()._chain_has_room(room) and not processor()._chain_has_room(room + 1)
    assert LECTURE_CHAIN_HOPS == 11 and room == 5
    assert processor(max_chain_hops=0)._chain_has_room(500)
    assert not processor(max_chain_hops=12)._chain_has_room(2)


def test_hops_are_counted_along_the_chain_and_bad_values_are_ignored(pipeline, course, repo):
    client, course_id = course
    user_id = client.user["user_id"]
    (lecture_id,) = upload_many(pipeline, client, course_id, 1)
    pipeline.start(client, lecture_id)
    assert [message["hops"] for message in pipeline.lambda_client.pending] == [2]
    message = pipeline.lambda_client.pending.pop(0)
    pipeline.processor.handle({**message, "hops": "many"}, FakeContext())           # treated as 1
    assert pipeline.lambda_client.pending == [
        {"type": "finalize", "user_id": user_id, "lecture_id": lecture_id, "hops": 2}]


# --- "stuck" lectures -----------------------------------------------------------------------

def test_waiting_in_line_is_never_reported_as_stuck(pipeline, four, repo, s3):
    client, course_id, ids = four
    user_id = client.user["user_id"]
    long_ago = "2020-01-01T00:00:00.000Z"
    for lecture_id in ids:                                          # nothing has moved for years
        key = keys.lecture_key(user_id, lecture_id)
        document = s3.json(key)
        document.update(updated_at=long_ago, queued_at=long_ago)
        repo.storage.put_json(key, document)
    pipeline.lambda_client.pending.clear()

    lectures = {l["title"]: l for l in client.get(f"/courses/{course_id}/lectures")[1]["lectures"]}
    # The two that had a slot and made no progress are failed ...
    assert lectures["Chapter 1"]["status"] == "failed" and lectures["Chapter 1"]["error_message"] == STALE_MESSAGE
    assert lectures["Chapter 2"]["status"] == "failed"
    # ... and the two that were only waiting are not: they get the free slots instead.
    assert lectures["Chapter 3"]["status"] == "processing" and lectures["Chapter 4"]["status"] == "processing"
    assert lectures["Chapter 3"]["error_message"] is None
    assert [message["lecture_id"] for message in starts(pipeline.lambda_client.pending)] == ids[2:]
    pipeline.drain()
    assert statuses(repo, client, ids) == ["failed", "failed", "completed", "completed"]


def test_a_waiting_lecture_stays_queued_however_long_it_waits(pipeline, four, repo, s3):
    client, _, ids = four
    user_id = client.user["user_id"]
    key = keys.lecture_key(user_id, ids[3])
    document = s3.json(key)
    document.update(updated_at="2020-01-01T00:00:00.000Z", queued_at="2020-01-01T00:00:00.000Z")
    repo.storage.put_json(key, document)
    status = client.get(f"/lectures/{ids[3]}/status")[1]
    assert status["status"] == "queued" and status["queue_position"] == 2 and status["error_message"] is None
    assert client.get(f"/lectures/{ids[3]}")[1]["status"] == "queued"


def test_the_stuck_clock_starts_when_the_slot_is_taken(pipeline, four, repo, s3):
    client, _, ids = four
    user_id = client.user["user_id"]
    key = keys.lecture_key(user_id, ids[2])
    document = s3.json(key)
    document.update(updated_at="2020-01-01T00:00:00.000Z", created_at="2020-01-01T00:00:00.000Z")
    repo.storage.put_json(key, document)
    repo.update_lecture(user_id, ids[0], {"status": "completed"})
    (claimed,) = LectureQueue(pipeline.processor.cfg, repo).claim_waiting(user_id)
    assert claimed["lecture_id"] == ids[2] and claimed["updated_at"] > "2026"
    assert client.get(f"/lectures/{ids[2]}/status")[1]["status"] == "processing"


def test_a_stuck_lecture_does_not_block_the_line(pipeline, four, repo, s3):
    client, _, ids = four
    user_id = client.user["user_id"]
    key = keys.lecture_key(user_id, ids[0])
    document = s3.json(key)
    document["updated_at"] = "2020-01-01T00:00:00.000Z"
    repo.storage.put_json(key, document)
    view = LectureQueue(pipeline.processor.cfg, repo).view(user_id)
    assert [lecture["lecture_id"] for lecture in view.processing] == [ids[1]] and view.free_slots == 1


# --- the API's safety net ---------------------------------------------------------------------

@pytest.fixture
def clock():
    return Clock(time.time())           # lecture records carry real timestamps


@pytest.fixture
def api(cfg, storage, repo, auth, lambda_client, clock):
    api = Api(cfg, storage, repo, auth, clock=clock)
    api.invoker = LambdaInvoker(cfg.process_function_name, client=lambda_client)
    return api


def lost_handover(pipeline, client, repo, ids):
    """Chapter 1 is done but its hand-over never happened: a slot is free and chapter 3 still waits."""
    repo.update_lecture(client.user["user_id"], ids[0], {"status": "completed"})
    pipeline.lambda_client.pending.clear()


@pytest.mark.parametrize("path", ["/lectures/{waiting}/status", "/lectures/{waiting}", "/courses/{course}/lectures",
                                  "/courses"])
def test_the_api_starts_a_waiting_lecture_when_a_slot_is_free(pipeline, four, repo, s3, path):
    client, course_id, ids = four
    user_id = client.user["user_id"]
    lost_handover(pipeline, client, repo, ids)
    status, payload = client.get(path.format(waiting=ids[2], course=course_id))
    assert status == 200
    assert pipeline.lambda_client.pending == [
        {"type": "start", "user_id": user_id, "lecture_id": ids[2], "hops": 1}]
    assert statuses(repo, client, ids) == ["completed", "processing", "processing", "queued"]
    if "status" in payload:                                         # the answer already shows the new state
        assert payload["status"] == "processing" and payload["queue_position"] is None
    assert list(s3.json(keys.queue_kick_key(user_id))["kicked"]) == [ids[2]]

    # Asking again and again (the browser does, every few seconds) sends nothing more.
    for _ in range(3):
        client.get(path.format(waiting=ids[2], course=course_id))
        client.get(f"/lectures/{ids[3]}/status")
    assert len(pipeline.lambda_client.pending) == 1
    pipeline.drain()
    assert statuses(repo, client, ids)[2] == "completed"


def test_the_api_does_nothing_while_every_slot_is_in_use(pipeline, four, repo, s3):
    client, course_id, ids = four
    pending = list(pipeline.lambda_client.pending)
    for path in (f"/lectures/{ids[2]}/status", f"/courses/{course_id}/lectures", "/courses"):
        assert client.get(path)[0] == 200
    assert pipeline.lambda_client.pending == pending
    assert keys.queue_kick_key(client.user["user_id"]) not in s3.objects   # not even the marker is touched


def test_the_api_tries_the_same_lecture_at_most_once_a_minute(pipeline, four, repo, clock, capsys, cfg):
    client, _, ids = four
    lost_handover(pipeline, client, repo, ids)
    pipeline.lambda_client.fail_next.append(client_error("ServiceException", 500, "Invoke"))
    status = client.get(f"/lectures/{ids[2]}/status")[1]
    # The message could not be sent: the lecture is back in line, not stuck in "processing".
    assert status["status"] == "queued" and status["queue_position"] == 1
    assert pipeline.lambda_client.pending == [] and logged(capsys, "queue_start_not_sent")

    for seconds in (1, 20, cfg.queue_kick_interval_s - 25):         # polls during the next minute: no new attempt
        clock.advance(seconds)
        assert client.get(f"/lectures/{ids[2]}/status")[1]["status"] == "queued"
    assert pipeline.lambda_client.pending == []

    clock.advance(30)                                               # the minute is over
    assert client.get(f"/lectures/{ids[2]}/status")[1]["status"] == "processing"
    assert [message["lecture_id"] for message in pipeline.lambda_client.pending] == [ids[2]]


def test_the_rate_limit_is_per_lecture_so_the_line_keeps_moving(pipeline, four, repo, clock):
    client, course_id, ids = four
    lost_handover(pipeline, client, repo, ids)
    client.get(f"/courses/{course_id}/lectures")                    # starts chapter 3
    repo.update_lecture(client.user["user_id"], ids[1], {"status": "completed"})     # seconds later: another slot
    clock.advance(5)
    client.get(f"/courses/{course_id}/lectures")                    # chapter 4 does not wait a minute
    assert [message["lecture_id"] for message in pipeline.lambda_client.pending] == ids[2:]


def test_a_fresh_upload_is_left_to_its_own_upload_event(pipeline, course, repo, clock, cfg):
    client, course_id = course
    (lecture_id,) = upload_many(pipeline, client, course_id, 1)
    # The browser asks for the status the moment the file is in S3, before the S3 event has been handled.
    assert client.get(f"/lectures/{lecture_id}/status")[1] == {
        "status": "queued", "slide_count": None, "processed_slides": 0, "error_message": None, "queue_position": 1}
    assert pipeline.lambda_client.pending == []                     # no second chain next to the event's
    pipeline.start(client, lecture_id)
    assert [message["type"] for message in pipeline.lambda_client.pending] == ["batch"]


def test_a_lost_upload_event_is_made_up_for_after_a_few_seconds(pipeline, course, repo, clock, cfg):
    client, course_id = course
    (lecture_id,) = upload_many(pipeline, client, course_id, 1)
    assert client.get(f"/lectures/{lecture_id}/status")[1]["status"] == "queued"
    clock.advance(cfg.queue_kick_grace_s + 1)                       # the event never came
    assert client.get(f"/lectures/{lecture_id}/status")[1]["status"] == "processing"
    assert starts(pipeline.lambda_client.pending) == [
        {"type": "start", "user_id": client.user["user_id"], "lecture_id": lecture_id, "hops": 1}]
    pipeline.drain()
    assert repo.get_lecture(client.user["user_id"], lecture_id)["status"] == "completed"


def test_a_lecture_that_got_a_slot_but_never_began_is_sent_again(pipeline, four, repo, clock, cfg, capsys):
    client, course_id, ids = four
    user_id = client.user["user_id"]
    lost_handover(pipeline, client, repo, ids)
    client.get(f"/courses/{course_id}/lectures")                    # the API takes the slot for chapter 3 ...
    pipeline.lambda_client.pending.clear()                          # ... and its message gets lost
    capsys.readouterr()

    clock.advance(cfg.queue_restart_after_s - 30)                   # not yet: Lambda may still be retrying
    client.get(f"/courses/{course_id}/lectures")
    assert pipeline.lambda_client.pending == []

    clock.advance(60)
    client.get(f"/courses/{course_id}/lectures")
    assert pipeline.lambda_client.pending == [
        {"type": "start", "user_id": user_id, "lecture_id": ids[2], "hops": 1}]
    assert [line["lecture_id"] for line in logged(capsys, "lecture_restarted")] == [ids[2]]
    client.get(f"/courses/{course_id}/lectures")                    # at most once a minute
    assert len(pipeline.lambda_client.pending) == 1
    pipeline.drain()
    assert statuses(repo, client, ids)[2] == "completed"


def test_a_queue_problem_never_breaks_the_page(pipeline, four, repo, api, capsys):
    client, course_id, ids = four
    lost_handover(pipeline, client, repo, ids)

    def broken(*args, **kwargs):
        raise RuntimeError("no")

    api.queue.claim_waiting = broken
    status, payload = client.get(f"/courses/{course_id}/lectures")
    assert status == 200 and len(payload["lectures"]) == 4
    assert client.get(f"/lectures/{ids[2]}/status")[1]["status"] == "queued"
    assert client.delete(f"/lectures/{ids[3]}")[0] == 204
    assert logged(capsys, "queue_error")


# --- titles -----------------------------------------------------------------------------------

def test_natural_order_counts_numbers_as_numbers():
    titles = ["CH 10", "ch 2", "CH 1", "Lecture 10", "lecture 9", "Appendix", "CH 2b", "10 things", "2 things",
              "Élan", "Zeta", "CH 02 extra", ""]
    assert sorted(titles, key=natural_key) == [
        "", "2 things", "10 things", "Appendix", "CH 1", "ch 2", "CH 02 extra", "CH 2b", "CH 10",
        "Élan", "lecture 9", "Lecture 10", "Zeta"]
    assert natural_key("Chapter 7") == natural_key("  chapter   07 ")
    assert natural_key(None) == () and natural_key(7) == natural_key("7")
