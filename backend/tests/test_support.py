import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.database import get_db
from app.dependencies import get_current_account, require_admin
from app.models import Conversation, Message, SupportTicket, User
from app.routers import support
from app.services import support_service, whatsapp_service
from main import app

client = TestClient(app)


class _FakeQuery:
    def __init__(self, rows):
        self._rows = rows

    def join(self, *_args, **_kwargs):
        return self

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeSession:
    def __init__(self, tickets=(), users=(), messages=(), conversations=()):
        self.tickets = {ticket.id: ticket for ticket in tickets}
        self.users = {user.id: user for user in users}
        self.conversations = {conv.id: conv for conv in conversations}
        self.messages = list(messages)
        self.added = []

    def get(self, model, key):
        if model is SupportTicket:
            return self.tickets.get(key)
        if model is User:
            return self.users.get(key)
        if model is Conversation:
            return self.conversations.get(key)
        return None

    def query(self, *models):
        if not models:
            return _FakeQuery([])
        if models[0] is Message:
            return _FakeQuery(self.messages)
        if models[0] is SupportTicket:
            rows = [
                (ticket, self.users.get(ticket.user_id))
                for ticket in self.tickets.values()
                if self.users.get(ticket.user_id) is not None
            ]
            return _FakeQuery(rows)
        return _FakeQuery([])

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, Message):
            obj.id = len(self.messages) + 1
            obj.created_at = obj.created_at or datetime.now(timezone.utc)
            self.messages.append(obj)

    def commit(self):
        pass

    def refresh(self, _obj):
        pass


def _user(role="student", phone="+23277000000", name="Student One"):
    return User(
        id=uuid.uuid4(),
        phone=phone,
        full_name=name,
        role=role,
        is_verified=True,
    )


def _fixture(status="waiting", assigned_user_id=None):
    student = _user()
    admin = _user(role="admin", phone="+23277000001", name="Agent")
    if status == "assigned" and assigned_user_id is None:
        assigned_user_id = admin.id
    conversation = Conversation(
        id=uuid.uuid4(),
        user_id=student.id,
        status="active",
        support_state=status,
        assigned_user_id=assigned_user_id,
    )
    ticket = SupportTicket(
        id=uuid.uuid4(),
        conversation_id=conversation.id,
        user_id=student.id,
        status=status,
        subject="Need help",
        assigned_user_id=assigned_user_id,
        created_at=datetime.now(timezone.utc),
        last_activity_at=datetime.now(timezone.utc),
    )
    session = _FakeSession(
        tickets=[ticket], users=[student, admin], conversations=[conversation]
    )
    return ticket, student, admin, conversation, session


@pytest.fixture(autouse=True)
def _reset_overrides():
    yield
    app.dependency_overrides.clear()


def _as_admin(admin):
    app.dependency_overrides[require_admin] = lambda: admin


def _use_db(session):
    app.dependency_overrides[get_db] = lambda: session


def test_bot_is_paused_without_database():
    assert support_service.bot_is_paused("+23277000000") is False
    assert support_service.open_support_ticket("+23277000000", "help") is None


def test_list_open_tickets():
    _, student, _, _, session = _fixture()
    _use_db(session)
    _as_admin(_user(role="admin", phone="+23277000002", name="Other"))

    response = client.get("/admin/support/tickets")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["student_phone"] == student.phone
    assert payload[0]["status"] == "waiting"


def test_claim_reply_and_resolve(monkeypatch):
    sent = []
    monkeypatch.setattr(
        whatsapp_service, "send_message", lambda to, text: sent.append((to, text)) or {}
    )
    ticket, student, admin, conversation, session = _fixture()
    _use_db(session)
    _as_admin(admin)

    claimed = client.post(f"/admin/support/tickets/{ticket.id}/claim")
    assert claimed.status_code == 200
    assert claimed.json()["status"] == "assigned"
    assert str(ticket.assigned_user_id) == str(admin.id)
    assert conversation.support_state == "assigned"

    other = _user(role="admin", phone="+23277000003", name="Other")
    session.users[other.id] = other
    _as_admin(other)
    conflict = client.post(f"/admin/support/tickets/{ticket.id}/claim")
    assert conflict.status_code == 409

    blocked = client.post(
        f"/admin/support/tickets/{ticket.id}/messages", json={"body": "Hello"}
    )
    assert blocked.status_code == 409

    _as_admin(admin)
    replied = client.post(
        f"/admin/support/tickets/{ticket.id}/messages", json={"body": "Hello there"}
    )
    assert replied.status_code == 201
    assert replied.json()["sender"] == "agent"
    assert replied.json()["sender_user_id"] == str(admin.id)
    assert sent == [(student.phone, "Hello there")]

    detail = client.get(f"/admin/support/tickets/{ticket.id}")
    assert detail.status_code == 200
    assert detail.json()["messages"][-1]["body"] == "Hello there"

    resolved = client.post(f"/admin/support/tickets/{ticket.id}/resolve")
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert conversation.support_state == "bot"
    assert conversation.assigned_user_id is None


def test_reply_requires_claim():
    ticket, _, admin, _, session = _fixture()
    _use_db(session)
    _as_admin(admin)

    response = client.post(
        f"/admin/support/tickets/{ticket.id}/messages", json={"body": "Hi"}
    )
    assert response.status_code == 409


def test_canned_replies():
    app.dependency_overrides[get_current_account] = lambda: SimpleNamespace(
        role="admin"
    )
    response = client.get("/support/canned-replies")
    assert response.status_code == 200
    assert response.json()


def test_missing_ticket_returns_404():
    _, _, admin, _, session = _fixture()
    _use_db(session)
    _as_admin(admin)

    response = client.get(f"/admin/support/tickets/{uuid.uuid4()}")
    assert response.status_code == 404


def test_ticket_serialization_helpers():
    ticket, student, _, _, _ = _fixture()
    payload = support._ticket_dict(ticket, student)
    assert payload["id"] == str(ticket.id)
    assert payload["student_name"] == student.full_name


def test_voice_reply(monkeypatch):
    ticket, student, admin, _, session = _fixture("assigned")
    _use_db(session)
    _as_admin(admin)

    sent = []
    monkeypatch.setattr(
        support.voice_service,
        "transcode_for_whatsapp",
        lambda data: b"OggS-transcoded",
    )
    monkeypatch.setattr(
        support.whatsapp_service, "upload_media", lambda *a, **k: "media-123"
    )
    monkeypatch.setattr(
        support.whatsapp_service,
        "send_audio",
        lambda to, media_id: sent.append((to, media_id)) or {"id": "wamid"},
    )

    response = client.post(
        f"/admin/support/tickets/{ticket.id}/voice",
        files={"audio": ("voice.webm", b"raw-browser-audio", "audio/webm")},
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["message_type"] == "audio"
    assert payload["body"] == "[voice note]"
    assert payload["sender"] == "agent"
    assert sent == [(student.phone, "media-123")]


def test_voice_reply_rejects_unreadable_audio(monkeypatch):
    ticket, _, admin, _, session = _fixture("assigned")
    _use_db(session)
    _as_admin(admin)
    monkeypatch.setattr(
        support.voice_service, "transcode_for_whatsapp", lambda data: None
    )

    response = client.post(
        f"/admin/support/tickets/{ticket.id}/voice",
        files={"audio": ("voice.webm", b"not-audio", "audio/webm")},
    )
    assert response.status_code == 422


def test_voice_transcode_produces_ogg():
    pytest.importorskip("av")
    import io
    import wave

    from app.services.voice_service import transcode_for_whatsapp

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x01" * 8000)

    audio = transcode_for_whatsapp(buffer.getvalue())
    assert audio
    assert audio.startswith(b"OggS")


def test_notify_new_ticket_emails_every_recipient(monkeypatch):
    sent = []
    monkeypatch.setattr(support_service.settings, "SUPPORT_NOTIFY_EMAILS", "a@x, b@y")
    monkeypatch.setattr(
        support_service.email_service,
        "send_email",
        lambda to, subject, body: sent.append((to, subject)),
    )

    support_service._notify_new_ticket(_user(), "I need help")

    assert [to for to, _ in sent] == ["a@x", "b@y"]


def test_notification_status_flags_missing_credentials(monkeypatch):
    monkeypatch.setattr(support_service.settings, "SUPPORT_NOTIFY_EMAILS", "a@x")
    monkeypatch.setattr(support_service.settings, "EMAIL_USER", "bot@x")
    monkeypatch.setattr(support_service.settings, "EMAIL_PASSWORD", "")

    status = support_service.notification_status()

    assert status["email_configured"] is False
    assert status["recipients"] == 1
    assert status["uses_admin_email"] is False


def test_notification_status_ready_with_admin_fallback(monkeypatch):
    monkeypatch.setattr(support_service.settings, "SUPPORT_NOTIFY_EMAILS", "")
    monkeypatch.setattr(support_service.settings, "ADMIN_EMAIL", "admin@x")
    monkeypatch.setattr(support_service.settings, "EMAIL_USER", "bot@x")
    monkeypatch.setattr(support_service.settings, "EMAIL_PASSWORD", "secret")

    status = support_service.notification_status()

    assert status["email_configured"] is True
    assert status["recipients"] == 1
    assert status["uses_admin_email"] is True
