"""Durable conversation state (Phase 2A)."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base
from app.models import ConversationState
from app.services import state_store
from app.services.state_store import (
    AWAITING_VERIFICATION,
    FREE_CHAT,
    HUMAN_HANDOFF,
    IN_FLOW,
    MENU_SHOWN,
    NEW,
    MemoryStateStore,
    PostgresStateStore,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[ConversationState.__table__])
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _now():
    return datetime.now(timezone.utc)


def test_memory_store_transitions_and_merges_topic_data():
    store = MemoryStateStore()
    phone = "23225000000"

    row = store.save(phone, state=MENU_SHOWN, data={"last_intent": "menu"})
    assert row.state == MENU_SHOWN
    assert row.data == {"last_intent": "menu"}

    row = store.save(phone, state=IN_FLOW, data={"pending": "fees"})
    assert row.state == IN_FLOW
    assert row.data == {"last_intent": "menu", "pending": "fees"}

    row = store.save(phone, state=FREE_CHAT, data={"reset": True}, merge=False)
    assert row.data == {"reset": True}

    store.reset(phone)
    assert store.get(phone) is None


def test_memory_store_starts_fresh_after_expiry(monkeypatch):
    now = [_now()]
    store = MemoryStateStore(clock=lambda: now[0])
    phone = "23225000000"
    monkeypatch.setattr(settings, "SESSION_TTL_HOURS", 1)

    store.save(phone, state=IN_FLOW, data={"old": True})
    now[0] += timedelta(hours=2)

    assert store.get(phone) is None
    row = store.save(phone, state=FREE_CHAT)
    assert row.state == FREE_CHAT
    assert row.data == {}


def test_memory_store_rejects_unknown_states():
    store = MemoryStateStore()
    with pytest.raises(ValueError):
        store.save("23225000000", state="dancing")


def test_ttl_can_be_disabled(monkeypatch):
    monkeypatch.setattr(settings, "SESSION_TTL_HOURS", 0)
    assert state_store.ttl_seconds() == 0
    row = MemoryStateStore().save("23225000000", state=NEW)
    assert row.expires_at is None


def test_postgres_store_round_trip_and_expiry(db):
    store = PostgresStateStore()
    phone = "23225000000"

    store.save(phone, state=MENU_SHOWN, data={"a": 1}, db=db)
    row = store.get(phone, db=db)
    assert row is not None
    assert row.state == MENU_SHOWN
    assert row.data == {"a": 1}

    stored = db.query(ConversationState).one()
    stored.expires_at = _now() - timedelta(seconds=1)
    db.commit()

    assert store.get(phone, db=db) is None
    assert db.query(ConversationState).count() == 0


def test_postgres_store_does_not_merge_expired_data(db):
    store = PostgresStateStore()
    phone = "23225000000"
    db.add(
        ConversationState(
            phone_number=phone,
            state=IN_FLOW,
            data={"old": True},
            last_activity_at=_now(),
            expires_at=_now() - timedelta(seconds=1),
        )
    )
    db.commit()

    row = store.save(phone, state=FREE_CHAT, data={"new": True}, db=db)
    assert row.state == FREE_CHAT
    assert row.data == {"new": True}


def test_postgres_store_reset(db):
    store = PostgresStateStore()
    phone = "23225000000"
    store.save(phone, state=IN_FLOW, db=db)
    store.reset(phone, db=db)
    assert store.get(phone, db=db) is None


class _BrokenSession:
    def query(self, *_args, **_kwargs):
        raise RuntimeError("database is down")

    def rollback(self):
        return None


def test_module_falls_back_to_memory_when_the_database_fails():
    phone = "23225000000"
    row = state_store.save(phone, state=IN_FLOW, db=_BrokenSession())
    assert row.state == IN_FLOW
    assert state_store.get(phone).state == IN_FLOW


def test_state_for_turn_maps_replies():
    assert state_store.state_for_turn(("hi", "welcome", "welcome")) == MENU_SHOWN
    assert state_store.state_for_turn(("menu", "menu", "menu")) == MENU_SHOWN
    assert state_store.state_for_turn(("help", "support", "support")) == HUMAN_HANDOFF
    assert state_store.state_for_turn(("class", "class", "class")) == IN_FLOW
    assert state_store.state_for_turn(("ok", None, "followup")) == FREE_CHAT
    assert (
        state_store.state_for_turn(("hi", "welcome", "welcome"), new_student=True)
        == MENU_SHOWN
    )


def test_state_for_turn_keeps_pending_identity_in_flow():
    class Student:
        onboarding_state = "awaiting_identity"
        pending_intent = None

    assert state_store.state_for_turn(("?", None, "followup"), Student()) == IN_FLOW

    Student.onboarding_state = "complete"
    Student.pending_intent = "exam_schedule"
    assert state_store.state_for_turn(("?", None, "followup"), Student()) == IN_FLOW


def test_awaiting_verification_is_not_downgraded_by_chat_store():
    from app.services import chat_store

    phone = "23225000000"
    state_store.transition(phone, AWAITING_VERIFICATION)

    chat_store._remember_turn(None, phone, ("code?", None, "onboarding"))

    assert state_store.get(phone).state == AWAITING_VERIFICATION


def test_mutate_increments_version_and_noop_does_not_write():
    store = MemoryStateStore()
    phone = "23225000000"
    store.save(phone, state=IN_FLOW, data={"last_intent": "menu"})
    start = store.get(phone).version

    def bump(state):
        state.data["n"] = state.data.get("n", 0) + 1
        return state.data["n"]

    assert store.mutate(phone, bump) == 1
    assert store.get(phone).version == start + 1
    assert store.get(phone).data["n"] == 1

    assert store.mutate(phone, lambda _state: None) is None
    assert store.get(phone).version == start + 1


def test_merge_false_preserves_nav_stack_when_caller_omits_it():
    store = MemoryStateStore()
    phone = "23225000000"
    frames = [{"screen": "menu", "flow": "menu", "key": None}]
    store.save(phone, state=IN_FLOW, data={"nav_stack": frames, "old": True})

    row = store.save(phone, state=FREE_CHAT, data={"last_intent": "x"}, merge=False)

    assert row.data == {"last_intent": "x", "nav_stack": frames}


def test_postgres_mutate_retries_after_version_conflict(db):
    store = PostgresStateStore()
    phone = "23225000000"
    store.save(phone, state=IN_FLOW, db=db)

    class _Filtered:
        def __init__(self, query, owner):
            self._query = query
            self._owner = owner

        def filter(self, *criteria):
            return _Filtered(self._query.filter(*criteria), self._owner)

        def update(self, values, **kwargs):
            if self._owner.fail_update:
                self._owner.fail_update = False
                return 0
            return self._query.update(values, **kwargs)

        def __getattr__(self, name):
            return getattr(self._query, name)

    class _SessionProxy:
        def __init__(self, real):
            self._real = real
            self.fail_update = True

        def query(self, model, *args, **kwargs):
            query = self._real.query(model, *args, **kwargs)
            if model is ConversationState:
                return _Filtered(query, self)
            return query

        def __getattr__(self, name):
            return getattr(self._real, name)

    calls = []

    def fn(state):
        calls.append(state.version)
        state.data["nav_stack"] = [{"screen": "menu", "flow": "menu", "key": None}]
        return len(calls)

    result = store.mutate(phone, fn, db=_SessionProxy(db), retries=3)

    assert result == 2
    assert calls == [0, 0]
    stored = db.query(ConversationState).one()
    assert stored.version == 1
    assert stored.data["nav_stack"] == [
        {"screen": "menu", "flow": "menu", "key": None}
    ]
