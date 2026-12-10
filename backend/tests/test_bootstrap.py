"""Bootstrap behaviour that does not need a live Postgres (migration ledger)."""

from app import bootstrap


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeDialect:
    def __init__(self, name="postgresql"):
        self.name = name


class _FakeConnection:
    def __init__(self, engine):
        self._engine = engine

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def exec_driver_sql(self, sql, params=None):
        text = sql.strip()
        upper = text.upper()
        if text in self._engine.fail_statements:
            raise RuntimeError("boom")
        if upper.startswith("CREATE TABLE IF NOT EXISTS SCHEMA_MIGRATIONS"):
            return _FakeResult([])
        if upper.startswith("SELECT NAME FROM SCHEMA_MIGRATIONS"):
            return _FakeResult([(name,) for name in sorted(self._engine.applied)])
        if upper.startswith("INSERT INTO SCHEMA_MIGRATIONS"):
            self._engine.applied.add(params[0])
            return _FakeResult([])
        self._engine.executed.append(text)
        return _FakeResult([])


class _FakeEngine:
    def __init__(self, dialect="postgresql"):
        self.dialect = _FakeDialect(dialect)
        self.applied = set()
        self.executed = []
        self.fail_statements = set()

    def begin(self):
        return _FakeConnection(self)


def test_ensure_schema_migrations_applies_once(monkeypatch, tmp_path):
    (tmp_path / "001_a.sql").write_text("CREATE TABLE a (id int);", encoding="utf-8")
    (tmp_path / "002_b.sql").write_text("CREATE TABLE b (id int);", encoding="utf-8")
    engine = _FakeEngine()
    monkeypatch.setattr(bootstrap, "engine", engine)
    monkeypatch.setattr(bootstrap, "MIGRATIONS_DIR", tmp_path)

    bootstrap.ensure_schema_migrations()

    assert len(engine.executed) == 2
    assert engine.applied == {"001_a.sql", "002_b.sql"}

    engine.executed.clear()
    bootstrap.ensure_schema_migrations()

    assert engine.executed == []
    assert engine.applied == {"001_a.sql", "002_b.sql"}


def test_failed_migration_is_not_recorded(monkeypatch, tmp_path):
    (tmp_path / "001_bad.sql").write_text("BAD SQL", encoding="utf-8")
    engine = _FakeEngine()
    engine.fail_statements.add("BAD SQL")
    monkeypatch.setattr(bootstrap, "engine", engine)
    monkeypatch.setattr(bootstrap, "MIGRATIONS_DIR", tmp_path)

    bootstrap.ensure_schema_migrations()

    assert engine.applied == set()
    assert engine.executed == []


def test_ensure_schema_migrations_skips_non_postgres(monkeypatch, tmp_path):
    (tmp_path / "001_a.sql").write_text("CREATE TABLE a (id int);", encoding="utf-8")
    engine = _FakeEngine(dialect="sqlite")
    monkeypatch.setattr(bootstrap, "engine", engine)
    monkeypatch.setattr(bootstrap, "MIGRATIONS_DIR", tmp_path)

    bootstrap.ensure_schema_migrations()

    assert engine.executed == []
    assert engine.applied == set()


def test_init_database_without_engine_is_a_noop(monkeypatch):
    monkeypatch.setattr(bootstrap, "engine", None)
    monkeypatch.setattr(bootstrap, "SessionLocal", None)

    bootstrap.init_database()
