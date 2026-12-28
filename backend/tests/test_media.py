import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_db
from app.dependencies import require_admin
from app.services import (
    chat_store,
    media_service,
    reply_engine,
    state_store,
    whatsapp_service,
)
from main import app

client = TestClient(app)
NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def _asset(**overrides):
    defaults = dict(
        id=uuid4(),
        owner_type=media_service.OWNER_DOCUMENT,
        owner_id="doc-1",
        kind="document",
        storage_path="document/doc-1/abc.pdf",
        mime_type="application/pdf",
        filename="fees.pdf",
        size_bytes=12,
        sha256="abc",
        attachable=True,
        visibility=media_service.VISIBILITY_STUDENT,
        whatsapp_media_id=None,
        media_id_cached_at=None,
        created_at=NOW,
        updated_at=NOW,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class _FakeBucket:
    def __init__(self):
        self.uploads = []
        self.removed = []
        self.downloads = []
        self.download_data = b"%PDF-data"

    def upload(self, path, data, options=None):
        self.uploads.append((path, data, options))
        return {"path": path}

    def remove(self, paths):
        self.removed.extend(paths)
        return []

    def download(self, path):
        self.downloads.append(path)
        return self.download_data


class _FakeQuery:
    def __init__(self, db):
        self.db = db

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def first(self):
        return self.db.first

    def all(self):
        return list(self.db.rows)


class _FakeDB:
    def __init__(self, rows=None, first=None):
        self.rows = rows or []
        self.first = first
        self.added = []
        self.deleted = []
        self.commits = 0
        self.rolled_back = 0
        self.closed = 0

    def query(self, model):
        return _FakeQuery(self)

    def get(self, model, key):
        return self.first

    def add(self, obj):
        self.added.append(obj)

    def delete(self, obj):
        self.deleted.append(obj)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rolled_back += 1

    def refresh(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        if getattr(obj, "created_at", None) is None:
            obj.created_at = NOW
        if getattr(obj, "updated_at", None) is None:
            obj.updated_at = NOW

    def close(self):
        self.closed += 1


class _SessionFactory:
    def __init__(self, db):
        self.db = db

    def __call__(self):
        return self.db


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_media_limits_and_bucket_defaults():
    assert 1 <= settings.MEDIA_MAX_ATTACHMENTS <= 3
    assert settings.MEDIA_ID_MAX_AGE_DAYS == 25
    assert settings.SUPABASE_STORAGE_BUCKET == "limkobot-media"
    assert settings.MEDIA_MAX_IMAGE_BYTES == 5 * 1024 * 1024
    assert settings.MEDIA_MAX_PDF_BYTES == 16 * 1024 * 1024
    assert settings.MEDIA_ATTACH_MIN_SCORE == settings.RAG_MIN_SCORE


def test_kind_for_mime_accepts_images_and_pdf_only():
    assert media_service.kind_for_mime("image/png") == "image"
    assert media_service.kind_for_mime("image/jpeg; charset=x") == "image"
    assert media_service.kind_for_mime("application/pdf") == "document"
    for bad in ("text/html", "application/zip", "", None):
        with pytest.raises(media_service.MediaValidationError):
            media_service.kind_for_mime(bad)


@pytest.mark.parametrize(
    "filename,mime,size,fragment",
    [
        ("a.png", "image/png", 0, "empty"),
        ("a.png", "image/png", media_service.max_bytes("image") + 1, "5 MB"),
        ("a.pdf", "application/pdf", media_service.max_bytes("document") + 1, "16 MB"),
        ("", "image/png", 10, "filename"),
        ("a.exe", "application/x-msdownload", 10, "Unsupported"),
    ],
)
def test_validate_upload_rejects_bad_files(filename, mime, size, fragment):
    with pytest.raises(media_service.MediaValidationError) as excinfo:
        media_service.validate_upload(filename, mime, size)
    assert fragment in str(excinfo.value)


def test_storage_path_uses_owner_digest_and_extension():
    path = media_service.storage_path("document", "doc-1", "abc123", "Fees.PDF")
    assert path == "document/doc-1/abc123.pdf"


def test_upload_bytes_uploads_and_adds_row(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB()

    asset = media_service.upload_bytes(
        "menu_item", "menu_fees", b"%PDF-1", "application/pdf", "fees.pdf", db=db
    )

    assert asset.kind == "document"
    assert asset.storage_path.endswith(asset.sha256 + ".pdf")
    assert bucket.uploads[0][0] == asset.storage_path
    assert bucket.uploads[0][2]["content-type"] == "application/pdf"
    assert db.added == [asset]
    assert db.commits == 1


def test_upload_bytes_reuses_existing_owner_hash(monkeypatch):
    existing = _asset()
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB(first=existing)

    asset = media_service.upload_bytes(
        existing.owner_type,
        existing.owner_id,
        b"same-bytes",
        "application/pdf",
        "fees.pdf",
        db=db,
    )

    assert asset is existing
    assert bucket.uploads == []
    assert db.added == []


def test_upload_bytes_unconfigured_raises_not_configured(monkeypatch):
    bucket = _FakeBucket()

    def raise_unconfigured():
        raise media_service.MediaNotConfigured("no creds")

    monkeypatch.setattr(media_service, "_bucket", raise_unconfigured)

    with pytest.raises(media_service.MediaNotConfigured):
        media_service.upload_bytes(
            "menu_item", "menu_fees", b"%PDF-1", "application/pdf", "fees.pdf"
        )


def test_upload_bytes_wraps_storage_failure(monkeypatch):
    class _FailingBucket:
        def upload(self, *args, **kwargs):
            raise RuntimeError("boom")

    monkeypatch.setattr(media_service, "_bucket", lambda: _FailingBucket())

    with pytest.raises(media_service.MediaError, match="upload failed"):
        media_service.upload_bytes(
            "menu_item", "menu_fees", b"%PDF-1", "application/pdf", "fees.pdf"
        )


def test_storage_headers_support_legacy_jwt_and_sb_secret():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.sig"
    assert media_service._storage_headers(jwt) == {
        "apikey": jwt,
        "Authorization": f"Bearer {jwt}",
    }
    assert media_service._storage_headers("sb_secret_abc") == {
        "apikey": "sb_secret_abc"
    }


def test_upload_bytes_uses_storage_rest_headers(monkeypatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "sb_secret_test")
    monkeypatch.setattr(settings, "SUPABASE_STORAGE_BUCKET", "limkobot-media")
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(method=method, url=url, **kwargs)
        return httpx.Response(
            200,
            json={"Key": "ok"},
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(media_service.httpx, "request", fake_request)
    db = _FakeDB()

    asset = media_service.upload_bytes(
        "menu_item", "menu_fees", b"%PDF-1", "application/pdf", "fees.pdf", db=db
    )

    assert captured["method"] == "POST"
    assert captured["url"] == (
        "https://example.supabase.co/storage/v1/object/limkobot-media/"
        + asset.storage_path
    )
    assert captured["headers"]["apikey"] == "sb_secret_test"
    assert "Authorization" not in captured["headers"]
    assert captured["headers"]["x-upsert"] == "true"
    assert captured["files"]["file"][2] == "application/pdf"


def test_storage_error_body_without_error_key_is_logged_without_key(
    monkeypatch, caplog
):
    key = "sb_secret_supersecretvalue"
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", key)
    monkeypatch.setattr(settings, "SUPABASE_STORAGE_BUCKET", "limkobot-media")

    def fake_request(method, url, **kwargs):
        return httpx.Response(
            401,
            json={"message": f"Invalid API key {key}", "code": "401"},
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(media_service.httpx, "request", fake_request)
    with caplog.at_level(logging.ERROR, logger=media_service.__name__):
        with pytest.raises(media_service.MediaError, match="upload failed"):
            media_service.upload_bytes(
                "menu_item", "menu_fees", b"%PDF-1", "application/pdf", "fees.pdf"
            )

    assert "HTTP 401" in caplog.text
    assert "Invalid API key" in caplog.text
    assert key not in caplog.text
    assert "[redacted]" in caplog.text


def test_storage_error_handles_non_json_body(monkeypatch, caplog):
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "sb_secret_test")
    monkeypatch.setattr(settings, "SUPABASE_STORAGE_BUCKET", "limkobot-media")

    def fake_request(method, url, **kwargs):
        return httpx.Response(
            502,
            text="<html>Bad Gateway</html>",
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(media_service.httpx, "request", fake_request)
    with caplog.at_level(logging.ERROR, logger=media_service.__name__):
        with pytest.raises(media_service.MediaError, match="upload failed"):
            media_service.upload_bytes(
                "menu_item", "menu_fees", b"%PDF-1", "application/pdf", "fees.pdf"
            )

    assert "HTTP 502" in caplog.text
    assert "Bad Gateway" in caplog.text


def test_select_attachments_menu_always_attaches(monkeypatch):
    menu_asset = _asset(owner_type="menu_item", owner_id="menu_fees", filename="fees.pdf")
    calls = []

    def fake_assets(db, owner_type, owner_id, *, limit=None, only_public=True):
        calls.append((owner_type, owner_id, limit))
        return [menu_asset] if owner_type == "menu_item" else []

    monkeypatch.setattr(media_service, "assets_for_owner", fake_assets)

    result = media_service.select_attachments(
        _FakeDB(), menu_key="menu_fees", sources=[{"document_id": "doc-1", "score": 0.99}]
    )

    assert result == [menu_asset]
    assert calls == [("menu_item", "menu_fees", None)]


def test_select_attachments_rag_uses_only_threshold_sources_in_order(monkeypatch):
    doc_a = _asset(owner_id="doc-a", filename="a.pdf")
    doc_b = _asset(owner_id="doc-b", filename="b.pdf")
    doc_c = _asset(owner_id="doc-c", filename="c.pdf")
    image = _asset(owner_id="doc-b", kind="image", mime_type="image/png", filename="b.png")

    def fake_assets(db, owner_type, owner_id, *, limit=None, only_public=True):
        assert only_public is True
        return {
            "doc-a": [doc_a],
            "doc-b": [image, doc_b],
            "doc-c": [doc_c],
        }.get(owner_id, [])

    monkeypatch.setattr(media_service, "assets_for_owner", fake_assets)
    monkeypatch.setattr(settings, "MEDIA_ATTACH_MIN_SCORE", 0.7)
    monkeypatch.setattr(settings, "MEDIA_MAX_ATTACHMENTS", 3)

    result = media_service.select_attachments(
        _FakeDB(),
        sources=[
            {"document_id": "doc-low", "score": 0.2},
            {"document_id": "doc-b", "score": 0.9},
            {"document_id": "doc-b", "score": 0.95},
            {"document_id": "doc-c", "score": 0.8},
            {"document_id": "doc-a", "score": 0.75},
        ],
    )

    assert result == [doc_b, image, doc_c]


def test_select_attachments_prefers_requested_kind(monkeypatch):
    pdf = _asset(owner_id="doc-a", filename="a.pdf")
    image = _asset(owner_id="doc-a", kind="image", mime_type="image/png", filename="a.png")
    logo = _asset(owner_id="doc-a", kind="logo", filename="a.txt", mime_type="text/plain")
    monkeypatch.setattr(
        media_service,
        "assets_for_owner",
        lambda db, owner_type, owner_id, **kwargs: [logo, pdf, image],
    )
    monkeypatch.setattr(settings, "MEDIA_MAX_ATTACHMENTS", 2)

    result = media_service.select_attachments(
        _FakeDB(),
        sources=[{"document_id": "doc-a", "score": 0.99}],
        preferred_kind="image",
    )

    assert result == [image, pdf]


def test_select_attachments_caps_at_configured_limit(monkeypatch):
    assets = [_asset(owner_id=f"doc-{i}", filename=f"{i}.pdf") for i in range(5)]

    monkeypatch.setattr(
        media_service,
        "assets_for_owner",
        lambda db, owner_type, owner_id, **kwargs: list(assets),
    )
    monkeypatch.setattr(settings, "MEDIA_MAX_ATTACHMENTS", 2)

    result = media_service.select_attachments(
        _FakeDB(), sources=[{"document_id": "doc-0", "score": 0.99}]
    )

    assert len(result) == 2


def test_cached_media_id_honours_ttl():
    fresh = _asset(
        whatsapp_media_id="wamid-1",
        media_id_cached_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    stale = _asset(
        whatsapp_media_id="wamid-2",
        media_id_cached_at=datetime.now(timezone.utc) - timedelta(days=30),
    )
    assert media_service.cached_media_id(fresh) == "wamid-1"
    assert media_service.cached_media_id(stale) is None
    assert media_service.cached_media_id(_asset()) is None


def test_ensure_media_id_reuses_fresh_cache(monkeypatch):
    asset = _asset(
        whatsapp_media_id="wamid-cached",
        media_id_cached_at=datetime.now(timezone.utc),
    )

    def fail(*args, **kwargs):
        raise AssertionError("should not download or upload")

    monkeypatch.setattr(media_service, "download_bytes", fail)
    monkeypatch.setattr(whatsapp_service, "upload_media", fail)

    assert media_service.ensure_media_id(asset) == "wamid-cached"


def test_ensure_media_id_uploads_and_caches(monkeypatch):
    asset = _asset()
    db = _FakeDB()
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    uploaded = {}

    def fake_upload(payload, *, mime_type, filename):
        uploaded.update(payload=payload, mime_type=mime_type, filename=filename)
        return "wamid-new"

    monkeypatch.setattr(whatsapp_service, "upload_media", fake_upload)

    assert media_service.ensure_media_id(asset, db) == "wamid-new"
    assert uploaded["payload"] == b"%PDF-data"
    assert uploaded["mime_type"] == "application/pdf"
    assert asset.whatsapp_media_id == "wamid-new"
    assert asset.media_id_cached_at is not None
    assert db.commits == 1


def test_deliver_attachments_sends_image_and_document(monkeypatch):
    image = _asset(
        kind="image",
        filename="photo.png",
        whatsapp_media_id="wamid-img",
        media_id_cached_at=datetime.now(timezone.utc),
    )
    document = _asset(
        filename="fees.pdf",
        whatsapp_media_id="wamid-doc",
        media_id_cached_at=datetime.now(timezone.utc),
    )
    sent = []
    fake_whatsapp = SimpleNamespace(
        send_image=lambda to, media_id: sent.append(("image", to, media_id)) or {"ok": 1},
        send_document=lambda to, media_id, filename=None: sent.append(
            ("document", to, media_id, filename)
        )
        or {"ok": 1},
    )

    count = media_service.deliver_attachments(
        _FakeDB(), "232760000000", [image, document], whatsapp=fake_whatsapp
    )

    assert count == 2
    assert sent == [
        ("image", "232760000000", "wamid-img"),
        ("document", "232760000000", "wamid-doc", "fees.pdf"),
    ]


def test_deliver_attachments_retries_once_then_falls_back(monkeypatch):
    asset = _asset(
        whatsapp_media_id="wamid-old",
        media_id_cached_at=datetime.now(timezone.utc),
    )
    db = _FakeDB()
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    monkeypatch.setattr(
        whatsapp_service, "upload_media", lambda payload, **kw: "wamid-new"
    )
    sent_ids = []

    def send_document(to, media_id, filename=None):
        sent_ids.append(media_id)
        return None if len(sent_ids) == 1 else {"ok": 1}

    fake_whatsapp = SimpleNamespace(send_document=send_document, send_image=None)

    count = media_service.deliver_attachments(
        db, "232760000000", [asset], whatsapp=fake_whatsapp
    )

    assert count == 1
    assert sent_ids == ["wamid-old", "wamid-new"]
    assert bucket.downloads == [asset.storage_path]


def test_send_image_and_document_post_media_payload(monkeypatch):
    calls = []

    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"messages": [{"id": "1"}]}

    class _Client:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, url, headers=None, json=None):
            calls.append((url, headers, json))
            return _Response()

    monkeypatch.setattr(whatsapp_service, "_credentials", lambda: ("pn-1", "token"))
    monkeypatch.setattr(whatsapp_service.httpx, "Client", _Client)

    assert whatsapp_service.send_image("232760000000", "wamid-img")
    assert whatsapp_service.send_document("232760000000", "wamid-doc", filename="fees.pdf")

    image_body = calls[0][2]
    document_body = calls[1][2]
    assert image_body["type"] == "image"
    assert image_body["image"] == {"id": "wamid-img"}
    assert document_body["type"] == "document"
    assert document_body["document"] == {"id": "wamid-doc", "filename": "fees.pdf"}
    assert calls[0][1]["Authorization"] == "Bearer token"
    assert calls[0][0].endswith("/pn-1/messages")


def test_send_media_skips_without_credentials(monkeypatch):
    monkeypatch.setattr(whatsapp_service, "_credentials", lambda: ("", ""))
    assert whatsapp_service.send_image("232760000000", "wamid-img") is None
    assert whatsapp_service.send_document("232760000000", "wamid-doc") is None


def test_archive_document_original_unconfigured_is_noop(monkeypatch):
    monkeypatch.setattr(media_service, "is_configured", lambda: False)
    db = _FakeDB()

    assert media_service.archive_document_original(db, uuid4(), b"%PDF", "a.pdf") is False
    assert db.added == []


def test_archive_document_original_stores_under_document_owner(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB()
    doc_id = uuid4()

    assert media_service.archive_document_original(db, doc_id, b"%PDF-1", "fees.pdf") is True
    asset = db.added[0]
    assert asset.owner_type == "document"
    assert asset.owner_id == str(doc_id)
    assert asset.visibility == "student"


def test_archive_document_original_supports_image_mime(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB()
    doc_id = uuid4()

    assert (
        media_service.archive_document_original(
            db, doc_id, b"\x89PNG-bytes", "poster.png", mime_type="image/png"
        )
        is True
    )
    asset = db.added[0]
    assert asset.kind == "image"
    assert asset.mime_type == "image/png"
    assert asset.filename == "poster.png"
    assert asset.storage_path.endswith(".png")


def test_archive_document_original_can_disable_attachable(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB()

    assert (
        media_service.archive_document_original(
            db, uuid4(), b"%PDF-1", "list.pdf", attachable=False
        )
        is True
    )
    assert db.added[0].attachable is False


def test_archive_document_original_defaults_filename_by_mime(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB()

    assert (
        media_service.archive_document_original(
            db, uuid4(), b"\x89PNG-bytes", "", mime_type="image/png"
        )
        is True
    )
    assert db.added[0].filename == "document.png"


def test_delete_document_media_removes_objects_and_rows(monkeypatch):
    asset = _asset()
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB(rows=[asset])

    removed = media_service.delete_document_media(db, asset.owner_id)

    assert removed == 1
    assert bucket.removed == [asset.storage_path]
    assert db.deleted == [asset]
    assert db.commits == 1


def test_sources_for_routing_only_for_grounded_routings(monkeypatch):
    chunks = [
        SimpleNamespace(document_id="doc-1", score=0.5),
        SimpleNamespace(document_id="doc-2", score=0.9),
        SimpleNamespace(document_id="doc-1", score=0.8),
    ]
    monkeypatch.setattr(reply_engine, "last_sources", lambda: chunks)

    sources = reply_engine.sources_for_routing("rag")

    assert [(s.document_id, s.score) for s in sources] == [("doc-1", 0.8), ("doc-2", 0.9)]
    assert reply_engine.sources_for_routing("menu") == ()
    assert reply_engine.sources_for_routing("structured") == ()


def test_reply_result_unpacks_and_holds_metadata():
    result = reply_engine.ReplyResult(
        text="hello",
        intent="fees",
        routing="rag",
        sources=(reply_engine.ReplySource("doc-1", 0.8),),
        menu_key=None,
    )

    text, intent, routing = result
    assert (text, intent, routing) == ("hello", "fees", "rag")
    assert result.sources[0].document_id == "doc-1"


def test_menu_key_for_menu_digit_and_non_menu():
    assert reply_engine.menu_key_for("1") == "menu_fees"
    assert reply_engine.menu_key_for("not a number") is None


def test_quick_reply_result_attaches_menu_key_and_sources(monkeypatch):
    monkeypatch.setattr(chat_store, "database_available", lambda: False)
    monkeypatch.setattr(chat_store, "_menu_allowed", lambda *a, **k: True)
    monkeypatch.setattr(
        reply_engine,
        "select_reply",
        lambda *a, **k: ("Here are the fees", "fees", "menu"),
    )
    monkeypatch.setattr(chat_store, "_apply_fallback_chain", lambda db, phone, reply: reply)
    monkeypatch.setattr(chat_store, "_track_intent", lambda *a, **k: None)
    monkeypatch.setattr(chat_store, "_remember_turn", lambda *a, **k: None)

    result = chat_store.quick_reply_result("232760000000", "1")

    assert result.text == "Here are the fees"
    assert result.routing == "menu"
    assert result.menu_key == "menu_fees"
    assert result.sources == ()


def test_quick_reply_result_sources_for_rag(monkeypatch):
    monkeypatch.setattr(chat_store, "database_available", lambda: False)
    monkeypatch.setattr(chat_store, "_menu_allowed", lambda *a, **k: True)
    monkeypatch.setattr(
        reply_engine,
        "select_reply",
        lambda *a, **k: ("Grounded answer", "fees", "rag"),
    )
    monkeypatch.setattr(
        reply_engine,
        "last_sources",
        lambda: [SimpleNamespace(document_id="doc-1", score=0.88)],
    )
    monkeypatch.setattr(chat_store, "_apply_fallback_chain", lambda db, phone, reply: reply)
    monkeypatch.setattr(chat_store, "_track_intent", lambda *a, **k: None)
    monkeypatch.setattr(chat_store, "_remember_turn", lambda *a, **k: None)

    result = chat_store.quick_reply_result("232760000000", "how much is tuition")

    assert result.menu_key is None
    assert [(s.document_id, s.score) for s in result.sources] == [("doc-1", 0.88)]


def test_file_request_helpers():
    assert reply_engine.is_file_request("send me the pdf")
    assert reply_engine.is_file_request("Can you send the timetable image?")
    assert reply_engine.is_file_request("please send the file")
    assert reply_engine.is_file_request("I need the pdf")
    assert reply_engine.is_file_request("share the document with me")
    assert not reply_engine.is_file_request("how do I send the document")
    assert not reply_engine.is_file_request("where can I send my document")
    assert not reply_engine.is_file_request("can i send the document to school")
    assert not reply_engine.is_file_request("I need the documents for admission")
    assert not reply_engine.is_file_request("hi")
    assert not reply_engine.is_file_request("")

    assert reply_engine.preferred_kind_for("send me the image") == "image"
    assert reply_engine.preferred_kind_for("send me the pdf") == "document"
    assert reply_engine.preferred_kind_for("send the timetable") is None


def test_quick_reply_result_file_request_uses_last_cited_documents(monkeypatch):
    phone = "232760000001"
    state_store.reset(phone)
    db = _FakeDB()
    selected = []
    monkeypatch.setattr(chat_store, "database_available", lambda: False)
    monkeypatch.setattr(chat_store, "_menu_allowed", lambda *a, **k: True)
    monkeypatch.setattr(chat_store, "_apply_fallback_chain", lambda d, p, r: r)
    monkeypatch.setattr(chat_store, "_track_intent", lambda *a, **k: None)
    monkeypatch.setattr(chat_store, "_remember_turn", lambda *a, **k: None)
    monkeypatch.setattr(reply_engine, "select_reply", lambda *a, **k: ("Grounded", "fees", "rag"))
    monkeypatch.setattr(
        reply_engine,
        "last_sources",
        lambda: [
            SimpleNamespace(document_id="doc-1", score=0.9),
            SimpleNamespace(document_id="doc-2", score=0.5),
        ],
    )
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(chat_store, "SessionLocal", _SessionFactory(db))

    def fake_select(session, **kwargs):
        selected.append(kwargs)
        return [_asset(owner_id="doc-1")]

    monkeypatch.setattr(media_service, "select_attachments", fake_select)

    first = chat_store.quick_reply_result(phone, "how much is tuition")
    assert first.routing == "rag"
    assert state_store.get(phone).data["last_document_ids"] == ["doc-1", "doc-2"]

    def should_not_reply(*a, **k):
        raise AssertionError("file request should not run the normal reply engine")

    monkeypatch.setattr(reply_engine, "select_reply", should_not_reply)
    result = chat_store.quick_reply_result(phone, "send me the pdf")

    assert result.routing == "file"
    assert result.intent == "file_request"
    assert result.text == "Here is the file you asked for."
    assert [s.document_id for s in result.sources] == ["doc-1", "doc-2"]
    assert result.preferred_kind == "document"
    assert selected[-1] == {
        "sources": [
            reply_engine.ReplySource("doc-1", 1.0),
            reply_engine.ReplySource("doc-2", 1.0),
        ],
        "limit": 1,
        "preferred_kind": "document",
    }
    state_store.reset(phone)


def test_quick_reply_result_file_request_falls_back_without_media(monkeypatch):
    phone = "232760000002"
    state_store.reset(phone)
    state_store.save(
        phone, data={"last_document_ids": ["doc-1"]}
    )
    monkeypatch.setattr(chat_store, "database_available", lambda: False)
    monkeypatch.setattr(chat_store, "_menu_allowed", lambda *a, **k: True)
    monkeypatch.setattr(
        chat_store,
        "quick_reply",
        lambda p, t: ("Here is the answer", "fees", "rag"),
    )
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(chat_store, "SessionLocal", _SessionFactory(_FakeDB()))
    checked = []
    monkeypatch.setattr(
        media_service,
        "select_attachments",
        lambda session, **kwargs: checked.append(kwargs) or [],
    )

    result = chat_store.quick_reply_result(phone, "send me the pdf")

    assert result.routing == "rag"
    assert result.text == "Here is the answer"
    assert checked, "should have checked whether the cited document has media"
    state_store.reset(phone)


def test_deliver_attachments_passes_preferred_kind(monkeypatch):
    from app.routers import webhook

    db = _FakeDB()
    asset = _asset()
    delivered = []
    result = reply_engine.ReplyResult(
        text="Here is the file you asked for.",
        intent="file_request",
        routing="file",
        sources=(reply_engine.ReplySource("doc-1", 1.0),),
        preferred_kind="image",
    )
    monkeypatch.setattr(webhook.media_service, "is_configured", lambda: True)
    monkeypatch.setattr(webhook, "SessionLocal", _SessionFactory(db))
    monkeypatch.setattr(
        webhook.media_service,
        "select_attachments",
        lambda session, **kwargs: delivered.append(("select", kwargs)) or [asset],
    )
    monkeypatch.setattr(
        webhook.media_service,
        "deliver_attachments",
        lambda session, phone, assets: delivered.append(("deliver", phone, assets)) or 1,
    )

    webhook._deliver_attachments("232760000000", result)

    assert delivered[0] == (
        "select",
        {
            "menu_key": None,
            "sources": (reply_engine.ReplySource("doc-1", 1.0),),
            "preferred_kind": "image",
        },
    )
    assert delivered[1] == ("deliver", "232760000000", [asset])


def test_deliver_attachments_skips_when_not_configured(monkeypatch):
    from app.routers import webhook

    called = []
    monkeypatch.setattr(webhook.media_service, "is_configured", lambda: False)
    monkeypatch.setattr(
        webhook.media_service,
        "deliver_attachments",
        lambda *a, **k: called.append(1),
    )

    webhook._deliver_attachments(
        "232760000000", reply_engine.ReplyResult(text="x", menu_key="menu_fees")
    )
    assert called == []


def test_deliver_attachments_selects_and_delivers(monkeypatch):
    from app.routers import webhook

    db = _FakeDB()
    asset = _asset()
    delivered = []
    monkeypatch.setattr(webhook.media_service, "is_configured", lambda: True)
    monkeypatch.setattr(webhook, "SessionLocal", _SessionFactory(db))
    monkeypatch.setattr(
        webhook.media_service,
        "select_attachments",
        lambda session, **kwargs: delivered.append(("select", kwargs)) or [asset],
    )
    monkeypatch.setattr(
        webhook.media_service,
        "deliver_attachments",
        lambda session, phone, assets: delivered.append(("deliver", phone, assets)) or 1,
    )

    webhook._deliver_attachments(
        "232760000000", reply_engine.ReplyResult(text="x", menu_key="menu_fees")
    )

    assert delivered[0] == (
        "select",
        {"menu_key": "menu_fees", "sources": (), "preferred_kind": None},
    )
    assert delivered[1][0] == "deliver"
    assert delivered[1][2] == [asset]
    assert db.closed == 1


def test_answer_and_persist_delivers_attachments_after_text(monkeypatch):
    from app.routers import webhook

    order = []
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda phone: False)
    monkeypatch.setattr(webhook.dedupe, "claim_recent_text", lambda phone, text: True)
    monkeypatch.setattr(
        webhook.chat_store,
        "quick_reply_result",
        lambda phone, text: reply_engine.ReplyResult(
            text="Fees answer", intent="fees", routing="menu", menu_key="menu_fees"
        ),
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda phone, text: order.append(("text", text)) or {"ok": 1},
    )
    monkeypatch.setattr(webhook, "SessionLocal", _SessionFactory(_FakeDB()))
    monkeypatch.setattr(webhook.media_service, "is_configured", lambda: True)
    monkeypatch.setattr(
        webhook.media_service,
        "select_attachments",
        lambda db, **kwargs: [_asset(owner_type="menu_item", owner_id="menu_fees")],
    )
    monkeypatch.setattr(
        webhook.media_service,
        "deliver_attachments",
        lambda db, phone, assets: order.append(("attachments", len(assets))) or 1,
    )
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.support_service, "SUPPORT_INTENTS", ())

    reply, routing = webhook._answer_and_persist("232760000000", "1")

    assert routing == "menu"
    assert reply
    assert order[0][0] == "text"
    assert order[1] == ("attachments", 1)


def _admin_overrides(db):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_admin] = lambda: SimpleNamespace(
        id=uuid4(), role="admin"
    )


def test_admin_media_upload_returns_503_when_unconfigured():
    db = _FakeDB()
    _admin_overrides(db)

    response = client.post(
        "/admin/media",
        data={
            "owner_type": "menu_item",
            "owner_id": "menu_fees",
            "attachable": "true",
            "visibility": "student",
        },
        files={"file": ("fees.png", b"\x89PNG", "image/png")},
    )

    assert response.status_code == 503
    assert db.added == []


def test_admin_media_upload_creates_asset(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    db = _FakeDB()
    _admin_overrides(db)

    response = client.post(
        "/admin/media",
        data={
            "owner_type": "menu_item",
            "owner_id": "menu_fees",
            "attachable": "true",
            "visibility": "student",
        },
        files={"file": ("fees.png", b"\x89PNG-data", "image/png")},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["owner_type"] == "menu_item"
    assert body["kind"] == "image"
    assert body["filename"] == "fees.png"
    assert db.added


def test_admin_media_upload_rejects_bad_owner_and_mime(monkeypatch):
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    db = _FakeDB()
    _admin_overrides(db)

    bad_owner = client.post(
        "/admin/media",
        data={"owner_type": "student", "owner_id": "x"},
        files={"file": ("a.png", b"\x89PNG", "image/png")},
    )
    bad_mime = client.post(
        "/admin/media",
        data={"owner_type": "menu_item", "owner_id": "menu_fees"},
        files={"file": ("a.exe", b"MZ", "application/x-msdownload")},
    )

    assert bad_owner.status_code == 422
    assert bad_mime.status_code == 422
    assert db.added == []


def test_admin_media_list_get_patch_delete():
    asset = _asset(owner_type="menu_item", owner_id="menu_fees")
    db = _FakeDB(rows=[asset], first=asset)
    _admin_overrides(db)

    listed = client.get("/admin/media", params={"owner_type": "menu_item"})
    fetched = client.get(f"/admin/media/{asset.id}")
    patched = client.patch(
        f"/admin/media/{asset.id}",
        json={"attachable": False, "visibility": "internal"},
    )
    removed = client.delete(f"/admin/media/{asset.id}")

    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert fetched.status_code == 200
    assert patched.status_code == 200
    assert patched.json()["visibility"] == "internal"
    assert removed.status_code == 204
    assert db.deleted == [asset]


def test_upload_pdf_archives_original_bytes(monkeypatch):
    from app.routers import documents

    doc = SimpleNamespace(id=uuid4(), title="Fees", category=None, chunked=True)
    monkeypatch.setattr(
        documents.ingest_service,
        "ingest_pdf_bytes",
        lambda db, data, **kwargs: doc,
    )
    archived = []
    monkeypatch.setattr(
        documents.media_service,
        "archive_document_original",
        lambda db, doc_id, data, filename, mime_type="application/pdf": archived.append(
            (doc_id, data, filename, mime_type)
        )
        or True,
    )
    _admin_overrides(_FakeDB())

    response = client.post(
        "/documents/pdf",
        data={"title": "Fees"},
        files={"file": ("fees.pdf", b"%PDF-1.4 data", "application/pdf")},
    )

    assert response.status_code == 201, response.text
    assert archived == [(doc.id, b"%PDF-1.4 data", "fees.pdf", "application/pdf")]


class _DocDB(_FakeDB):
    def __init__(self, document, rows=None):
        super().__init__(rows=rows, first=None)
        self.document = document

    def get(self, model, key):
        return self.document


def _doc(title="Fee Schedule 2026"):
    return SimpleNamespace(id=uuid4(), title=title)


def test_document_original_lists_replaces_and_deletes(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    doc = _doc()
    old = _asset(owner_id=str(doc.id), filename="old.pdf", sha256="old", storage_path="document/x/old.pdf")
    db = _DocDB(doc, rows=[old])
    _admin_overrides(db)

    listed = client.get(f"/documents/{doc.id}/original")
    assert listed.status_code == 200
    assert [row["filename"] for row in listed.json()] == ["old.pdf"]

    replaced = client.put(
        f"/documents/{doc.id}/original",
        data={"attachable": "true"},
        files={"file": ("poster.png", b"\x89PNG-new", "image/png")},
    )
    assert replaced.status_code == 200, replaced.text
    body = replaced.json()
    assert body["owner_type"] == "document"
    assert body["owner_id"] == str(doc.id)
    assert body["filename"] == "poster.png"
    assert body["kind"] == "image"
    assert body["attachable"] is True
    assert db.deleted == [old]
    assert bucket.removed == [old.storage_path]

    db.rows = [db.added[-1]]
    removed = client.delete(f"/documents/{doc.id}/original")
    assert removed.status_code == 200
    assert removed.json() == {"removed": 1}
    assert db.rows[0] in db.deleted


def test_document_original_delete_removes_asset(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    doc = _doc()
    asset = _asset(owner_id=str(doc.id), owner_type="document")
    db = _DocDB(doc, rows=[asset])
    _admin_overrides(db)

    removed = client.delete(f"/documents/{doc.id}/original")

    assert removed.status_code == 200
    assert removed.json() == {"removed": 1}
    assert db.deleted == [asset]
    assert bucket.removed == [asset.storage_path]


def test_document_original_class_list_title_disables_attachable(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    monkeypatch.setattr(media_service, "_bucket", lambda: bucket)
    doc = _doc(title="Semester 3 Class List")
    db = _DocDB(doc)
    _admin_overrides(db)

    response = client.put(
        f"/documents/{doc.id}/original",
        data={"attachable": "true"},
        files={"file": ("list.png", b"\x89PNG-list", "image/png")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["attachable"] is False


def test_document_original_rejects_bad_extension_and_unconfigured(monkeypatch):
    doc = _doc()
    db = _DocDB(doc)
    _admin_overrides(db)

    bad = client.put(
        f"/documents/{doc.id}/original",
        files={"file": ("notes.exe", b"MZ", "application/octet-stream")},
    )
    assert bad.status_code == 422

    monkeypatch.setattr(media_service, "is_configured", lambda: False)
    media_service.reset_client()
    unconfigured = client.put(
        f"/documents/{doc.id}/original",
        files={"file": ("fees.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert unconfigured.status_code == 503
    media_service.reset_client()


def test_upload_pdf_rejects_oversize(monkeypatch):
    from app.routers import documents

    monkeypatch.setattr(settings, "MEDIA_MAX_PDF_BYTES", 4)
    monkeypatch.setattr(documents.ingest_service, "MAX_PDF_BYTES", 4)
    _admin_overrides(_FakeDB())

    response = client.post(
        "/documents/pdf",
        data={"title": "Fees"},
        files={"file": ("fees.pdf", b"%PDF-1.4 too large", "application/pdf")},
    )

    assert response.status_code == 413


def test_delete_document_removes_media(monkeypatch):
    from app.routers import documents

    doc = SimpleNamespace(id=uuid4())

    class _DocDB:
        def __init__(self):
            self.deleted = []
            self.commits = 0

        def get(self, model, key):
            return doc

        def delete(self, obj):
            self.deleted.append(obj)

        def commit(self):
            self.commits += 1

    cleaned = []
    monkeypatch.setattr(
        documents.media_service,
        "delete_document_media",
        lambda db, doc_id: cleaned.append(doc_id) or 1,
    )
    monkeypatch.setattr(documents.ingest_service, "invalidate_knowledge_caches", lambda: None)
    db = _DocDB()

    documents.delete_document(doc.id, _admin=None, db=db)

    assert cleaned == [doc.id]
    assert db.deleted == [doc]
    assert db.commits == 1


def test_admin_media_missing_asset_is_404(monkeypatch):
    db = _FakeDB(first=None)
    _admin_overrides(db)

    assert client.get(f"/admin/media/{uuid4()}").status_code == 404
    assert client.patch(
        f"/admin/media/{uuid4()}", json={"attachable": False}
    ).status_code == 404
    assert client.delete(f"/admin/media/{uuid4()}").status_code == 404
