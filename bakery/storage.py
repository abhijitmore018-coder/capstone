"""JSON persistence layer for messages, reply states, and computed Bakery OS state."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from bakery.billing import calculate_order_bill, summarize_revenue
from bakery.engine import BakeryEngine
from bakery.models import Message
from bakery.planner import build_baking_plan
from bakery.replies import generate_replies

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MESSAGES_PATH = BASE_DIR / "data" / "sample_messages.json"
WORKING_MESSAGES_PATH = BASE_DIR / "data" / "messages_history.json"
DEFAULT_STATE_PATH = BASE_DIR / "data" / "state.json"


def load_messages(path: Path | str = DEFAULT_MESSAGES_PATH) -> list[Message]:
    """Load raw WhatsApp messages from JSON file."""
    file_path = Path(path)
    if not file_path.exists():
        return []
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    return [Message.from_dict(item) for item in raw]


def save_messages(messages: list[Message], path: Path | str = WORKING_MESSAGES_PATH) -> None:
    """Persist WhatsApp message history to JSON file."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [m.to_dict() for m in messages]
    file_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_working_messages() -> list[Message]:
    """Load persisted working history if available, else seed from sample_messages.json."""
    if WORKING_MESSAGES_PATH.exists():
        return load_messages(WORKING_MESSAGES_PATH)
    return load_messages(DEFAULT_MESSAGES_PATH)


def build_state_payload(
    engine: BakeryEngine,
    messages: list[Message],
    reply_states: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Serialize complete deterministic application state to JSON-friendly dict."""
    baking_plan = build_baking_plan(engine.orders)
    replies = generate_replies(
        engine.orders,
        engine.events,
        existing_reply_states=reply_states,
    )
    revenue = summarize_revenue(engine.orders)

    updated_reply_states = dict(reply_states or {})
    for r in replies:
        updated_reply_states[r.reply_key] = {
            "status": r.status,
            "version_signature": r.version_signature,
            "draft_text": r.draft_text,
        }

    return {
        "messages": [m.to_dict() for m in messages],
        "orders": [
            {
                **o.to_dict(),
                "bill": calculate_order_bill(o).to_dict(),
            }
            for o in engine.orders
        ],
        "events": [e.to_dict() for e in engine.events],
        "baking_plan": [p.to_dict() for p in baking_plan],
        "replies": [r.to_dict() for r in replies],
        "reply_states": updated_reply_states,
        "revenue_summary": {k: str(v) for k, v in revenue.items()},
    }


def save_state(
    engine: BakeryEngine,
    messages: list[Message],
    path: Path | str = DEFAULT_STATE_PATH,
    reply_states: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Save computed state JSON to disk and return payload."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_state_payload(engine, messages, reply_states=reply_states)
    file_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def load_state(path: Path | str = DEFAULT_STATE_PATH) -> dict[str, Any] | None:
    """Load saved state JSON if present."""
    file_path = Path(path)
    if not file_path.exists():
        return None
    return json.loads(file_path.read_text(encoding="utf-8"))
