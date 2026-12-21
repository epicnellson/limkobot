import logging
import uuid
from types import SimpleNamespace

from fastapi import Request
from fastapi.testclient import TestClient

from app import bootstrap
from app.config import settings
from app.database import get_db
from app.routers import auth
from app.services import email_service, memory_store, rate_limit, student_store
from app.services.client_ip import client_ip
from app.services.privacy import mask_email, mask_identifier, mask_phone
from main import app

client = TestClient(app)


def setup_function(_):
    memory_store.reset()
    rate_limit.reset()


def test_privacy_masks_hide_raw_values():
    assert mask_phone("+260760123456") == "26***56"
    assert mask_phone("123") == "***"
    assert mask_phone(None) == "<none>"
    assert mask_email("alice@example.com") == "a***@example.com"
    assert mask_email("no-at-sign") == "***"
    assert mask_email(None) == "<none>"
    assert mask_identifier("203.0.113.7") == "20***.7"
    assert mask_identifier("alice@example.com") == "a***@example.com"
    assert mask_identifier("abc") == "***"


def test_otp_request_unregistered_number_is_silent(monkeypatch):
    sent = []
    monkeypatch.setattr(auth, "send_message", lambda to, text: sent.append((to, text)))
    phone = "+260760555001"

    response = client.post("/auth/otp/request", json={"phone_number": phone})

    assert response.status_code == 200
    assert response.json() == {"status": "sent", "expires_in_minutes": 5}
    assert sent == []
    assert memory_store.get_active_otp(phone) is None
    assert memory_store._students == {}


def test_otp_request_registered_number_sends_code(monkeypatch):
    sent = []
    monkeypatch.setattr(auth, "send_message", lambda to, text: sent.append((to, text)))
    phone = "+260760555002"
    memory_store.register_phone(phone)

    response = client.post("/auth/otp/request", json={"phone_number": phone})

    assert response.status_code == 200
    assert response.json() == {"status": "sent", "expires_in_minutes": 5}
    assert len(sent) == 1
    assert sent[0][0] == phone
    assert "5 minutes" in sent[0][1]
    otp = memory_store.get_active_otp(phone)
    assert otp is not None
    assert otp["code"] in sent[0][1]


def test_otp_request_phone_limit_is_three_per_minute(monkeypatch):
    monkeypatch.setattr(auth, "send_message", lambda to, text: None)
    phone = "+260760555003"
    memory_store.register_phone(phone)

    for index in range(3):
        response = client.post(
            "/auth/otp/request",
            json={"phone_number": phone},
            headers={"X-Forwarded-For": f"198.51.100.{index}, 203.0.113.10"},
        )
        assert response.status_code == 200, response.text

    blocked = client.post(
        "/auth/otp/request",
        json={"phone_number": phone},
        headers={"X-Forwarded-For": "198.51.100.99, 203.0.113.10"},
    )
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": auth.OTP_REQUEST_GENERIC_DETAIL}


def test_otp_request_ip_limit_uses_rightmost_forwarded_entry(monkeypatch):
    monkeypatch.setattr(auth, "send_message", lambda to, text: None)
    proxy_ip = "203.0.113.20"
    for index in range(10):
        phone = f"+260760556{index:03d}"
        response = client.post(
            "/auth/otp/request",
            json={"phone_number": phone},
            headers={"X-Forwarded-For": f"198.51.100.{index}, {proxy_ip}"},
        )
        assert response.status_code == 200, (index, response.text)

    blocked = client.post(
        "/auth/otp/request",
        json={"phone_number": "+260760556200"},
        headers={"X-Forwarded-For": f"198.51.100.200, {proxy_ip}"},
    )
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": auth.OTP_REQUEST_GENERIC_DETAIL}

    fresh_ip = client.post(
        "/auth/otp/request",
        json={"phone_number": "+260760556201"},
        headers={"X-Forwarded-For": "198.51.100.200, 203.0.113.21"},
    )
    assert fresh_ip.status_code == 200


def _request(headers=(), client_addr=("10.0.0.5", 443)):
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": list(headers),
    }
    if client_addr is not None:
        scope["client"] = client_addr
    return Request(scope)


def test_client_ip_prefers_rightmost_non_empty_forwarded_entry():
    forwarded = _request([(b"x-forwarded-for", b"198.51.100.7, , 203.0.113.9")])
    assert client_ip(forwarded) == "203.0.113.9"

    blank = _request([(b"x-forwarded-for", b", , ")])
    assert client_ip(blank) == "10.0.0.5"

    direct = _request()
    assert client_ip(direct) == "10.0.0.5"

    unknown = _request(client_addr=None)
    assert client_ip(unknown) == "unknown"


def test_otp_verify_phone_limit_is_ten_per_fifteen_minutes():
    phone = "+260760557001"
    for index in range(10):
        response = client.post(
            "/auth/otp/verify",
            json={"phone_number": phone, "code": "000000"},
            headers={"X-Forwarded-For": f"198.51.100.{index}"},
        )
        assert response.status_code == 401, (index, response.text)

    blocked = client.post(
        "/auth/otp/verify",
        json={"phone_number": phone, "code": "000000"},
        headers={"X-Forwarded-For": "198.51.100.50"},
    )
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": auth.OTP_VERIFY_GENERIC_DETAIL}


def test_otp_verify_ip_limit_is_twenty_per_fifteen_minutes():
    for index in range(20):
        phone = f"+260760558{index:03d}"
        response = client.post(
            "/auth/otp/verify",
            json={"phone_number": phone, "code": "000000"},
            headers={"X-Forwarded-For": "203.0.113.30"},
        )
        assert response.status_code == 401, (index, response.text)

    blocked = client.post(
        "/auth/otp/verify",
        json={"phone_number": "+260760558099", "code": "000000"},
        headers={"X-Forwarded-For": "203.0.113.30"},
    )
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": auth.OTP_VERIFY_GENERIC_DETAIL}


def test_otp_verify_success_clears_phone_attempt_window(monkeypatch):
    monkeypatch.setattr(auth, "send_message", lambda to, text: None)
    phone = "+260760559001"
    memory_store.register_phone(phone)
    assert (
        client.post("/auth/otp/request", json={"phone_number": phone}).status_code
        == 200
    )
    code = memory_store.get_active_otp(phone)["code"]
    headers = {"X-Forwarded-For": "203.0.113.40"}

    for _ in range(4):
        response = client.post(
            "/auth/otp/verify",
            json={"phone_number": phone, "code": "000000"},
            headers=headers,
        )
        assert response.status_code == 401

    verified = client.post(
        "/auth/otp/verify", json={"phone_number": phone, "code": code}, headers=headers
    )
    assert verified.status_code == 200

    for _ in range(9):
        response = client.post(
            "/auth/otp/verify",
            json={"phone_number": phone, "code": "000000"},
            headers=headers,
        )
        assert response.status_code == 401
    tenth = client.post(
        "/auth/otp/verify",
        json={"phone_number": phone, "code": "000000"},
        headers=headers,
    )
    assert tenth.status_code == 401
    blocked = client.post(
        "/auth/otp/verify",
        json={"phone_number": phone, "code": "000000"},
        headers=headers,
    )
    assert blocked.status_code == 429


def _broken_session_factory():
    raise RuntimeError("database down")


def test_student_store_db_failure_logs_masked_phone(monkeypatch, caplog):
    phone = "+260760660001"
    monkeypatch.setattr(student_store, "SessionLocal", _broken_session_factory)
    memory_store.reset()

    with caplog.at_level(logging.WARNING, logger="app.services.student_store"):
        result = student_store.request_otp(phone)
    assert result["code"]
    assert phone not in caplog.text
    assert mask_phone(phone) in caplog.text

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.student_store"):
        assert student_store.verify_otp(phone, "000000") is None
    assert phone not in caplog.text
    assert mask_phone(phone) in caplog.text


def test_email_service_skip_logs_masked_recipient(monkeypatch, caplog):
    monkeypatch.setattr(email_service.settings, "EMAIL_USER", "")
    monkeypatch.setattr(email_service.settings, "EMAIL_PASSWORD", "")

    with caplog.at_level(logging.INFO, logger="app.services.email_service"):
        email_service.send_email("alice@example.com", "Hello", "Body")

    assert "alice@example.com" not in caplog.text
    assert "a***@example.com" in caplog.text


class _EmptyQuery:
    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return None


class _BootstrapDb:
    def __init__(self):
        self.added = []

    def query(self, _model):
        return _EmptyQuery()

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        pass

    def refresh(self, _obj):
        pass


def test_bootstrap_seed_logs_masked_admin_email(monkeypatch, caplog):
    monkeypatch.setattr(bootstrap.settings, "ADMIN_EMAIL", "admin@limkobot.test")
    monkeypatch.setattr(bootstrap.settings, "ADMIN_PASSWORD", "secret123")
    monkeypatch.setattr(bootstrap.settings, "ADMIN_PHONE", "+23277000001")
    monkeypatch.setattr(bootstrap.settings, "ADMIN_NAME", "Admin")

    with caplog.at_level(logging.INFO, logger="app.bootstrap"):
        user = bootstrap.ensure_admin(_BootstrapDb())

    assert user is not None
    assert "admin@limkobot.test" not in caplog.text
    assert "a***@limkobot.test" in caplog.text


def test_shared_limiter_failure_logs_masked_sender(monkeypatch, caplog):
    phone = "+260760670001"
    monkeypatch.setattr(rate_limit, "SessionLocal", _broken_session_factory)
    monkeypatch.setattr(rate_limit, "engine", None)

    with caplog.at_level(logging.WARNING, logger="app.services.rate_limit"):
        assert rate_limit._allow_shared(phone, 1, 60) is None

    assert phone not in caplog.text
    assert mask_identifier(phone) in caplog.text


class _OneOrNoneQuery:
    def __init__(self, student):
        self._student = student

    def filter(self, *_args, **_kwargs):
        return self

    def one_or_none(self):
        return self._student


class _FakeRegisterStudent:
    def __init__(self, phone_number, registered_phone=None):
        self.phone_number = phone_number
        self.registered_phone = registered_phone


class _FakeRegisterSession:
    def __init__(self, student):
        self.student = student
        self.commits = 0

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def query(self, _model):
        return _OneOrNoneQuery(self.student)

    def commit(self):
        self.commits += 1


def test_register_phone_db_missing_student_logs_masked_phone(monkeypatch, caplog):
    phone = "+260760680001"
    session = _FakeRegisterSession(None)
    monkeypatch.setattr(student_store, "SessionLocal", lambda: session)

    with caplog.at_level(logging.WARNING, logger="app.services.student_store"):
        result = student_store.register_phone(phone)

    assert result is False
    assert session.commits == 0
    assert phone not in caplog.text
    assert mask_phone(phone) in caplog.text


def test_register_phone_db_already_set_logs_masked_phone(monkeypatch, caplog):
    phone = "+260760680002"
    student = _FakeRegisterStudent(phone, registered_phone="+260760123456")
    session = _FakeRegisterSession(student)
    monkeypatch.setattr(student_store, "SessionLocal", lambda: session)

    with caplog.at_level(logging.WARNING, logger="app.services.student_store"):
        result = student_store.register_phone(phone)

    assert result is False
    assert student.registered_phone == "+260760123456"
    assert session.commits == 0
    assert phone not in caplog.text
    assert mask_phone(phone) in caplog.text


def test_register_phone_db_assigns_missing_registered_phone(monkeypatch):
    phone = "+260760680003"
    student = _FakeRegisterStudent(phone, registered_phone=None)
    session = _FakeRegisterSession(student)
    monkeypatch.setattr(student_store, "SessionLocal", lambda: session)

    assert student_store.register_phone(phone) is True
    assert student.registered_phone == phone
    assert session.commits == 1


def test_client_ip_trusted_proxy_count_defaults_to_one():
    assert settings.TRUSTED_PROXY_COUNT == 1


def test_client_ip_ignores_header_when_no_trusted_proxies(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 0)
    request = _request([(b"x-forwarded-for", b"198.51.100.7, 203.0.113.9")])
    assert client_ip(request) == "10.0.0.5"


def test_client_ip_uses_nth_entry_from_right_for_two_trusted_proxies(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 2)
    request = _request(
        [(b"x-forwarded-for", b"198.51.100.7, 203.0.113.9, 192.0.2.44")]
    )
    assert client_ip(request) == "203.0.113.9"


def test_client_ip_short_header_falls_back_to_leftmost_entry(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 2)
    request = _request([(b"x-forwarded-for", b"198.51.100.7")])
    assert client_ip(request) == "198.51.100.7"


class _FakeStaffFirstQuery:
    def __init__(self, user):
        self._user = user

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._user


class _FakeStaffDb:
    def __init__(self, user):
        self._user = user

    def query(self, _model):
        return _FakeStaffFirstQuery(self._user)

    def close(self):
        pass


def test_staff_login_clears_ip_counter_after_success(monkeypatch):
    staff = SimpleNamespace(
        id=uuid.uuid4(),
        phone="+260760680004",
        full_name="Staff",
        student_id=None,
        email="staff@limkobot.test",
        role="admin",
        is_verified=True,
        hashed_password="stored-hash",
    )
    app.dependency_overrides[get_db] = lambda: _FakeStaffDb(staff)
    monkeypatch.setattr(auth.auth_service, "verify_password", lambda *_a, **_k: True)
    monkeypatch.setattr(auth, "STAFF_LOGIN_IP_LIMIT", 2)
    ip = "10.0.0.5"
    assert (
        rate_limit.allow_action(
            "staff_login_ip", ip, 2, auth.STAFF_LOGIN_WINDOW_SECONDS
        )
        is True
    )
    try:
        response = client.post(
            "/auth/staff/login",
            json={"email": "staff@limkobot.test", "password": "secret-password"},
            headers={"x-forwarded-for": ip},
        )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert (
        rate_limit.allow_action(
            "staff_login_ip", ip, 2, auth.STAFF_LOGIN_WINDOW_SECONDS
        )
        is True
    )
