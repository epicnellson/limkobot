import logging

from sqlalchemy import create_engine, text

from app.routers import webhook
from app.services import timing


def test_timed_logs_stage_message_and_fields(caplog):
    timing.set_message_id("wamid.stage-test")
    with caplog.at_level(logging.INFO, logger="app.services.timing"):
        with timing.timed("unit_stage", rows=3):
            pass
    message = next(
        record.getMessage()
        for record in caplog.records
        if "stage=unit_stage" in record.getMessage()
    )
    assert "message_id=wamid.stage-test" in message
    assert "rows=3" in message
    assert " ms=" in message


def test_query_counter_tracks_sql_only_inside_context():
    engine = create_engine("sqlite://")
    timing.record_query()  # inactive: must be a no-op
    token = timing.start_query_count()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            connection.execute(text("SELECT 2"))
    finally:
        count = timing.finish_query_count(token)
    assert count >= 2
    timing.record_query()  # counter restored to inactive


def test_process_text_logs_total_stage_and_query_count(caplog):
    timing.set_message_id("-")
    with caplog.at_level(logging.INFO, logger="app.routers.webhook"):
        webhook._process_text("155501234567", "hello", "wamid.timing-test")
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "stage=db_queries" in message and "wamid.timing-test" in message
        for message in messages
    )
    assert any(
        "stage=process_total" in message and "wamid.timing-test" in message
        for message in messages
    )
