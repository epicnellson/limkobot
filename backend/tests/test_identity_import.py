"""Registrar roster import for students.registered_phone (no database)."""

from types import SimpleNamespace

import pytest

from app.models import RegisteredPhoneImport, Student
from app.services import identity_import


def _matches(row, criterion):
    left = getattr(criterion, "left", None)
    right = getattr(criterion, "right", None)
    key = getattr(left, "key", None)
    value = getattr(right, "value", None)
    return getattr(row, key, None) == value


class _FakeQuery:
    def __init__(self, session, model):
        self._session = session
        self._model = model
        self._filters = []

    def filter(self, *criteria):
        self._filters.extend(criteria)
        return self

    def order_by(self, *args):
        return self

    def limit(self, count):
        return self

    def all(self):
        if self._model is Student:
            rows = list(self._session.students)
        else:
            rows = [
                row for row in self._session.added if isinstance(row, self._model)
            ]
        return [
            row
            for row in rows
            if all(_matches(row, criterion) for criterion in self._filters)
        ]

    def one_or_none(self):
        rows = self.all()
        return rows[0] if rows else None


class _FakeSession:
    def __init__(self, students=None):
        self.students = list(students or [])
        self.added = []
        self.commits = 0
        self.rollbacks = 0

    def query(self, model):
        return _FakeQuery(self, model)

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, Student):
            self.students.append(obj)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _student(**values):
    defaults = {
        "full_name": "WhatsApp 23276000001",
        "phone_number": "23276000001",
        "id_number": None,
        "registered_phone": None,
        "programme": None,
        "semester": None,
        "wa_id": None,
        "otp_verified": False,
    }
    defaults.update(values)
    return Student(**defaults)


def _csv(*rows):
    return ("Student ID,Phone Number,Full Name\n" + "\n".join(rows) + "\n").encode()


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("+232 76 123456", "23276123456"),
        ("23276123456", "23276123456"),
        ("0023276123456", "23276123456"),
        ("076123456", "23276123456"),
        ("76123456", "23276123456"),
        ("tel:+232-76-123456", "23276123456"),
        ("+447911123456", "447911123456"),
        ("", None),
        ("12345", None),
        ("abc", None),
        ("0761234567", None),
    ],
)
def test_normalize_phone(raw, expected):
    assert identity_import.normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("'905004466", "905004466"),
        (" 905 004-466 ", "905004466"),
        ("BSC/23/01", "BSC/23/01"),
        ("", None),
        ("905004466<script>", None),
    ],
)
def test_normalize_student_id(raw, expected):
    assert identity_import.normalize_student_id(raw) == expected


def test_parse_file_detects_columns_bom_and_delimiters():
    parsed = identity_import.parse_file(
        b"\xef\xbb\xbfStudent ID,Phone Number,Full Name\n"
        b"'905004466',+232 76 123456,Aminata Kamara\n"
    )
    assert parsed.mapping["id"] == "Student ID"
    assert parsed.mapping["phone"] == "Phone Number"
    assert parsed.rows[0].line == 2
    assert parsed.rows[0].student_id == "905004466"
    assert parsed.rows[0].phone == "23276123456"
    assert parsed.rows[0].full_name == "Aminata Kamara"

    tsv = identity_import.parse_file("ID Number\tPhone\n905004466\t076123456\n".encode())
    assert tsv.rows[0].phone == "23276123456"


def test_parse_file_accepts_explicit_column_overrides():
    content = b"Candidate Ref,Contact\n905004466,076123456\n"
    parsed = identity_import.parse_file(
        content, mapping={"id": "Candidate Ref", "phone": "Contact"}
    )
    assert parsed.rows[0].student_id == "905004466"
    assert parsed.rows[0].phone == "23276123456"


def test_parse_file_rejects_unusable_files():
    with pytest.raises(identity_import.ImportFormatError):
        identity_import.parse_file(b"")
    with pytest.raises(identity_import.ImportFormatError):
        identity_import.parse_file(b"Name,Notes\nAminata,hello\n")
    with pytest.raises(identity_import.ImportFormatError):
        identity_import.parse_file(b"Student ID,Phone Number\n")


def test_dry_run_reports_without_mutating_or_auditing():
    existing = _student(phone_number="23276123456")
    db = _FakeSession([existing])
    content = _csv("905004466,076123456,Aminata Kamara")

    report = identity_import.run_import(db, content, dry_run=True, filename="r.csv")

    assert report["dry_run"] is True
    assert report["total_rows"] == 1
    assert report["updated"] == 1
    assert report["rows"][0]["action"] == "update"
    assert report["rows"][0]["fields"] == [
        "id_number",
        "registered_phone",
        "full_name",
    ]
    assert report["rows"][0]["phone"] != "23276123456"
    assert existing.id_number is None
    assert existing.registered_phone is None
    assert existing.full_name.startswith("WhatsApp ")
    assert db.added == []
    assert db.commits == 0


def test_apply_updates_matches_creates_and_writes_audit():
    by_phone = _student(phone_number="23276123456")
    by_id = _student(
        phone_number="23276000002",
        id_number="905004467",
        registered_phone=None,
        full_name="Already Named",
    )
    already = _student(
        phone_number="23276000003",
        id_number="905004468",
        registered_phone="23276000003",
    )
    db = _FakeSession([by_phone, by_id, already])
    content = _csv(
        "905004466,076123456",  # matches by phone_number
        "905004467,23276000004",  # matches by id_number
        "905004468,23276000003",  # unchanged
        "905004469,076123457,New Student",  # created
    )

    report = identity_import.run_import(
        db, content, dry_run=False, filename="roster.csv", imported_by=None
    )

    assert report["dry_run"] is False
    assert report["updated"] == 2
    assert report["unchanged"] == 1
    assert report["created"] == 1
    assert report["import_id"]

    assert by_phone.id_number == "905004466"
    assert by_phone.registered_phone == "23276123456"
    assert by_phone.full_name == "WhatsApp 23276000001"

    assert by_id.id_number == "905004467"
    assert by_id.registered_phone == "23276000004"
    assert by_id.full_name == "Already Named"

    created = [row for row in db.students if row.id_number == "905004469"]
    assert len(created) == 1
    assert created[0].phone_number == "23276123457"
    assert created[0].registered_phone == "23276123457"
    assert created[0].full_name == "New Student"

    audits = [row for row in db.added if isinstance(row, RegisteredPhoneImport)]
    assert len(audits) == 1
    assert audits[0].filename == "roster.csv"
    assert audits[0].updated == 2
    assert audits[0].created == 1
    assert db.commits == 1

    history = identity_import.recent_imports(db)
    assert len(history) == 1
    assert history[0]["filename"] == "roster.csv"
    assert history[0]["created"] == 1


def test_apply_does_update_existing_placeholder_name_from_roster():
    by_phone = _student(phone_number="23276123456")
    db = _FakeSession([by_phone])
    content = _csv("905004466,076123456,Aminata Kamara")

    identity_import.run_import(db, content, dry_run=False, filename="r.csv")

    assert by_phone.full_name == "Aminata Kamara"


def test_file_and_existing_conflicts_are_reported_not_applied():
    other_phone = _student(
        phone_number="23276000009",
        id_number="905004466",
        registered_phone="23276000009",
    )
    shared = _student(
        phone_number="23276000020",
        id_number="905004470",
        registered_phone=None,
    )
    db = _FakeSession([other_phone, shared])
    content = _csv(
        "905004466,076123456",  # registered_phone_conflict
        "905004470,23276000021",  # matches shared by id_number
        "905004499,23276000020",  # matches shared by phone_number -> matched twice
        "905004471,076123458",
        "905004471,076123458",  # duplicate_row skipped
        "905004472,076123458",  # duplicate_phone_in_file
        "905004473,12345",  # missing_or_invalid_phone skipped
        ",076123459",  # missing student ID skipped
        "905004475,23276000011",
        "905004475,23276000012",  # duplicate_student_id_in_file
    )

    report = identity_import.run_import(db, content, dry_run=True)

    reasons = {row["reason"] for row in report["rows"] if row.get("reason")}
    assert "registered_phone_conflict" in reasons
    assert "student_matched_by_multiple_rows" in reasons
    assert "missing_or_invalid_phone" in reasons
    assert "missing_or_invalid_student_id" in reasons
    assert "duplicate_row" in reasons
    assert "duplicate_student_id_in_file" in reasons
    assert "duplicate_phone_in_file" in reasons
    conflicts = [row for row in report["rows"] if row["action"] == "conflict"]
    assert len(conflicts) == 4
    assert other_phone.registered_phone == "23276000009"
    assert shared.registered_phone is None
    assert shared.id_number == "905004470"


def test_student_id_mismatch_and_multiple_students_match():
    mismatched = _student(
        phone_number="23276000021",
        id_number="999999999",
        registered_phone=None,
    )
    other = _student(
        phone_number="23276000022",
        id_number="888888888",
        registered_phone=None,
    )
    db = _FakeSession([mismatched, other])
    content = _csv(
        "905004476,23276000021",  # matches mismatched by phone -> id mismatch
        "905004477,23276000022",  # matches other? id differs -> mismatch too; use separate students
    )

    report = identity_import.run_import(db, content, dry_run=True)

    for row in report["rows"]:
        assert row["action"] == "conflict"
        assert row["reason"] == "student_id_mismatch"
    assert mismatched.id_number == "999999999"

    first = _student(
        phone_number="23276000023",
        id_number="905004478",
        registered_phone=None,
    )
    second = _student(
        phone_number="23276000024",
        id_number="905004479",
        registered_phone=None,
    )
    db2 = _FakeSession([first, second])
    content2 = _csv("905004478,23276000024")  # id -> first, phone -> second
    report2 = identity_import.run_import(db2, content2, dry_run=True)
    assert report2["rows"][0]["reason"] == "multiple_students_match"


def test_audit_uuid_is_accepted_and_stored():
    db = _FakeSession([])
    admin = SimpleNamespace(id="8d3a1c64-0f4e-4e5f-9a4d-1a2b3c4d5e6f")
    report = identity_import.run_import(
        db, _csv("905004480,076123460,Test User"), dry_run=False, imported_by=admin.id
    )
    audit = [row for row in db.added if isinstance(row, RegisteredPhoneImport)][0]
    assert str(audit.imported_by) == admin.id
    assert report["created"] == 1
