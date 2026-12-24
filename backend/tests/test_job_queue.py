from types import SimpleNamespace

import pytest

from app.services import job_queue


class _Result:
    def __init__(self, rowcount=0, row=None):
        self.rowcount = rowcount
        self._row = row

    def first(self):
        return self._row


class _Db:
    def __init__(self, results=None):
        self._results = list(results or [])
        self.executed = []
        self.committed = False
        self.rolled_back = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement, params=None):
        self.executed.append((str(statement), params))
        return self._results.pop(0) if self._results else _Result()

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


def test_persist_and_enqueue_without_database_returns_none(monkeypatch):
    monkeypatch.setattr(job_queue, "SessionLocal", None)
    assert job_queue.persist_and_enqueue("wamid.1", "1555", "text", {"text": "hi"}) is None


def test_persist_and_enqueue_without_message_id_returns_none(monkeypatch):
    monkeypatch.setattr(job_queue, "SessionLocal", _Db)
    assert job_queue.persist_and_enqueue("", "1555", "text", {}) is None


def test_persist_and_enqueue_stores_message_and_job(monkeypatch):
    db = _Db([_Result(rowcount=1), _Result(rowcount=1)])
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    result = job_queue.persist_and_enqueue(
        "wamid.1", "1555", "text", {"text": "hi"}
    )

    assert result == "queued"
    assert db.committed is True
    assert len(db.executed) == 2


def test_persist_and_enqueue_duplicate_message_returns_duplicate(monkeypatch):
    db = _Db([_Result(rowcount=0)])
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    result = job_queue.persist_and_enqueue(
        "wamid.1", "1555", "text", {"text": "hi"}
    )

    assert result == "duplicate"
    assert db.rolled_back is True
    assert len(db.executed) == 1


def test_persist_and_enqueue_duplicate_job_returns_duplicate(monkeypatch):
    db = _Db([_Result(rowcount=1), _Result(rowcount=0)])
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    result = job_queue.persist_and_enqueue(
        "wamid.1", "1555", "text", {"text": "hi"}
    )

    assert result == "duplicate"
    assert db.committed is True


def test_persist_and_enqueue_failure_returns_none(monkeypatch):
    class BrokenDb(_Db):
        def execute(self, statement, params=None):
            raise RuntimeError("database down")

    monkeypatch.setattr(job_queue, "SessionLocal", BrokenDb)

    result = job_queue.persist_and_enqueue(
        "wamid.1", "1555", "text", {"text": "hi"}
    )

    assert result is None


def test_claim_next_without_database_returns_none(monkeypatch):
    monkeypatch.setattr(job_queue, "SessionLocal", None)
    assert job_queue.claim_next("worker-1") is None


def test_claim_next_returns_claimed_job(monkeypatch):
    row = SimpleNamespace(
        id="job-1",
        kind="whatsapp_message",
        payload={"text": "hi"},
        attempts=1,
        max_attempts=5,
    )
    db = _Db([_Result(row=row)])
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    job = job_queue.claim_next("worker-1")

    assert job == {
        "id": "job-1",
        "kind": "whatsapp_message",
        "payload": {"text": "hi"},
        "attempts": 1,
        "max_attempts": 5,
    }
    assert db.committed is True
    assert db.executed[0][1] == {"worker_id": "worker-1"}
    assert "FOR UPDATE SKIP LOCKED" in db.executed[0][0]


def test_claim_next_empty_queue_returns_none(monkeypatch):
    db = _Db([_Result(row=None)])
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)
    assert job_queue.claim_next("worker-1") is None


def test_claim_next_failure_returns_none(monkeypatch):
    class BrokenDb(_Db):
        def execute(self, statement, params=None):
            raise RuntimeError("database down")

    monkeypatch.setattr(job_queue, "SessionLocal", BrokenDb)
    assert job_queue.claim_next("worker-1") is None


def test_mark_done_updates_status(monkeypatch):
    db = _Db()
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    job_queue.mark_done("job-1")

    assert db.committed is True
    assert "'done'" in db.executed[0][0]
    assert db.executed[0][1] == {"id": "job-1"}


def test_mark_failed_reschedules_with_backoff(monkeypatch):
    db = _Db()
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    status = job_queue.mark_failed("job-1", "boom", attempts=2, max_attempts=5)

    assert status == "pending"
    assert "make_interval" in db.executed[0][0]
    assert db.executed[0][1]["delay"] == 10
    assert db.executed[0][1]["error"] == "boom"


def test_mark_failed_stores_graph_error_summary_as_last_error(monkeypatch):
    db = _Db()
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)
    summary = "131030: Recipient phone number not in allowed list"

    status = job_queue.mark_failed("job-1", summary, attempts=5, max_attempts=5)

    assert status == "failed"
    assert "last_error = :error" in db.executed[0][0]
    assert db.executed[0][1]["error"] == summary


def test_mark_failed_parks_job_after_max_attempts(monkeypatch):
    db = _Db()
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    status = job_queue.mark_failed("job-1", "boom", attempts=5, max_attempts=5)

    assert status == "failed"
    assert "'failed'" in db.executed[0][0]


def test_mark_failed_without_database_returns_failed(monkeypatch):
    monkeypatch.setattr(job_queue, "SessionLocal", None)
    assert job_queue.mark_failed("job-1", "boom", 1, 5) == "failed"


def test_mark_failed_truncates_long_error(monkeypatch):
    db = _Db()
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    job_queue.mark_failed("job-1", "x" * 5000, attempts=1, max_attempts=5)

    assert len(db.executed[0][1]["error"]) == 2000


def test_recover_stale_returns_abandoned_jobs(monkeypatch):
    db = _Db([_Result(rowcount=3)])
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    assert job_queue.recover_stale() == 3
    assert db.committed is True
    assert "processing" in db.executed[0][0]


def test_recover_stale_without_database_returns_zero(monkeypatch):
    monkeypatch.setattr(job_queue, "SessionLocal", None)
    assert job_queue.recover_stale() == 0


@pytest.mark.parametrize(
    "attempts,expected",
    [(1, 5), (2, 10), (3, 20), (4, 40), (5, 80)],
)
def test_backoff_is_exponential(monkeypatch, attempts, expected):
    db = _Db()
    monkeypatch.setattr(job_queue, "SessionLocal", lambda: db)

    job_queue.mark_failed("job-1", "boom", attempts=attempts, max_attempts=10)

    assert db.executed[0][1]["delay"] == expected
