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


def test_combine_score_is_bounded():
    assert retrieval.combine_score(10, 10) == 1.0
    assert retrieval.combine_score(0, 0) == 0.0
    assert retrieval.combine_score("bad", None) == 0.0


def test_search_without_database_returns_empty():
    retrieval.clear_cache()

    assert retrieval.search(None, "fees") == []


def test_search_blank_query_returns_empty():
    assert retrieval.search(None, "   ") == []
