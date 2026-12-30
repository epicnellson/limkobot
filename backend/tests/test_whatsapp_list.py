from app.routers import webhook
from app.services import reply_engine, whatsapp_service


def test_webhook_interactive_list_reply_maps_menu_row_to_digit():
    payload = webhook._build_job_payload(
        {"interactive": {"list_reply": {"id": "menu_faculty", "title": "Faculty"}}},
        "interactive",
        "232760000000",
        "wamid.1",
    )

    assert payload["text"] == "4"


def test_webhook_interactive_list_reply_unknown_id_uses_title():
    payload = webhook._build_job_payload(
        {"interactive": {"list_reply": {"id": "menu_unknown", "title": "Other help"}}},
        "interactive",
        "232760000000",
        "wamid.2",
    )

    assert payload["text"] == "Other help"


def test_webhook_interactive_button_reply_still_maps_suggestion():
    payload = webhook._build_job_payload(
        {"interactive": {"button_reply": {"id": "topic_fees", "title": "Fees"}}},
        "interactive",
        "232760000000",
        "wamid.3",
    )

    assert payload["text"] == reply_engine.suggestion_query("topic_fees")


def test_welcome_menu_list_body_has_no_numbered_block():
    reply = reply_engine.WELCOME_TEXT

    assert not reply_engine.shows_menu_block(reply)
    body = reply_engine.menu_list_body(reply)
    assert body == reply
    assert "See options" in body
    assert "Reply a number:" not in body


def test_menu_list_body_strips_numbered_block_from_legacy_text():
    body = reply_engine.menu_list_body("Pick a topic below.Reply a number:\n1. Fees")
    assert body == "Pick a topic below."
    assert "Reply a number:" not in body


def test_normalise_list_sections_caps_rows_and_text():
    rows = [
        {"id": f"row_{i}", "title": "T" * 40, "description": "D" * 100}
        for i in range(15)
    ]
    rows.insert(1, {"id": "", "title": "No id"})
    rows.insert(2, {"id": "no_title", "title": "   "})

    cleaned = whatsapp_service._normalise_list_sections(
        [{"title": "S" * 40, "rows": rows}]
    )

    assert len(cleaned) == 1
    assert len(cleaned[0]["rows"]) == whatsapp_service.MAX_LIST_ROWS
    assert len(cleaned[0]["title"]) == whatsapp_service.MAX_LIST_SECTION_TITLE
    first = cleaned[0]["rows"][0]
    assert first["id"] == "row_0"
    assert len(first["title"]) == whatsapp_service.MAX_LIST_ROW_TITLE
    assert len(first["description"]) == whatsapp_service.MAX_LIST_ROW_DESCRIPTION


def test_normalise_list_sections_drops_empty_sections():
    cleaned = whatsapp_service._normalise_list_sections(
        [
            {"title": "Empty", "rows": []},
            {"title": "Bad", "rows": [{"id": "", "title": ""}]},
            "not a dict",
        ]
    )

    assert cleaned == []


def test_send_list_skips_without_credentials(monkeypatch):
    monkeypatch.setattr(whatsapp_service, "_credentials", lambda: ("", ""))

    result = whatsapp_service.send_list(
        "232760000000",
        "Choose an option",
        "Menu",
        [{"title": "Topics", "rows": [{"id": "menu_fees", "title": "Fees"}]}],
    )

    assert result is None


def test_send_list_refuses_empty_body():
    result = whatsapp_service.send_list(
        "232760000000",
        "   ",
        "Menu",
        [{"title": "Topics", "rows": [{"id": "menu_fees", "title": "Fees"}]}],
    )

    assert result is None


def test_send_list_posts_interactive_payload(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"messages": [{"id": "wamid.1"}]}

    class FakeClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return FakeResponse()

    monkeypatch.setattr(whatsapp_service, "_credentials", lambda: ("123", "token"))
    monkeypatch.setattr(whatsapp_service.httpx, "Client", FakeClient)

    result = whatsapp_service.send_list(
        "232760000000",
        "Reply a number:" + "\n" + "1. Fees",
        "See options",
        [{"title": "Topics", "rows": [{"id": "menu_fees", "title": "Fees"}]}],
        header_text="LimkoBot",
    )

    assert result == {"messages": [{"id": "wamid.1"}]}
    body = captured["json"]
    assert body["type"] == "interactive"
    interactive = body["interactive"]
    assert interactive["type"] == "list"
    assert interactive["header"] == {"type": "text", "text": "LimkoBot"}
    assert interactive["action"]["button"] == "See options"
    assert interactive["action"]["sections"][0]["rows"][0]["id"] == "menu_fees"
    assert captured["headers"]["Authorization"] == "Bearer token"
