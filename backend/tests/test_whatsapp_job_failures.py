import logging

from app.services import job_queue, job_worker, whatsapp_service

PHONE_NUMBER = "155501234567"
ACCESS_TOKEN = "test-secret-token"
PRIVATE_REPLY = "private reply body"
ERROR_CODE = 131030
ERROR_MESSAGE = "Recipient phone number not in allowed list"


class _ErrorResponse:
    status_code = 400

    def json(self):
        return {"error": {"message": ERROR_MESSAGE, "code": ERROR_CODE}}


class _FakeClient:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, headers=None, json=None, data=None, files=None):
        return _ErrorResponse()


def test_job_failure_stores_short_graph_error_summary(monkeypatch, caplog):
    monkeypatch.setattr(
        whatsapp_service, "_credentials", lambda: ("phone-id", ACCESS_TOKEN)
    )
    monkeypatch.setattr(whatsapp_service.httpx, "Client", _FakeClient)
    failed = []
    job = {
        "id": "job-1",
        "kind": job_queue.KIND_WHATSAPP_MESSAGE,
        "payload": {
            "message_id": "wamid-1",
            "from_number": PHONE_NUMBER,
            "message_type": "text",
            "text": PRIVATE_REPLY,
        },
        "attempts": 3,
        "max_attempts": 3,
    }
    monkeypatch.setattr(job_queue, "claim_next", lambda _wid: job)
    monkeypatch.setattr(
        job_queue,
        "mark_done",
        lambda *a: (_ for _ in ()).throw(AssertionError("should not mark done")),
    )
    monkeypatch.setattr(
        job_queue,
        "mark_failed",
        lambda jid, error, attempts, max_attempts: failed.append(
            (jid, error, attempts, max_attempts)
        ),
    )
    caplog.clear()

    def runner(_kind, payload):
        whatsapp_service.send_message(payload["from_number"], payload["text"])

    worker = job_worker.JobWorker(runner=runner, worker_id="w")
    with caplog.at_level(logging.ERROR):
        assert worker.run_once() is True

    expected = f"{ERROR_CODE}: {ERROR_MESSAGE}"
    assert failed == [("job-1", expected, 3, 3)]
    assert PHONE_NUMBER not in failed[0][1]
    assert ACCESS_TOKEN not in failed[0][1]
    assert PRIVATE_REPLY not in failed[0][1]
    assert "WhatsApp send_message failed: HTTP 400" in caplog.text
    assert str(ERROR_CODE) in caplog.text
    assert ERROR_MESSAGE in caplog.text
    assert PHONE_NUMBER not in caplog.text
    assert ACCESS_TOKEN not in caplog.text
    assert PRIVATE_REPLY not in caplog.text
