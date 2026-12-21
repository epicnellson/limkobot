"""Migration 020 keeps menu and department text columns safe to read."""

from app import bootstrap

MIGRATION_NAME = "020_menu_department_text_defaults.sql"
DEPARTMENT_COLUMNS = (
    "description",
    "hod_name",
    "hod_contact",
    "year_leaders",
    "contact",
)


def _migration_path():
    return bootstrap.MIGRATIONS_DIR / MIGRATION_NAME


def _sql():
    return _migration_path().read_text(encoding="utf-8")


def test_migration_020_is_the_next_migration_after_019():
    names = sorted(path.name for path in bootstrap.MIGRATIONS_DIR.glob("*.sql"))
    assert MIGRATION_NAME in names
    assert names.index(MIGRATION_NAME) == names.index("019_conversation_state_version.sql") + 1


def test_migration_020_backfills_and_guards_menu_content():
    sql = _sql()

    assert "UPDATE menu_items SET content = '' WHERE content IS NULL;" in sql
    assert "ALTER TABLE menu_items ALTER COLUMN content SET DEFAULT '';" in sql
    assert "ALTER TABLE menu_items ALTER COLUMN content SET NOT NULL;" in sql


def test_migration_020_backfills_and_guards_department_text_columns():
    sql = _sql()

    for column in DEPARTMENT_COLUMNS:
        assert f"UPDATE departments SET {column} = '' WHERE {column} IS NULL;" in sql
        assert f"ALTER TABLE departments ALTER COLUMN {column} SET DEFAULT '';" in sql
        assert f"ALTER TABLE departments ALTER COLUMN {column} SET NOT NULL;" in sql
