"""Configurable WhatsApp menu definitions.

Code owns the stable keys, intents and answer modes; the ``menu_items`` table
(seeded by migration 014) owns the student-facing title, description, content
and order so staff can edit the menu without a deploy. Reads are cached briefly
so every incoming message does not hit the database.
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)

ROW_ID_PREFIX = "menu_"
MAX_ROW_TITLE = 24
MAX_ROW_DESCRIPTION = 72
MAX_ROWS = 10
MAX_TITLE = 80
MAX_DESCRIPTION = 160

DEFAULT_ITEMS: tuple[dict, ...] = (
    {
        "key": "fees",
        "title": "Fees",
        "description": "Tuition and other fees",
        "intent": "fees",
        "mode": "rag",
        "query": "application form fee and tuition fees per programme",
        "sort_order": 1,
    },
    {
        "key": "exam_schedule",
        "title": "Exam schedule",
        "description": "Exam timetable and dates",
        "intent": "exam_schedule",
        "mode": "rag",
        "query": "examination timetable and exam dates",
        "sort_order": 2,
    },
    {
        "key": "registration",
        "title": "Registration",
        "description": "Semester course registration",
        "intent": "registration",
        "mode": "rag",
        "query": "student portal registration and semester course registration steps",
        "sort_order": 3,
    },
    {
        "key": "faculty",
        "title": "Faculty",
        "description": "Departments, programmes and staff",
        "intent": "faculty",
        "mode": "faculty",
        "query": "departments, programmes offered, head of department and year leaders",
        "sort_order": 4,
    },
    {
        "key": "support",
        "title": "Support",
        "description": "Talk to a staff member",
        "intent": "help",
        "mode": "support",
        "query": "student support contact phone number, email and office location",
        "sort_order": 5,
    },
    {
        "key": "finance",
        "title": "Finance",
        "description": "Check your balance and payments",
        "intent": "finance",
        "mode": "finance",
        "query": "finance office fees payment methods and contact",
        "sort_order": 6,
    },
    {
        "key": "hackathon",
        "title": "Hackathon",
        "description": "Hackathon dates, venue and registration",
        "intent": "hackathon",
        "mode": "content",
        "query": "Limkokwing hackathon dates, venue, fees, registration and contacts",
        "sort_order": 7,
        "fallback": (
            "The Hackathon details have not been announced yet. I'll share them "
            "here as soon as they are confirmed.\n\nIf you have a question in "
            "the meantime, reply SUPPORT and a staff member will help."
        ),
    },
    {
        "key": "field_trip",
        "title": "Field Trip",
        "description": "Field trip dates, venue and registration",
        "intent": "field_trip",
        "mode": "content",
        "query": "Limkokwing field trip dates, venue, fees, registration and contacts",
        "sort_order": 8,
        "fallback": (
            "The Field Trip details have not been announced yet. I'll share them "
            "here as soon as they are confirmed.\n\nIf you have a question in "
            "the meantime, reply SUPPORT and a staff member will help."
        ),
    },
    {
        "key": "limnight",
        "title": "Limnight",
        "description": "Limnight event details",
        "intent": "limnight",
        "mode": "content",
        "query": "Limnight event dates, venue, fees, registration and contacts",
        "sort_order": 9,
        "fallback": (
            "The Limnight details have not been announced yet. I'll share them "
            "here as soon as they are confirmed.\n\nIf you have a question in "
            "the meantime, reply SUPPORT and a staff member will help."
        ),
    },
)
_BY_KEY = {item["key"]: item for item in DEFAULT_ITEMS}

CACHE_TTL_SECONDS = 60.0
_cache: dict = {"items": None, "expires_at": 0.0}
_lock = threading.Lock()


def _default_item(base: dict) -> dict:
    return {k: v for k, v in base.items() if k != "sort_order"} | {
        "content": "",
        "enabled": True,
        "sort_order": base["sort_order"],
    }


def default_items() -> list[dict]:
    """Built-in menu definition (no database required)."""
    return [_default_item(item) for item in DEFAULT_ITEMS]


def _rows_from_session(db) -> dict[str, dict] | None:
    from app.models.menu_item import MenuItem

    try:
        rows = db.query(MenuItem).order_by(MenuItem.sort_order, MenuItem.key).all()
    except Exception:  # noqa: BLE001 - table may not exist yet
        return None
    if not rows:
        return None
    loaded: dict[str, dict] = {}
    for row in rows:
        loaded[row.key] = {
            "title": row.title,
            "description": row.description or "",
            "content": row.content or "",
            "sort_order": int(row.sort_order or 0),
            "enabled": bool(row.enabled),
        }
    return loaded


def _load_db_rows() -> dict[str, dict] | None:
    try:
        from app.database import SessionLocal
    except Exception:  # noqa: BLE001 - optional feature
        return None
    if SessionLocal is None:
        return None
    try:
        with SessionLocal() as db:
            return _rows_from_session(db)
    except Exception:  # noqa: BLE001 - optional feature
        return None


def _merge(rows: dict[str, dict] | None, *, enabled_only: bool = True) -> list[dict]:
    items: list[dict] = []
    for base in DEFAULT_ITEMS:
        item = _default_item(base)
        row = (rows or {}).get(base["key"])
        if row:
            item["title"] = row.get("title") or item["title"]
            item["description"] = row.get("description") or ""
            item["content"] = row.get("content") or ""
            item["sort_order"] = row.get("sort_order", item["sort_order"])
            item["enabled"] = bool(row.get("enabled", True))
        items.append(item)
    items.sort(key=lambda entry: entry["sort_order"])
    if enabled_only:
        return [item for item in items if item["enabled"]]
    return items


def admin_items(db) -> list[dict]:
    """Every menu entry including disabled ones, for the staff editor."""
    rows = _rows_from_session(db) if db is not None else None
    return _merge(rows, enabled_only=False)


def invalidate_cache() -> None:
    with _lock:
        _cache["items"] = None
        _cache["expires_at"] = 0.0


def menu_items(*, use_cache: bool = True) -> list[dict]:
    """Enabled, ordered menu entries (DB overrides merged over defaults)."""
    now = time.monotonic()
    if use_cache:
        with _lock:
            cached = _cache["items"]
            if cached is not None and _cache["expires_at"] > now:
                return [dict(item) for item in cached]
    items = _merge(_load_db_rows())
    with _lock:
        _cache["items"] = [dict(item) for item in items]
        _cache["expires_at"] = now + CACHE_TTL_SECONDS
    return items


def item_for_key(key: str | None, items: list[dict] | None = None) -> dict | None:
    target = (key or "").strip().lower()
    if not target:
        return None
    for item in items if items is not None else menu_items():
        if item["key"] == target:
            return item
    return None


def menu_text(items: list[dict] | None = None) -> str:
    entries = items if items is not None else menu_items()
    lines = [f"{index}. {item['title']}" for index, item in enumerate(entries, start=1)]
    return "Reply a number:\n" + "\n".join(lines)


def menu_options(items: list[dict] | None = None) -> tuple[str, ...]:
    entries = items if items is not None else menu_items()
    return tuple(
        f"{index}. {item['title']}" for index, item in enumerate(entries, start=1)
    )


def option_count(items: list[dict] | None = None) -> int:
    entries = items if items is not None else menu_items()
    return len(entries)


def list_rows(items: list[dict] | None = None) -> list[dict]:
    """WhatsApp interactive-list rows (title <= 24, description <= 72 chars)."""
    entries = items if items is not None else menu_items()
    rows: list[dict] = []
    for item in entries[:MAX_ROWS]:
        title = " ".join(str(item["title"]).split())[:MAX_ROW_TITLE]
        description = " ".join(str(item.get("description") or "").split())[
            :MAX_ROW_DESCRIPTION
        ]
        row = {"id": f"{ROW_ID_PREFIX}{item['key']}", "title": title}
        if description:
            row["description"] = description
        rows.append(row)
    return rows


def digit_for_id(choice_id: str | None) -> str | None:
    """Map an interactive-list row id (``menu_fees``) to its current number."""
    raw = (choice_id or "").strip()
    if not raw.startswith(ROW_ID_PREFIX):
        return None
    key = raw[len(ROW_ID_PREFIX):].lower()
    for index, item in enumerate(menu_items(), start=1):
        if item["key"] == key:
            return str(index)
    return None


def query_for_intent(intent: str | None) -> str | None:
    for item in menu_items():
        if item["intent"] == intent:
            return item.get("query")
    return None


def update_items(updates: list[dict], db=None) -> list[dict]:
    """Update title/description/content/order/enabled for known menu keys."""
    from app.models.menu_item import MenuItem
    from app.services.reply_format import format_reply

    if db is None:
        return menu_items(use_cache=False)
    for update in updates or ():
        key = str(update.get("key") or "").strip().lower()
        base = _BY_KEY.get(key)
        if base is None:
            raise ValueError(f"unknown menu key: {key}")
        row = db.get(MenuItem, key)
        if row is None:
            row = MenuItem(key=key, title=base["title"], sort_order=base["sort_order"])
            db.add(row)
        if "title" in update:
            title = " ".join(str(update.get("title") or "").split())
            if not title:
                raise ValueError("menu title cannot be empty")
            row.title = title[:MAX_TITLE]
        if "description" in update:
            row.description = " ".join(str(update.get("description") or "").split())[
                :MAX_DESCRIPTION
            ]
        if "content" in update:
            row.content = format_reply(str(update.get("content") or "")) or ""
        if "sort_order" in update:
            try:
                row.sort_order = int(update.get("sort_order"))
            except (TypeError, ValueError) as exc:
                raise ValueError("sort_order must be an integer") from exc
        if "enabled" in update:
            row.enabled = bool(update.get("enabled"))
    db.commit()
    invalidate_cache()
    return menu_items(use_cache=False)
