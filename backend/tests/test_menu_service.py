from types import SimpleNamespace

import pytest

from app.services import menu_service


@pytest.fixture(autouse=True)
def _no_db(monkeypatch):
    monkeypatch.setattr(menu_service, "_load_db_rows", lambda: None)
    menu_service.invalidate_cache()
    yield
    menu_service.invalidate_cache()


def test_default_items_have_nine_ordered_keys():
    items = menu_service.default_items()

    assert [item["key"] for item in items] == [
        "fees",
        "exam_schedule",
        "registration",
        "faculty",
        "support",
        "finance",
        "hackathon",
        "field_trip",
        "limnight",
    ]
    assert all(item["enabled"] for item in items)
    assert all(item["content"] == "" for item in items)


def test_menu_text_numbers_every_item():
    text = menu_service.menu_text()

    assert text.startswith("Reply a number:\n")
    assert "1. Fees" in text
    assert "4. Faculty" in text
    assert "6. Finance" in text
    assert "9. Limnight" in text


def test_list_rows_follow_whatsapp_limits():
    items = [
        {
            "key": f"k{i}",
            "title": "A very long title that exceeds the limit",
            "description": "d" * 100,
        }
        for i in range(1, 13)
    ]

    rows = menu_service.list_rows(items)

    assert len(rows) == menu_service.MAX_ROWS
    assert rows[0]["id"] == "menu_k1"
    assert len(rows[0]["title"]) == menu_service.MAX_ROW_TITLE
    assert len(rows[0]["description"]) == menu_service.MAX_ROW_DESCRIPTION


def test_list_rows_omit_blank_descriptions():
    rows = menu_service.list_rows(
        [{"key": "fees", "title": "Fees", "description": "   "}]
    )

    assert rows == [{"id": "menu_fees", "title": "Fees"}]


def test_digit_for_id_maps_row_ids_to_current_numbers():
    assert menu_service.digit_for_id("menu_faculty") == "4"
    assert menu_service.digit_for_id("menu_limnight") == "9"
    assert menu_service.digit_for_id("menu_unknown") is None
    assert menu_service.digit_for_id("btn_something") is None
    assert menu_service.digit_for_id(None) is None


def test_db_overrides_merge_sort_and_filter_disabled():
    rows = {
        "fees": {
            "title": "Tuition & fees",
            "description": "Updated",
            "content": "Pay by Friday.",
            "sort_order": 99,
            "enabled": True,
        },
        "support": {
            "title": "Support",
            "description": "",
            "content": "",
            "sort_order": 1,
            "enabled": False,
        },
    }

    items = menu_service._merge(rows)

    keys = [item["key"] for item in items]
    assert keys[-1] == "fees"
    assert items[-1]["title"] == "Tuition & fees"
    assert items[-1]["content"] == "Pay by Friday."
    assert "support" not in keys


def test_update_items_rejects_unknown_key_and_empty_title():
    class FakeDB:
        def get(self, model, key):
            return SimpleNamespace(key=key, title="Fees", sort_order=1)

        def add(self, row):
            pass

        def commit(self):
            pass

    with pytest.raises(ValueError, match="unknown menu key"):
        menu_service.update_items([{"key": "nope", "title": "X"}], FakeDB())
    with pytest.raises(ValueError, match="cannot be empty"):
        menu_service.update_items([{"key": "fees", "title": "  "}], FakeDB())


def test_query_for_intent_reads_defaults():
    assert menu_service.query_for_intent("finance") == (
        "finance office fees payment methods and contact"
    )
    assert menu_service.query_for_intent("missing") is None
