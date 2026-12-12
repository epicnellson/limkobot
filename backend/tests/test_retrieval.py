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


def test_category_boosts_empty_for_general_question():
    assert retrieval.category_boosts("what is the weather today") == {}


def test_search_without_database_returns_empty():
    retrieval.clear_cache()

    assert retrieval.search(None, "fees") == []


def test_search_blank_query_returns_empty():
    assert retrieval.search(None, "   ") == []
