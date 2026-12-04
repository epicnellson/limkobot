from types import SimpleNamespace

from app.services import programme_aliases

SAMPLE = """[Auto-detected metadata]
Semester(s): 1
Programme(s): Bachelor of Science (Hons) in Information & Communication Technology
[/Auto-detected metadata]

CLASS:  BICT 1101F/ Semester 1 NO. OF CANDIDATES PRESENT:
Bachelor of Science (Hons) in Information & Communication Technology
ATTENDANCE LIST
NO. ID NUMBER FULL NAME GENDER CODE DATE SIGNATURE
1 905004466 Mary Rashidatu Maiteh Mahoi Female REG-912516
"""


class _DocsQuery:
    def __init__(self, items):
        self._items = items

    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return self._items


class _AliasQuery:
    def __init__(self, store):
        self._store = store

    def filter(self, *args, **kwargs):
        return self

    def filter_by(self, **kwargs):
        self._kwargs = kwargs
        return self

    def first(self):
        for row in self._store:
            if all(
                getattr(row, key) == value for key, value in self._kwargs.items()
            ):
                return row
        return None

    def all(self):
        return self._store


class _Db:
    def __init__(self, docs=None, aliases=None):
        self.docs = docs or []
        self.aliases = aliases if aliases is not None else []

    def query(self, model):
        if getattr(model, "__name__", "") == "Document":
            return _DocsQuery(self.docs)
        return _AliasQuery(self.aliases)

    def add(self, obj):
        self.aliases.append(obj)


def test_normalize_and_class_code():
    assert programme_aliases.normalize("BICT 1101F") == "BICT1101F"
    assert programme_aliases.class_code("BICT 1101F/ Semester 1") == "BICT1101F"
    assert programme_aliases.class_code("no code here") == ""


def test_pairs_from_document_bridges_name_and_code():
    pairs = programme_aliases.pairs_from_document(SAMPLE)

    assert pairs
    name, code = pairs[0]
    assert code == "BICT1101F"
    assert name.startswith("Bachelor of Science")


def test_ensure_aliases_is_idempotent_and_codes_for_resolves():
    docs = [SimpleNamespace(content=SAMPLE, title="BICT-SEM-1")]
    db = _Db(docs=docs)

    assert programme_aliases.ensure_aliases(db) == 1
    assert programme_aliases.ensure_aliases(db) == 0
    assert len(db.aliases) == 1

    codes = programme_aliases.codes_for(
        db, ["Bachelor of Science (Hons) in Information & Communication Technology"]
    )
    assert codes == ["BICT1101F"]
