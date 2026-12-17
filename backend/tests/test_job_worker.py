import json

from fastapi.testclient import TestClient

from app.routers import webhook
from app.services import job_queue, job_worker
from main import app


def _job(payload=None, attempts=1, max_attempts=5):
    return {
        "id": "job-1",
        "kind": job_queue.KIND_WHATSAPP_MESSAGE,
        "payload": payload or {},
        "attempts": attempts,
        "max_attempts": max_attempts,
    }


def test_dispatch_text_marks_read_and_processes(monkeypatch):
    calls = []
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "mark_read_with_typing",
        lambda message_id: calls.append(("typing", message_id)),
    )
    monkeypatch.setattr(
        webhook,
        "_process_text",
        lambda phone, text, mid: calls.append(("text", phone, text, mid)),
    )

    job_worker.dispatch_job(
        job_queue.KIND_WHATSAPP_MESSAGE,
        {"message_id": "wamid.1", "from_number": "1555", "message_type": "text", "text": "Hi"},
    )

    assert calls == [("typing", "wamid.1"), ("text", "1555", "Hi", "wamid.1")]


def test_dispatch_audio_routes_to_audio_handler(monkeypatch):
    calls = []
    monkeypatch.setattr(
        webhook.whatsapp_service, "mark_read_with_typing", lambda _mid: None
    )
    monkeypatch.setattr(
        webhook,
        "_process_audio",
        lambda phone, media, mid: calls.append((phone, media, mid)),
    )

    job_worker.dispatch_job(
        job_queue.KIND_WHATSAPP_MESSAGE,
        {"message_id": "w.2", "from_number": "1555", "message_type": "audio", "media_id": "m-1"},
    )

    assert calls == [("1555", "m-1", "w.2")]


def test_dispatch_image_routes_to_image_handler(monkeypatch):
    calls = []
    monkeypatch.setattr(
        webhook.whatsapp_service, "mark_read_with_typing", lambda _mid: None
    )
    monkeypatch.setattr(
        webhook,
        "_process_image",
        lambda phone, media, caption, mime, mid: calls.append(
            (phone, media, caption, mime, mid)
        ),
    )

    job_worker.dispatch_job(
        job_queue.KIND_WHATSAPP_MESSAGE,
        {
            "message_id": "w.3",
            "from_number": "1555",
            "message_type": "image",
            "media_id": "m-2",
            "caption": "Fees?",
            "mime_hint": "image/jpeg",
        },
    )

    assert calls == [("1555", "m-2", "Fees?", "image/jpeg", "w.3")]


def test_dispatch_location_routes_to_location_handler(monkeypatch):
    calls = []
    monkeypatch.setattr(
        webhook.whatsapp_service, "mark_read_with_typing", lambda _mid: None
    )
    monkeypatch.setattr(
        webhook,
        "_process_location",
        lambda phone, location, mid: calls.append((phone, location, mid)),
    )

    job_worker.dispatch_job(
        job_queue.KIND_WHATSAPP_MESSAGE,
        {
            "message_id": "w.4",
            "from_number": "1555",
            "message_type": "location",
            "location": {"name": "Freetown"},
        },
    )

    assert calls == [("1555", {"name": "Freetown"}, "w.4")]


def test_dispatch_unsupported_skips_typing_and_routes(monkeypatch):
    typing = []
    calls = []
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "mark_read_with_typing",
        lambda mid: typing.append(mid),
    )
    monkeypatch.setattr(
        webhook,
        "_process_unsupported",
        lambda phone, message_type, mid: calls.append((phone, message_type, mid)),
    )

    job_worker.dispatch_job(
        job_queue.KIND_WHATSAPP_MESSAGE,
        {"message_id": "w.5", "from_number": "1555", "message_type": "video"},
    )

    assert typing == []
    assert calls == [("1555", "video", "w.5")]


def test_dispatch_unknown_kind_raises():
    try:
        job_worker.dispatch_job("unknown", {})
    except ValueError as exc:
        assert "unknown" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_dispatch_typing_failure_does_not_block_processing(monkeypatch):
    calls = []

    def failing_typing(_mid):
        raise RuntimeError("graph down")

    monkeypatch.setattr(
        webhook.whatsapp_service, "mark_read_with_typing", failing_typing
    )
    monkeypatch.setattr(
        webhook, "_process_text", lambda phone, text, mid: calls.append(text)
    )

    job_worker.dispatch_job(
        job_queue.KIND_WHATSAPP_MESSAGE,
        {"message_id": "w.6", "from_number": "1555", "message_type": "text", "text": "Hi"},
    )

    assert calls == ["Hi"]


def test_run_once_marks_job_done(monkeypatch):
    handled = []
    done = []
    monkeypatch.setattr(job_queue, "claim_next", lambda _wid: _job({"text": "Hi"}))
    monkeypatch.setattr(job_queue, "mark_done", lambda jid: done.append(jid))
    monkeypatch.setattr(
        job_queue, "mark_failed", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("should not fail")
        )
    )
    worker = job_worker.JobWorker(
        runner=lambda kind, payload: handled.append((kind, payload)), worker_id="w"
    )

    assert worker.run_once() is True
    assert handled == [(job_queue.KIND_WHATSAPP_MESSAGE, {"text": "Hi"})]
    assert done == ["job-1"]


def test_run_once_returns_false_when_queue_empty(monkeypatch):
    monkeypatch.setattr(job_queue, "claim_next", lambda _wid: None)
    worker = job_worker.JobWorker(runner=lambda *a: None, worker_id="w")
    assert worker.run_once() is False


def test_run_once_records_failure_with_backoff_inputs(monkeypatch):
    failed = []
    monkeypatch.setattr(
        job_queue, "claim_next", lambda _wid: _job(attempts=2, max_attempts=5)
    )
    monkeypatch.setattr(
        job_queue, "mark_done", lambda *a: (_ for _ in ()).throw(
            AssertionError("should not mark done")
        )
    )
    monkeypatch.setattr(
        job_queue,
        "mark_failed",
        lambda jid, error, attempts, max_attempts: failed.append(
            (jid, error, attempts, max_attempts)
        ),
    )

    def boom(_kind, _payload):
        raise RuntimeError("boom")

    worker = job_worker.JobWorker(runner=boom, worker_id="w")
    assert worker.run_once() is True
    assert failed == [("job-1", "boom", 2, 5)]


def test_start_worker_skipped_without_database(monkeypatch):
    monkeypatch.setattr(job_worker.job_queue, "database_available", lambda: False)
    assert job_worker.start_worker() is None


def test_start_worker_skipped_when_disabled(monkeypatch):
    monkeypatch.setattr(job_worker.job_queue, "database_available", lambda: True)
    monkeypatch.setattr(job_worker.settings, "JOB_WORKER_ENABLED", False)
    assert job_worker.start_worker() is None


def test_start_and_stop_worker(monkeypatch):
    monkeypatch.setattr(job_worker.job_queue, "database_available", lambda: True)
    monkeypatch.setattr(job_worker.settings, "JOB_WORKER_ENABLED", True)
    monkeypatch.setattr(job_worker.job_queue, "recover_stale", lambda: 0)
    monkeypatch.setattr(job_worker.job_queue, "claim_next", lambda _wid: None)
    worker = job_worker.start_worker()
    try:
        assert worker is not None
        assert worker._thread is not None and worker._thread.is_alive()
    finally:
        job_worker.stop_worker()
    assert worker._thread is None


MESSAGE_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "123456789012345"},
                        "messages": [
                            {
                                "from": "155501234567",
                                "id": "wamid.queue.1",
                                "timestamp": "1700000000",
                                "type": "text",
                                "text": {"body": "What programmes do you offer?"},
                            }
                        ],
                    },
                }
            ],
        }
    ],
}


def test_webhook_durable_enqueue_returns_before_processing(monkeypatch):
    processed = []
    queued = []
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_message", lambda *a: processed.append(a))
    monkeypatch.setattr(
        webhook.job_queue,
        "persist_and_enqueue",
        lambda mid, phone, mtype, payload: queued.append(
            (mid, phone, mtype, payload)
        )
        or "queued",
    )
    webhook.reset_dedupe()
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)

    assert response.status_code == 200
    assert len(queued) == 1
    message_id, phone, message_type, payload = queued[0]
    assert message_id == "wamid.queue.1"
    assert phone == "155501234567"
    assert message_type == "text"
    assert payload["text"] == "What programmes do you offer?"
    assert processed == []


def test_webhook_duplicate_job_is_not_dispatched(monkeypatch):
    calls = []
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(
        webhook,
        "_process_text",
        lambda *a: calls.append(a),
    )
    monkeypatch.setattr(
        webhook.job_queue, "persist_and_enqueue", lambda *a, **k: "duplicate"
    )
    webhook.reset_dedupe()
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)

    assert response.status_code == 200
    assert calls == []


def test_webhook_falls_back_to_in_process_when_queue_unavailable(monkeypatch):
    calls = []
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(
        webhook.job_queue, "persist_and_enqueue", lambda *a, **k: None
    )
    monkeypatch.setattr(
        webhook.job_worker,
        "dispatch_job",
        lambda kind, payload: calls.append((kind, payload["text"])),
    )
    webhook.reset_dedupe()
    payload = json.loads(json.dumps(MESSAGE_PAYLOAD))
    payload["entry"][0]["changes"][0]["value"]["messages"][0]["id"] = "wamid.fallback.1"
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=payload)

    assert response.status_code == 200
    assert calls == [
        (job_queue.KIND_WHATSAPP_MESSAGE, "What programmes do you offer?")
    ]
