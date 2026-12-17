"""Pytest fixtures ensuring unit/UI tests run offline without burning live API quota."""

import pytest


@pytest.fixture(autouse=True)
def _isolate_gemini_env(monkeypatch):
    """Keep deterministic tests offline unless a test explicitly sets GEMINI_API_KEY."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
