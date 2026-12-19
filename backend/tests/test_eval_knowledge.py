from __future__ import annotations

import importlib.util
from pathlib import Path

from app.config import settings
from app.services import rag_service

SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent / "scripts" / "eval_knowledge.py"
)


def _load_script():
    spec = importlib.util.spec_from_file_location("eval_knowledge", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EVAL = _load_script()


def test_classify_passes_when_tokens_present_case_insensitively():
    status, missing = EVAL._classify("Contact the Finance Office", ["finance office"], 0.1)
    assert status == "PASS"
    assert missing == []


def test_classify_marks_generic_fallback_after_timeout_as_timeout(monkeypatch):
    monkeypatch.setattr(settings, "RAG_TIMEOUT_SECONDS", 2.0)
    status, missing = EVAL._classify(rag_service.FALLBACK_TEXT, ["NLE 250"], 1.5)
    assert status == "TIMEOUT"
    assert missing == ["NLE 250"]


def test_classify_marks_fast_fallback_as_miss(monkeypatch):
    monkeypatch.setattr(settings, "RAG_TIMEOUT_SECONDS", 2.0)
    status, _missing = EVAL._classify(rag_service.FALLBACK_TEXT, ["NLE 250"], 0.1)
    assert status == "FAIL"


def test_classify_marks_wrong_answer_as_miss():
    status, missing = EVAL._classify("The fee is NLE 300", ["NLE 250"], 0.2)
    assert status == "FAIL"
    assert missing == ["NLE 250"]


def test_percentile_handles_empty_and_ordered_values():
    assert EVAL._percentile([], 0.5) == 0.0
    assert EVAL._percentile([1.0, 2.0, 3.0], 0.5) == 2.0
    assert EVAL._percentile([1.0, 2.0, 3.0], 0.95) == 3.0
