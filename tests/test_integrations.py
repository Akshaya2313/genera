from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine

from backend import app as genera
from backend.config import Settings


def test_groq_text_and_image_review(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    class FakeGroq:
        def __init__(self, api_key: str) -> None:
            assert api_key == "mock-groq-key"
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **kwargs):
            requests.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content=json.dumps({"confidence": 0.91, "note": "Bill details are consistent."}),
            ))])

    import groq

    monkeypatch.setattr(genera.settings, "groq_api_key", "mock-groq-key")
    monkeypatch.setattr(groq, "Groq", FakeGroq)
    text_result = asyncio.run(genera.analyze_bill("Amount due: $120", {"category": "water"}))
    image_result = asyncio.run(genera.analyze_bill("", {"category": "medical"}, "data:image/png;base64,AA=="))

    assert text_result == (0.91, "Bill details are consistent.")
    assert image_result == text_result
    assert requests[0]["model"] == "llama-3.3-70b-versatile"
    assert requests[1]["model"] == "meta-llama/llama-4-scout-17b-16e-instruct"
    assert requests[1]["messages"][1]["content"][1]["type"] == "image_url"


def test_database_url_reads_postgresql_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+pg8000://genera:local-only@localhost:5432/genera")
    configured = Settings(_env_file=None)
    assert configured.database_url.startswith("postgresql+pg8000://")
    assert configured.database_url.endswith("/genera")
    engine = create_engine(configured.database_url)
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "pg8000"
    engine.dispose()