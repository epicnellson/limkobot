from app.services import retrieval


def test_normalize_query_collapses_whitespace():
    assert retrieval.normalize_query("  exam   date  ") == "exam date"


def test_normalize_query_truncates_long_input():
    assert len(retrieval.normalize_query("a" * 500)) == retrieval.MAX_QUERY_CHARS


def test_expand_query_adds_synonyms():
    expanded = retrieval.expand_query("fees")

    assert "tuition" in expanded
    assert "cost" in expanded


def test_expand_query_keeps_unknown_terms():
    assert retrieval.expand_query("library") == "library"


def test_student_record_text_detects_roster_rows():
    roster = (
        "CLASS: BICT 1101F / Semester 1\n"
        "NO. ID NUMBER FULL NAME GENDER CODE DATE SIGNATURE\n"
        "1 905004466 John Doe M BICT1101F 12/05/2026\n"
        "2 905004477 Jane Roe F BICT1101F 12/05/2026\n"
    )

    assert retrieval.is_student_record_text(roster)


def test_student_record_text_detects_unnamed_id_list():
    content = (
        "Registration numbers for the cohort\n"
        "905004466\n"
        "905004477\n"
        "905004488\n"
    )

    assert retrieval.is_student_record_text(content)


def test_student_record_text_allows_ordinary_knowledge_chunk():
    chunk = (
        "Examination rules: bring your Student ID card and arrive 30 minutes "
        "before the paper begins. Fees for the semester are due in January."
    )

    assert not retrieval.is_student_record_text(chunk)


def test_student_record_text_allows_module_table():
    chunk = (
        "DAY ONE\nMonday\n18th January ,2027\n9:00 am -12:30 pm\n"
        "Housing and Design (BAHSD 324)\nBAIA 3101\n"
    )

    assert not retrieval.is_student_record_text(chunk)


def test_title_or_query_drops_stopwords_and_keeps_topic_tokens():
    expanded = retrieval.expand_query("Where is the campus located?")
    query = retrieval.title_or_query(expanded)
    assert "campus" in query.split(" | ")
    assert "located" in query.split(" | ")
    assert "where" not in query.split(" | ")
    assert "the" not in query.split(" | ")


def test_title_or_query_empty_for_stopwords_only():
    assert retrieval.title_or_query("the and for is to") == ""


def test_combine_score_is_bounded():
    assert retrieval.combine_score(10, 10) == 1.0
    assert retrieval.combine_score(0, 0) == 0.0
    assert retrieval.combine_score("bad", None) == 0.0


def test_category_boosts_prefers_fees_over_programmes():
    boosts = retrieval.category_boosts("school fee for diploma in information technology")

    assert boosts == {"Fees": retrieval._CATEGORY_BOOST}


def test_category_boosts_detects_programmes():
    assert retrieval.category_boosts("which diploma programmes do you offer") == {
        "Programmes": retrieval._CATEGORY_BOOST
    }


def test_category_boosts_detects_extracurricular_activities():
    assert retrieval.category_boosts("What sports clubs can I join?") == {
        "Extracurricular Activities": retrieval._CATEGORY_BOOST
    }


def test_category_boosts_empty_for_general_question():
    assert retrieval.category_boosts("what is the weather today") == {}


def test_search_without_database_returns_empty():
    retrieval.clear_cache()

    assert retrieval.search(None, "fees") == []


def test_search_blank_query_returns_empty():
    assert retrieval.search(None, "   ") == []


def _chunk(chunk_id, document_id, content, score=0.5, chunk_index=None):
    return retrieval.RetrievedChunk(
        chunk_id=chunk_id,
        document_id=document_id,
        title="Fee Schedule",
        category="Fees",
        content=content,
        score=score,
        chunk_index=chunk_index,
    )


def test_cap_per_document_keeps_best_two_chunks():
    chunks = [
        _chunk("a", "doc-1", "one", score=0.9),
        _chunk("b", "doc-1", "two", score=0.8),
        _chunk("c", "doc-1", "three", score=0.7),
        _chunk("d", "doc-2", "four", score=0.6),
    ]

    kept = retrieval._cap_per_document(chunks)

    assert [chunk.chunk_id for chunk in kept] == ["a", "b", "d"]


def test_merge_adjacent_rejoins_consecutive_chunks():
    later = _chunk("b", "doc-1", "USD 900 | Semester 2", chunk_index=4)
    first = _chunk("a", "doc-1", "Semester 1 |", chunk_index=3)
    other = _chunk("c", "doc-2", "Elsewhere", chunk_index=0)

    merged = retrieval._merge_adjacent([later, first, other])

    by_doc = {str(chunk.document_id): chunk for chunk in merged}
    assert len(merged) == 2
    text = by_doc["doc-1"].content
    assert text.index("Semester 1") < text.index("USD 900")
    assert by_doc["doc-1"].score == 0.5


def test_merge_adjacent_keeps_non_consecutive_chunks_apart():
    first = _chunk("a", "doc-1", "part one", chunk_index=1)
    third = _chunk("c", "doc-1", "part three", chunk_index=3)

    merged = retrieval._merge_adjacent([first, third])

    assert len(merged) == 2


def test_dedupe_chunks_drops_repeated_fee_text():
    original = _chunk("a", "doc-1", "Tuition is USD 1000 per semester.")
    duplicate = _chunk("b", "doc-2", "Tuition is USD 1000 per semester.")
    different = _chunk("c", "doc-3", "Registration opens on 1 September.")

    kept = retrieval._dedupe_chunks([original, duplicate, different])

    assert [chunk.chunk_id for chunk in kept] == ["a", "c"]


def test_exact_code_boost_rewards_matching_programme_code():
    match = _chunk("a", "doc-1", "BICT Year 1 tuition is USD 1200.")
    miss = _chunk("b", "doc-1", "Diploma in Business tuition is USD 900.")

    assert retrieval._exact_code_bonus("fees for BICT", match) > 0
    assert retrieval._exact_code_bonus("fees for BICT", miss) == 0
    assert retrieval._exact_code_bonus("fees for bict", match) == 0


class _FakeRows:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _FakeDialect:
    def __init__(self, name):
        self.name = name


class _FakeBind:
    def __init__(self, name):
        self.dialect = _FakeDialect(name)


class _FakeDb:
    def __init__(self, dialect_name="postgresql", rows=None):
        self._bind = _FakeBind(dialect_name)
        self._rows = rows or []
        self.sql = ""
        self.params = {}

    def get_bind(self):
        return self._bind

    def execute(self, statement, params):
        self.sql = str(statement)
        self.params = params
        return _FakeRows(self._rows)


def _vector_row(**overrides):
    row = {
        "chunk_id": "c1",
        "document_id": "d1",
        "title": "Fees",
        "category": "Fees",
        "content": "Tuition is due in January.",
        "chunk_index": 0,
        "embedding_vec": [0.1, 0.2],
    }
    row.update(overrides)
    return row


def test_vector_search_filters_document_and_orders_by_distance(monkeypatch):
    monkeypatch.setattr(retrieval.embeddings, "is_enabled", lambda: True)
    monkeypatch.setattr(retrieval.embeddings, "embed_text", lambda _q: [0.2, 0.4])
    db = _FakeDb(rows=[_vector_row()])

    chunks = retrieval._vector_search(
        db, query="fees", top_k=3, document_id="doc-9"
    )

    assert "c.document_id = :document_id" in db.sql
    assert db.params["document_id"] == "doc-9"
    assert "<=> CAST(:query_vec AS vector)" in db.sql
    assert "query_vec" in db.params
    assert [chunk.document_id for chunk in chunks] == ["d1"]


def test_vector_search_orders_deterministically_without_pgvector(monkeypatch):
    monkeypatch.setattr(retrieval.embeddings, "is_enabled", lambda: True)
    monkeypatch.setattr(retrieval.embeddings, "embed_text", lambda _q: [0.2, 0.4])
    db = _FakeDb(dialect_name="sqlite", rows=[_vector_row()])

    retrieval._vector_search(db, query="fees", top_k=3, document_id=None)

    assert "<=>" not in db.sql
    assert "ORDER BY c.created_at DESC, c.id" in db.sql
    assert "document_id" not in db.params
