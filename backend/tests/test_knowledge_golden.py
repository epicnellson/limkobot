"""Golden checks for the seeded knowledge base.

These assertions guard the facts the bot must answer from the knowledge base.
They run without a database so they are safe in CI; the live retrieval check
lives in ``backend/scripts/eval_knowledge.py``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

SEED_PATH = (
    Path(__file__).resolve().parent.parent / "scripts" / "seed_university_knowledge.py"
)


def _load_seed_module():
    spec = importlib.util.spec_from_file_location("seed_university_knowledge", SEED_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SEED = _load_seed_module()
DOCUMENTS = SEED.DOCUMENTS
CORPUS = {doc["title"]: doc["content"] for doc in DOCUMENTS}

GOLDEN_FACTS = [
    (
        "Public Notice: 2026/2027 Admission Applications",
        [
            "NLE 250",
            "October 31, 2026",
            "51 Regent Road",
            "+23279301395",
            "+23299200919",
            "www.limkokwing.edu.sl",
            "Diploma in Banking and Finance",
        ],
    ),
    (
        "Tuition Fees 2024/2025 (Degree & Diploma)",
        ["NLE 11,520", "NLE 23,040", "NLE 9,600", "NLE 19,200", "NLE 50"],
    ),
    (
        "Academic Programmes (24)",
        ["Diploma in Information Technology", "Certificate in Information Technology"],
    ),
]


def _content_for(title_fragment: str) -> str:
    matches = [c for title, c in CORPUS.items() if title_fragment.lower() in title.lower()]
    assert matches, f"no seeded document matching {title_fragment!r}"
    return "\n".join(matches)


def test_golden_documents_are_seeded():
    for title, _tokens in GOLDEN_FACTS:
        assert _content_for(title), title


def test_golden_facts_are_present():
    missing = []
    for title, tokens in GOLDEN_FACTS:
        content = _content_for(title)
        for token in tokens:
            if token not in content:
                missing.append(f"{token!r} not in {title!r}")
    assert not missing, "\n".join(missing)


def test_every_document_has_content():
    for doc in DOCUMENTS:
        assert doc["title"].strip()
        assert doc["content"].strip()
        assert doc.get("category")
