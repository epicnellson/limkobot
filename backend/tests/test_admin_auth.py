import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.database import get_db
from app.services import auth_service
from main import app

client = TestClient(app)

DOCUMENT_ID = str(uuid.uuid4())
USER_ID = str(uuid.uuid4())

ADMIN_ROUTES = [
    ("GET", "/admin/dashboard/stats"),
    ("GET", "/admin/users"),
    ("PATCH", "/admin/users/{user_id}/role"),
    ("GET", "/admin/conversations"),
    ("GET", "/admin/analytics/messages"),
    ("POST", "/admin/knowledge-base"),
    ("GET", "/admin/flags"),
    ("GET", "/admin/diagnostics/voice"),
    ("POST", "/admin/diagnostics/voice/warm"),
    ("POST", "/admin/registered-phones/import"),
    ("GET", "/admin/registered-phones/imports"),
    ("GET", "/admin/menu"),
    ("PUT", "/admin/menu"),
    ("GET", "/admin/faculty"),
    ("POST", "/admin/faculty/import"),
    ("POST", "/admin/finance/import"),
    ("GET", "/admin/analytics/feedback"),
    ("POST", "/admin/media"),
    ("GET", "/admin/media"),
    ("GET", "/admin/media/{media_id}"),
    ("PATCH", "/admin/media/{media_id}"),
    ("DELETE", "/admin/media/{media_id}"),
    ("POST", "/auth/staff/unlock"),
    ("GET", "/documents"),
    ("POST", "/documents"),
    ("POST", "/documents/pdf"),
    ("GET", "/documents/search"),
    ("GET", "/documents/{document_id}"),
    ("PATCH", "/documents/{document_id}"),
    ("DELETE", "/documents/{document_id}"),
    ("POST", "/documents/{document_id}/rechunk"),
    ("GET", "/documents/{document_id}/chunks"),
]


class _FakeQuery:
    def __init__(self, user):
        self._user = user

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._user


class _FakeSession:
    def __init__(self, user):
        self._user = user

    def get(self, _model, _key):
        return self._user

    def query(self, _model):
        return _FakeQuery(self._user)

    def close(self):
        pass


def _student():
    return SimpleNamespace(
        id=uuid.uuid4(),
        phone="+23277000010",
        full_name="Student",
        student_id=None,
        email="student@limkobot.test",
        role="student",
        is_verified=True,
    )


def _resolve(path):
    return (
        path.replace("{document_id}", DOCUMENT_ID)
        .replace("{media_id}", str(uuid.uuid4()))
        .replace("{user_id}", USER_ID)
    )


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
def test_admin_routes_require_authentication(method, path):
    app.dependency_overrides[get_db] = lambda: _FakeSession(None)

    response = client.request(method, _resolve(path))

    assert response.status_code == 401, (method, path, response.status_code, response.text)


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
def test_admin_routes_reject_student_role_token(method, path):
    student = _student()
    app.dependency_overrides[get_db] = lambda: _FakeSession(student)
    token = auth_service.create_access_token(
        str(student.id), student.phone, student.role
    )

    response = client.request(
        method, _resolve(path), headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 403, (method, path, response.status_code, response.text)
