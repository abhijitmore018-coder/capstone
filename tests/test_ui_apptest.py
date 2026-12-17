"""Streamlit AppTest verification for page rendering, navigation, and widget interactions."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import bakery.storage as storage

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


@pytest.fixture
def isolated_storage(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(storage, "WORKING_MESSAGES_PATH", tmp_path / "messages_history.json")
    monkeypatch.setattr(storage, "DEFAULT_STATE_PATH", tmp_path / "state.json")
    return tmp_path


def test_apptest_navigation_across_all_7_pages(isolated_storage):
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception

    # Overview page checks
    assert any("Business Overview" in s.value for s in at.subheader)
    markdown_text = "\n".join(m.value for m in at.markdown)
    assert "Rs 6,178.00" in markdown_text
    assert "Rs 1,000.00" in markdown_text
    assert "Rs 5,178.00" in markdown_text

    # Navigate through all pages
    for page_name in [
        "Orders",
        "Bills & Dues",
        "Baking Plan",
        "Customer Replies",
        "Add Messages",
        "Message History",
    ]:
        at.sidebar.radio(key="nav_page").set_value(page_name).run()
        assert not at.exception, f"Exception on page {page_name}: {at.exception}"


def test_apptest_orders_search_replies_handled_and_add_messages_workflow(isolated_storage):
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception

    # 1. Orders search filter
    at.sidebar.radio(key="nav_page").set_value("Orders").run()
    at.text_input(key="ord_search").set_value("Kavya").run()
    assert not at.exception
    assert len(at.dataframe[0].value) == 1
    assert at.dataframe[0].value.iloc[0]["Customer"] == "Kavya"

    # 2. Mark a Customer Reply as Handled and confirm persistence
    at.sidebar.radio(key="nav_page").set_value("Customer Replies").run()
    assert not at.exception
    handled_btn = next(b for b in at.button if b.key and b.key.startswith("hdl_"))
    handled_btn.click().run()
    assert not at.exception
    saved_state = storage.load_state(storage.DEFAULT_STATE_PATH)
    assert any(v.get("status") == "Handled" for v in saved_state["reply_states"].values())

    # 3. Add Messages: preview -> commit -> verify Overview updated -> re-import idempotency
    at.sidebar.radio(key="nav_page").set_value("Add Messages").run()
    at.text_area(key="add_b_text").set_value("17:00 Vikram: 1 kg chocolate truffle on sat pickup").run()
    at.button(key="btn_preview_batch").click().run()
    assert not at.exception
    assert any(b.key == "btn_commit_preview" for b in at.button)

    at.button(key="btn_commit_preview").click().run()
    assert not at.exception
    assert any("Committed 1 new message(s)" in s.value for s in at.success)

    # Check Overview reflects 5 active orders & Rs 6,978.00
    at.sidebar.radio(key="nav_page").set_value("Overview").run()
    overview_md = "\n".join(m.value for m in at.markdown)
    assert "Rs 6,978.00" in overview_md

    # Re-importing the exact same message skips it idempotently
    at.sidebar.radio(key="nav_page").set_value("Add Messages").run()
    at.text_area(key="add_b_text").set_value("17:00 Vikram: 1 kg chocolate truffle on sat pickup").run()
    at.button(key="btn_preview_batch").click().run()
    at.button(key="btn_commit_preview").click().run()
    assert any("Committed 0 new message(s); skipped 1" in s.value for s in at.success)
