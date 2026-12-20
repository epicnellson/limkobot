"""Durable per-sender conversation state (Phase 2A).

A ``SessionState`` is the bot's place in a conversation plus a small JSON bag
for the current topic::

    new -> awaiting_verification -> in_flow -> free_chat
                        |                         |
                        +-----> menu_shown <------+
    any -> human_handoff / ended

State is stored in ``conversation_states`` when Postgres is configured and
falls back to an in-process dict otherwise. Rows expire after
``SESSION_TTL_HOURS`` of inactivity; the next message from that sender starts a
fresh session. The in-memory path is not shared between Render instances, so
callers that already hold a database session should pass it as ``db``.
"""

from __future__ import annotations

import logging
import threading
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Protocol

from app.config import settings
from app.database import SessionLocal
from app.models import ConversationState

logger = logging.getLogger(__name__)

NEW = "new"
AWAITING_VERIFICATION = "awaiting_verification"
MENU_SHOWN = "menu_shown"
IN_FLOW = "in_flow"
FREE_CHAT = "free_chat"
ENDED = "ended"
HUMAN_HANDOFF = "human_handoff"

STATES = (
    NEW,
    AWAITING_VERIFICATION,
    MENU_SHOWN,
    IN_FLOW,
    FREE_CHAT,
    ENDED,
    HUMAN_HANDOFF,
)

DEFAULT_TTL_HOURS = 24.0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ttl_seconds() -> float:
    """Effective session TTL in seconds (<= 0 disables expiry)."""
    raw = getattr(settings, "SESSION_TTL_HOURS", DEFAULT_TTL_HOURS)
    try:
        hours = float(raw)
    except (TypeError, ValueError):
        hours = DEFAULT_TTL_HOURS
    return hours * 3600


@dataclass
class SessionState:
    phone_number: str
    state: str = NEW
    data: dict[str, Any] = field(default_factory=dict)
    last_activity_at: datetime | None = None
    expires_at: datetime | None = None
    version: int = 0

    def expired(self, now: datetime | None = None) -> bool:
        edge = _as_utc(self.expires_at)
        if edge is None:
            return False
        return edge <= (now or _utcnow())

    def copy(self) -> "SessionState":
        return SessionState(
            phone_number=self.phone_number,
            state=self.state,
            data=dict(self.data or {}),
            last_activity_at=self.last_activity_at,
            expires_at=self.expires_at,
            version=self.version,
        )


class StateStore(Protocol):
    def get(self, phone_number: str, **kwargs: Any) -> SessionState | None: ...

    def save(
        self,
        phone_number: str,
        *,
        state: str | None = None,
        data: dict[str, Any] | None = None,
        merge: bool = True,
        **kwargs: Any,
    ) -> SessionState: ...

    def reset(self, phone_number: str, **kwargs: Any) -> None: ...

    def clear(self, **kwargs: Any) -> None: ...

    def mutate(
        self,
        phone_number: str,
        fn: Callable[[SessionState], Any],
        *,
        db: Any = None,
        retries: int = 3,
    ) -> Any: ...


def _validate(state: str | None) -> None:
    if state is not None and state not in STATES:
        raise ValueError(f"Unknown conversation state: {state!r}")


def _expiry(now: datetime) -> datetime | None:
    ttl = ttl_seconds()
    if ttl <= 0:
        return None
    return now + timedelta(seconds=ttl)


_NAV_KEYS = ("nav_stack",)


def _replace_data(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Replace topic data while keeping navigation frames the caller omitted."""
    replacement = dict(new)
    for key in _NAV_KEYS:
        if key not in replacement and key in old:
            replacement[key] = old[key]
    return replacement


class MemoryStateStore:
    """Process-local store used when no database is configured."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or _utcnow
        self._rows: dict[str, SessionState] = {}
        self._lock = threading.Lock()

    def get(self, phone_number: str, db: Any = None) -> SessionState | None:
        now = self._clock()
        with self._lock:
            row = self._rows.get(phone_number)
            if row is None:
                return None
            if row.expired(now):
                self._rows.pop(phone_number, None)
                return None
            return row.copy()

    def save(
        self,
        phone_number: str,
        *,
        state: str | None = None,
        data: dict[str, Any] | None = None,
        merge: bool = True,
        db: Any = None,
    ) -> SessionState:
        _validate(state)
        now = self._clock()
        with self._lock:
            row = self._rows.get(phone_number)
            fresh = row is None or row.expired(now)
            if fresh:
                row = SessionState(phone_number=phone_number)
            if state is not None:
                row.state = state
            if data:
                if merge:
                    row.data.update(data)
                else:
                    row.data = _replace_data(row.data, data)
            row.version = 0 if fresh else (row.version or 0) + 1
            row.last_activity_at = now
            row.expires_at = _expiry(now)
            self._rows[phone_number] = row
            return row.copy()

    def mutate(
        self,
        phone_number: str,
        fn: Callable[[SessionState], Any],
        *,
        db: Any = None,
        retries: int = 3,
    ) -> Any:
        now = self._clock()
        with self._lock:
            stored = self._rows.get(phone_number)
            fresh = stored is None or stored.expired(now)
            working = (
                SessionState(phone_number=phone_number)
                if fresh
                else stored.copy()
            )
            result = fn(working)
            if result is None:
                return None
            _validate(working.state)
            working.version = 0 if fresh else (stored.version or 0) + 1
            working.last_activity_at = now
            working.expires_at = _expiry(now)
            self._rows[phone_number] = working.copy()
            return result

    def reset(self, phone_number: str, db: Any = None) -> None:
        with self._lock:
            self._rows.pop(phone_number, None)

    def clear(self, db: Any = None) -> None:
        with self._lock:
            self._rows.clear()


def _row_expired(row: ConversationState, now: datetime) -> bool:
    edge = _as_utc(row.expires_at)
    return edge is not None and edge <= now


class _StateConflict(Exception):
    """Another writer changed the row's version before this update landed."""


def _to_state(row: ConversationState) -> SessionState:
    return SessionState(
        phone_number=row.phone_number,
        state=row.state or NEW,
        data=dict(row.data or {}),
        last_activity_at=_as_utc(row.last_activity_at),
        expires_at=_as_utc(row.expires_at),
        version=int(row.version or 0),
    )


class PostgresStateStore:
    """Store backed by ``conversation_states`` (shared across instances)."""

    def __init__(self, session_factory: Callable[[], Any] | None = None) -> None:
        self._session_factory = session_factory

    def _db(self, db: Any) -> tuple[Any, bool]:
        if db is not None:
            return db, False
        factory = self._session_factory or SessionLocal
        if factory is None:
            raise RuntimeError("database is not configured")
        return factory(), True

    @staticmethod
    def _scope(session: Any, owned: bool):
        # A caller-owned session runs in a savepoint so a state failure never
        # rolls back the caller's own pending work.
        return nullcontext() if owned else session.begin_nested()

    def get(self, phone_number: str, *, db: Any = None) -> SessionState | None:
        session, owned = self._db(db)
        try:
            with self._scope(session, owned):
                row = (
                    session.query(ConversationState)
                    .filter(ConversationState.phone_number == phone_number)
                    .one_or_none()
                )
                if row is None:
                    return None
                if _row_expired(row, _utcnow()):
                    session.delete(row)
                    session.flush()
                    result = None
                else:
                    result = _to_state(row)
            if owned:
                session.commit()
            return result
        finally:
            if owned:
                session.close()

    def save(
        self,
        phone_number: str,
        *,
        state: str | None = None,
        data: dict[str, Any] | None = None,
        merge: bool = True,
        db: Any = None,
    ) -> SessionState:
        _validate(state)
        session, owned = self._db(db)
        try:
            with self._scope(session, owned):
                row = (
                    session.query(ConversationState)
                    .filter(ConversationState.phone_number == phone_number)
                    .one_or_none()
                )
                now = _utcnow()
                if row is None:
                    row = ConversationState(
                        phone_number=phone_number,
                        state=state or NEW,
                        data=dict(data or {}),
                        version=0,
                    )
                    session.add(row)
                elif _row_expired(row, now):
                    row.state = state or NEW
                    row.data = dict(data or {})
                    row.version = 0
                else:
                    if state is not None:
                        row.state = state
                    if data:
                        if merge:
                            merged = dict(row.data or {})
                            merged.update(data)
                            row.data = merged
                        else:
                            row.data = _replace_data(dict(row.data or {}), data)
                    row.version = int(row.version or 0) + 1
                row.last_activity_at = now
                row.expires_at = _expiry(now)
                session.flush()
                result = _to_state(row)
            if owned:
                session.commit()
            return result
        finally:
            if owned:
                session.close()

    def mutate(
        self,
        phone_number: str,
        fn: Callable[[SessionState], Any],
        *,
        db: Any = None,
        retries: int = 3,
    ) -> Any:
        session, owned = self._db(db)
        attempts = max(1, int(retries))
        try:
            for _attempt in range(attempts):
                try:
                    with self._scope(session, owned):
                        row = (
                            session.query(ConversationState)
                            .filter(ConversationState.phone_number == phone_number)
                            .one_or_none()
                        )
                        now = _utcnow()
                        expired = row is not None and _row_expired(row, now)
                        has_row = row is not None and not expired
                        expected = int(row.version or 0) if has_row else None
                        working = (
                            _to_state(row)
                            if has_row
                            else SessionState(phone_number=phone_number)
                        )
                        result = fn(working)
                        if result is None:
                            return None
                        _validate(working.state)
                        expires_at = _expiry(now)
                        if has_row:
                            updated = (
                                session.query(ConversationState)
                                .filter(
                                    ConversationState.phone_number == phone_number,
                                    ConversationState.version == expected,
                                )
                                .update(
                                    {
                                        ConversationState.state: working.state,
                                        ConversationState.data: dict(working.data or {}),
                                        ConversationState.version: expected + 1,
                                        ConversationState.last_activity_at: now,
                                        ConversationState.expires_at: expires_at,
                                    },
                                    synchronize_session=False,
                                )
                            )
                            if updated != 1:
                                raise _StateConflict(phone_number)
                        elif row is not None:
                            # Expired row: replace its contents under CAS on the
                            # version that was observed.
                            updated = (
                                session.query(ConversationState)
                                .filter(
                                    ConversationState.phone_number == phone_number,
                                    ConversationState.version == int(row.version or 0),
                                )
                                .update(
                                    {
                                        ConversationState.state: working.state,
                                        ConversationState.data: dict(working.data or {}),
                                        ConversationState.version: 0,
                                        ConversationState.last_activity_at: now,
                                        ConversationState.expires_at: expires_at,
                                    },
                                    synchronize_session=False,
                                )
                            )
                            if updated != 1:
                                raise _StateConflict(phone_number)
                        else:
                            session.add(
                                ConversationState(
                                    phone_number=phone_number,
                                    state=working.state,
                                    data=dict(working.data or {}),
                                    version=0,
                                    last_activity_at=now,
                                    expires_at=expires_at,
                                )
                            )
                            session.flush()
                    if owned:
                        session.commit()
                    return result
                except _StateConflict:
                    if owned:
                        session.rollback()
                    else:
                        session.expire_all()
                    if _attempt == attempts - 1:
                        raise
            raise _StateConflict(phone_number)
        finally:
            if owned:
                session.close()

    def reset(self, phone_number: str, *, db: Any = None) -> None:
        session, owned = self._db(db)
        try:
            with self._scope(session, owned):
                row = (
                    session.query(ConversationState)
                    .filter(ConversationState.phone_number == phone_number)
                    .one_or_none()
                )
                if row is not None:
                    session.delete(row)
                    session.flush()
            if owned:
                session.commit()
        finally:
            if owned:
                session.close()

    def clear(self, *, db: Any = None) -> None:
        session, owned = self._db(db)
        try:
            with self._scope(session, owned):
                session.query(ConversationState).delete(synchronize_session=False)
                session.flush()
            if owned:
                session.commit()
        finally:
            if owned:
                session.close()


_memory = MemoryStateStore()
_postgres = PostgresStateStore()


def reset_local() -> None:
    """Clear the in-process fallback (tests, or after a configuration change)."""
    _memory.clear()


def _uses_postgres(db: Any) -> bool:
    return db is not None or SessionLocal is not None


def get(phone_number: str, *, db: Any = None) -> SessionState | None:
    """Return the current session state, or None when missing/expired."""
    if _uses_postgres(db):
        try:
            return _postgres.get(phone_number, db=db)
        except Exception:  # noqa: BLE001 - fall back to process memory
            logger.exception("Conversation state lookup failed; using memory")
    return _memory.get(phone_number)


def save(
    phone_number: str,
    *,
    state: str | None = None,
    data: dict[str, Any] | None = None,
    merge: bool = True,
    db: Any = None,
) -> SessionState:
    """Create or update a session, refreshing its activity time and expiry."""
    _validate(state)
    if _uses_postgres(db):
        try:
            return _postgres.save(
                phone_number, state=state, data=data, merge=merge, db=db
            )
        except Exception:  # noqa: BLE001 - fall back to process memory
            logger.exception("Conversation state write failed; using memory")
    return _memory.save(phone_number, state=state, data=data, merge=merge)


def transition(
    phone_number: str, state: str, *, db: Any = None, **data: Any
) -> SessionState:
    """Move a session to ``state`` and merge any extra topic data."""
    return save(phone_number, state=state, data=data or None, db=db)


def mutate(
    phone_number: str,
    fn: Callable[[SessionState], Any],
    *,
    db: Any = None,
    retries: int = 3,
) -> Any:
    """Optimistically mutate a session with compare-and-set on ``version``.

    ``fn`` receives a mutable copy of the session state (or a fresh one) and
    returns a result. When it returns ``None`` nothing is written; otherwise
    the mutated state is persisted with the version incremented. A concurrent
    write causes the whole function to be retried so stale frames are never
    written over a newer turn.
    """
    if _uses_postgres(db):
        try:
            return _postgres.mutate(phone_number, fn, db=db, retries=retries)
        except Exception:  # noqa: BLE001 - fall back to process memory
            logger.exception("Conversation state mutation failed; using memory")
    return _memory.mutate(phone_number, fn, db=db, retries=retries)


def reset(phone_number: str, *, db: Any = None) -> None:
    """Drop a sender's session (for example after a staff handoff is closed)."""
    if _uses_postgres(db):
        try:
            _postgres.reset(phone_number, db=db)
        except Exception:  # noqa: BLE001 - memory reset still applies
            logger.exception("Conversation state reset failed")
    _memory.reset(phone_number)


def clear(*, db: Any = None) -> None:
    """Remove every session (tests and maintenance only)."""
    if _uses_postgres(db):
        try:
            _postgres.clear(db=db)
        except Exception:  # noqa: BLE001
            logger.exception("Conversation state clear failed")
    _memory.clear()


_MENU_ROUTINGS = frozenset({"welcome", "menu"})
_SUPPORT_ROUTINGS = frozenset({"support"})
_ACTIVE_ROUTINGS = frozenset(
    {"onboarding", "class", "timetable", "exam", "registration", "structured", "personal"}
)
_ACTIVE_ONBOARDING = frozenset({"awaiting_identity", "awaiting_name", "id_only"})


def state_for_turn(reply: Any, student: Any = None, new_student: bool = False) -> str:
    """Pick the next state from a reply triple ``(text, intent, routing)``."""
    try:
        intent = reply[1]
        routing = str(reply[2] or "").strip().lower()
    except (TypeError, IndexError):
        intent, routing = None, ""
    if new_student or routing in _MENU_ROUTINGS or intent == "menu":
        return MENU_SHOWN
    if routing in _SUPPORT_ROUTINGS or intent == "support":
        return HUMAN_HANDOFF
    onboarding_state = str(getattr(student, "onboarding_state", "") or "").lower()
    if routing == "onboarding" and onboarding_state not in _ACTIVE_ONBOARDING:
        return FREE_CHAT
    if routing in _ACTIVE_ROUTINGS:
        return IN_FLOW
    if onboarding_state in _ACTIVE_ONBOARDING or getattr(student, "pending_intent", None):
        return IN_FLOW
    return FREE_CHAT
