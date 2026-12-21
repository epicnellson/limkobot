from __future__ import annotations

import re

from fpdf import FPDF
from fpdf.enums import XPos, YPos

_WEEKDAY_ORDER = {"Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3,
                  "Friday": 4, "Saturday": 5, "Sunday": 6}


def _text(value) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _safe_part(value) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", _text(value)).strip("_")


def _time_key(value) -> tuple[int, int]:
    match = re.match(r"(\d{1,2}):(\d{2})", _text(value))
    if not match:
        return (99, 99)
    return (int(match.group(1)), int(match.group(2)))


def _lat1(value: str) -> str:
    return value.encode("latin-1", "replace").decode("latin-1")


def _grouped(slots) -> dict[tuple[str, str], list[dict]]:
    groups: dict[tuple[str, str], list[dict]] = {}
    for slot in slots or ():
        key = (_text(slot.get("programme")), _text(slot.get("semester")))
        groups.setdefault(key, []).append(slot)
    return groups


def filename(slots) -> str:
    """Return a safe filename that identifies the timetable when unambiguous."""
    groups = _grouped(slots)
    if len(groups) == 1:
        (programme, semester), = groups.keys()
        parts = ["timetable"]
        safe_programme = _safe_part(programme)
        if safe_programme:
            parts.append(safe_programme)
        if semester:
            safe_semester = _safe_part(semester)
            if safe_semester:
                parts.append(f"semester_{safe_semester}")
        return "_".join(parts) + ".pdf"
    programmes = {programme for programme, _ in groups if programme}
    if len(programmes) == 1:
        return f"timetable_{_safe_part(next(iter(programmes)))}.pdf"
    return "timetable.pdf"


def build(slots) -> bytes:
    """Render the same timetable slots the text reply uses as a PDF document."""
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "LimkoBot Timetable", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    groups = _grouped(slots)
    if not groups:
        pdf.set_font("Helvetica", "", 11)
        pdf.multi_cell(0, 6, "No classes listed for this programme yet.",
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return bytes(pdf.output())

    for (programme, semester), group in groups.items():
        heading = programme or "Timetable"
        if semester:
            heading += f" (Semester {semester})"
        pdf.set_font("Helvetica", "B", 14)
        pdf.multi_cell(0, 8, _lat1(heading), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(1)

        by_day: dict[str, list[dict]] = {}
        for slot in group:
            by_day.setdefault(_text(slot.get("day")) or "Unscheduled", []).append(slot)
        ordered_days = sorted(
            by_day, key=lambda day: (_WEEKDAY_ORDER.get(day, 50), day)
        )
        for day in ordered_days:
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 7, _lat1(day), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font("Helvetica", "", 11)
            for slot in sorted(by_day[day], key=lambda s: _time_key(s.get("time"))):
                time = _text(slot.get("time"))
                course = _text(slot.get("course")) or "Class"
                details = [
                    part
                    for part in (_text(slot.get("room")), _text(slot.get("lecturer")))
                    if part
                ]
                line = f"{time}  {course}" if time else course
                if details:
                    line += f" ({', '.join(details)})"
                pdf.multi_cell(0, 6, _lat1(line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(2)

    return bytes(pdf.output())
