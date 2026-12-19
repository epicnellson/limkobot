from decimal import Decimal

import pytest

from app.models import Department, DepartmentProgramme, FinanceRecord
from app.services import faculty_import, finance_import


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, expression):
        rows = list(self.rows)
        left = getattr(expression.left, "name", None)
        right = expression.right.value
        if left:
            rows = [row for row in rows if getattr(row, left) == right]
        return _Query(rows)

    def all(self):
        return list(self.rows)

    def first(self):
        return self.rows[0] if self.rows else None


class _DB:
    def __init__(self):
        self.departments = {}
        self.programmes = []
        self.finance = []
        self.commits = 0

    def get(self, model, key):
        if model is Department:
            return self.departments.get(key)
        return None

    def add(self, obj):
        if isinstance(obj, Department):
            self.departments[obj.code] = obj
        elif isinstance(obj, DepartmentProgramme):
            self.programmes.append(obj)
        elif isinstance(obj, FinanceRecord):
            self.finance.append(obj)

    def query(self, model):
        if model is DepartmentProgramme:
            return _Query(self.programmes)
        if model is FinanceRecord:
            return _Query(self.finance)
        return _Query([])

    def commit(self):
        self.commits += 1


def test_faculty_parse_reads_columns_and_programmes():
    content = (
        "Code,Name,HOD,HOD Contact,Year Leaders,Contact,Programmes,Sort Order\n"
        "dict,ICT Department,Jane Kamara,jane@x.sl,Year 1: Sia,076111111,"
        "BSc IT;BSc CS,2\n"
    ).encode("utf-8")

    rows = faculty_import.parse_file(content)

    assert rows[0]["code"] == "DICT"
    assert rows[0]["name"] == "ICT Department"
    assert rows[0]["hod_name"] == "Jane Kamara"
    assert rows[0]["programmes"] == ["BSc IT", "BSc CS"]
    assert rows[0]["programmes_present"] is True
    assert rows[0]["sort_order"] == 2


def test_faculty_parse_rejects_bad_codes_and_duplicates():
    with pytest.raises(faculty_import.ImportFormatError, match="code"):
        faculty_import.parse_file(b"Code,Name\n!,Bad\n")
    with pytest.raises(faculty_import.ImportFormatError, match="duplicate"):
        faculty_import.parse_file(b"Code,Name\nDICT,One\nDICT,Two\n")


def test_faculty_import_dry_run_then_apply_syncs_programmes():
    db = _DB()
    existing = Department(code="DICT", name="Old", sort_order=2)
    db.departments["DICT"] = existing
    old_programme = DepartmentProgramme(
        department_code="DICT", name="Old Programme", sort_order=1, enabled=True
    )
    db.programmes.append(old_programme)
    content = (
        "Code,Name,Programmes\n"
        "DICT,ICT Department,BSc IT\n"
        "BMG,Business,BA Business\n"
    ).encode("utf-8")

    preview = faculty_import.run_import(db, content, dry_run=True)
    assert preview["created"] == 1
    assert preview["updated"] == 1
    assert db.commits == 0
    assert existing.name == "Old"

    applied = faculty_import.run_import(db, content, dry_run=False)
    assert applied["created"] == 1
    assert db.commits == 1
    assert existing.name == "ICT Department"
    assert "BMG" in db.departments
    assert old_programme.enabled is False
    names = {row.name: row for row in db.programmes}
    assert names["BSc IT"].enabled is True
    assert names["BA Business"].department_code == "BMG"


def test_finance_parse_normalises_rows_and_reports_errors():
    content = (
        "Student ID,Phone Number,Full Name,Amount Due,Amount Paid,"
        "Last Payment Date\n"
        "905004466,076123456,Aminata Kamara,\"12,000.00\",4500,15/01/2026\n"
        ",076000000,Missing ID,100,0,15/01/2026\n"
        "905004467,not-a-phone,Bad Phone,100,0,15/01/2026\n"
        "905004468,076000001,Bad Amount,abc,0,15/01/2026\n"
    ).encode("utf-8")

    rows, errors = finance_import.parse_file(content)

    assert len(rows) == 1
    assert rows[0]["student_id_number"] == "905004466"
    assert rows[0]["registered_phone"] == "23276123456"
    assert rows[0]["amount_due"] == Decimal("12000.00")
    assert rows[0]["amount_paid"] == Decimal("4500.00")
    assert rows[0]["last_payment_date"].isoformat() == "2026-01-15"
    assert len(errors) == 3


def test_finance_import_creates_and_updates_without_overwriting_blanks():
    db = _DB()
    content = (
        "Student ID,Full Name,Amount Due,Amount Paid,Currency\n"
        "905004466,Aminata Kamara,12000,4500,NLE\n"
    ).encode("utf-8")

    preview = finance_import.run_import(db, content, dry_run=True)
    assert preview["created"] == 1
    assert preview["rows"] == 1
    assert db.finance == []
    assert db.commits == 0

    finance_import.run_import(db, content, dry_run=False)
    assert db.commits == 1
    assert len(db.finance) == 1
    record = db.finance[0]
    assert record.student_id_number == "905004466"
    assert record.amount_due == Decimal("12000.00")

    update = (
        "Student ID,Full Name,Amount Paid\n"
        "905004466,,5000\n"
    ).encode("utf-8")
    result = finance_import.run_import(db, update, dry_run=False)
    assert result["updated"] == 1
    assert record.full_name == "Aminata Kamara"
    assert record.amount_paid == Decimal("5000.00")
    assert record.amount_due == Decimal("12000.00")
