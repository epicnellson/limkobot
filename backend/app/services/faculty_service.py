"""Faculty directory replies (Part B2).

Departments live in the ``departments`` / ``department_programmes`` tables and
are managed by staff (dashboard/import). Missing staff details are reported as
not available instead of being guessed.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

NO_DATA_TEXT = (
    "The faculty directory is not available yet. Reply SUPPORT and a staff "
    "member will help you find the right department."
)
SUPPORT_HINT = "Reply SUPPORT and a staff member will help."
NOT_AVAILABLE = f"Not available yet — {SUPPORT_HINT.lower()}"

_HOD_CUES = ("hod", "head of department", "head of the department", "department head")
_YEAR_CUES = ("year leader", "year leaders", "year coordinator", "year rep")
_CONTACT_CUES = ("contact", "phone", "email", "call", "reach")
_PROGRAMME_CUES = ("programme", "programmes", "program", "programs", "course", "courses")
_GENERIC_CUES = (
    "department",
    "departments",
    "faculty",
    "faculties",
    "hod",
    "head of department",
    "year leader",
)


def _session():
    try:
        from app.database import SessionLocal
    except Exception:  # noqa: BLE001 - optional feature
        return None
    return SessionLocal() if SessionLocal is not None else None


def _load(db) -> list[dict]:
    from app.models.department import Department, DepartmentProgramme

    departments = (
        db.query(Department)
        .filter(Department.enabled.is_(True))
        .order_by(Department.sort_order, Department.code)
        .all()
    )
    programmes = (
        db.query(DepartmentProgramme)
        .filter(DepartmentProgramme.enabled.is_(True))
        .order_by(DepartmentProgramme.sort_order, DepartmentProgramme.name)
        .all()
    )
    by_code: dict[str, list[str]] = {}
    for row in programmes:
        by_code.setdefault(row.department_code, []).append(row.name)
    return [
        {
            "code": row.code,
            "name": row.name,
            "description": (row.description or "").strip(),
            "hod_name": (row.hod_name or "").strip(),
            "hod_contact": (row.hod_contact or "").strip(),
            "year_leaders": (row.year_leaders or "").strip(),
            "contact": (row.contact or "").strip(),
            "programmes": by_code.get(row.code, []),
        }
        for row in departments
    ]


def load_departments(db=None) -> list[dict]:
    """Enabled departments with their programmes (empty when unavailable)."""
    own = db is None
    if own:
        db = _session()
        if db is None:
            return []
    try:
        return _load(db)
    except Exception:  # noqa: BLE001 - table may not exist yet
        return []
    finally:
        if own and db is not None:
            db.close()


def directory_text(departments: list[dict]) -> str:
    lines = ["Faculties and departments:"]
    for item in departments:
        lines.append(f"• *{item['code']}* — {item['name']}")
    lines.append("")
    lines.append(
        "Reply with a department code (for example DICT) to see its programmes "
        "and contacts."
    )
    return "\n".join(lines)


def _staff_line(label: str, value: str) -> str:
    return f"{label}: {value}" if value else f"{label}: {NOT_AVAILABLE}"


def department_text(department: dict) -> str:
    lines = [f"*{department['code']} — {department['name']}*"]
    if department.get("description"):
        lines.append(department["description"])
    lines.append("")
    programmes = department.get("programmes") or []
    if programmes:
        lines.append("Programmes:")
        lines.extend(f"• {name}" for name in programmes)
    else:
        lines.append(f"Programmes: {NOT_AVAILABLE}")
    lines.append("")
    if department.get("hod_name"):
        hod = department["hod_name"]
        if department.get("hod_contact"):
            hod += f" ({department['hod_contact']})"
        lines.append(f"Head of Department: {hod}")
    elif department.get("hod_contact"):
        lines.append(f"Head of Department: {NOT_AVAILABLE} ({department['hod_contact']})")
    else:
        lines.append(_staff_line("Head of Department", ""))
    lines.append(_staff_line("Year Leader(s)", department.get("year_leaders") or ""))
    lines.append(_staff_line("Contact", department.get("contact") or ""))
    lines.append("")
    lines.append("Type *menu* for the main menu.")
    return "\n".join(lines)


def _find_department(text: str, departments: list[dict]) -> dict | None:
    low = (text or "").lower()
    matches: list[dict] = []
    for item in departments:
        code = item["code"].lower()
        name = (item["name"] or "").lower().strip()
        code_hit = bool(re.search(rf"(?<![a-z0-9]){re.escape(code)}(?![a-z0-9])", low))
        name_hit = bool(name) and name in low
        if code_hit or name_hit:
            matches.append(item)
    if len(matches) == 1:
        return matches[0]
    return None


def _department_programme_text(department: dict) -> str:
    programmes = department.get("programmes") or []
    if not programmes:
        return f"Programmes in {department['code']}: {NOT_AVAILABLE}"
    lines = [f"Programmes in *{department['code']}*:"]
    lines.extend(f"• {name}" for name in programmes)
    lines.append("")
    lines.append("Type *menu* for the main menu.")
    return "\n".join(lines)


def _hod_text(department: dict) -> str:
    if department.get("hod_name"):
        suffix = (
            f" ({department['hod_contact']})" if department.get("hod_contact") else ""
        )
        return (
            f"The Head of Department for *{department['code']}* is "
            f"{department['hod_name']}{suffix}."
        )
    return (
        f"The Head of Department for *{department['code']}* is not available "
        f"yet. {SUPPORT_HINT}"
    )


def _year_text(department: dict) -> str:
    if department.get("year_leaders"):
        return (
            f"Year Leader(s) for *{department['code']}*: "
            f"{department['year_leaders']}."
        )
    return (
        f"The year leader for *{department['code']}* is not available yet. "
        f"{SUPPORT_HINT}"
    )


def _contact_text(department: dict) -> str:
    lines = []
    if department.get("contact"):
        lines.append(f"*{department['code']}* contact: {department['contact']}")
    if department.get("hod_contact"):
        lines.append(f"HOD contact: {department['hod_contact']}")
    if not lines:
        return (
            f"Contact details for *{department['code']}* are not available yet. "
            f"{SUPPORT_HINT}"
        )
    return "\n".join(lines)


def question_reply(db, message_text: str, student=None):
    """Answer a free-text faculty question, or None to let normal routing run."""
    low = (message_text or "").lower()
    generic = any(cue in low for cue in (*_GENERIC_CUES, "faculty", "faculties"))
    programme_question = any(cue in low for cue in _PROGRAMME_CUES)
    if not generic and not programme_question:
        return None
    departments = load_departments(db)
    if not departments:
        if programme_question and not generic:
            return None
        return NO_DATA_TEXT, "faculty", "faculty"

    department = _find_department(message_text, departments)
    if department is None:
        if programme_question and not generic:
            return None
        # "who is the HOD of <name>" for an unknown department: list what exists.
        if "hod" in low or "head of department" in low or "year leader" in low:
            return (
                "I couldn't find that department. "
                + directory_text(departments),
                "faculty",
                "faculty",
            )
        return directory_text(departments), "faculty", "faculty"

    if any(cue in low for cue in _HOD_CUES):
        return _hod_text(department), "faculty", "faculty"
    if any(cue in low for cue in _YEAR_CUES):
        return _year_text(department), "faculty", "faculty"
    if any(cue in low for cue in _CONTACT_CUES):
        return _contact_text(department), "faculty", "faculty"
    if any(cue in low for cue in _PROGRAMME_CUES):
        return _department_programme_text(department), "faculty", "faculty"
    return department_text(department), "faculty", "faculty"


def menu_reply(student=None) -> str:
    """Reply for the Faculty menu entry."""
    departments = load_departments()
    if not departments:
        return NO_DATA_TEXT
    return directory_text(departments)


def resume_reply(db, student=None):
    """After student verification, show the directory."""
    departments = load_departments(db)
    if not departments:
        return NO_DATA_TEXT, "faculty", "menu"
    return directory_text(departments), "faculty", "menu"
