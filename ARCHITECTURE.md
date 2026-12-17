# Meera's Bakery OS — Architecture

## Design Principles

1. **Deterministic Core, Optional AI Edge:** All pricing, discounts, delivery thresholds, 24-hour notice checks, 4 kg/day cake capacity, and state transitions run in deterministic Python using `decimal.Decimal`. Optional Gemini AI (`google-genai`) only performs structured intent/entity extraction and never computes money or overrides rules.
2. **Event-Sourced Chronological Rebuild:** Raw WhatsApp messages (`Message`) are preserved verbatim and processed in `(received_date, received_time, message_id)` order. Rebuilding from message history produces identical state.
3. **Zero Silent Data Loss:** Modifications replace quantities in place, cancellations preserve payments and flag refunds, duplicates are logged in `EventRecord` + `Order.duplicate_message_ids`, and capacity overflows are flagged `Needs capacity review` without silently changing dates.

## Pipeline Flow

```
Raw WhatsApp Messages (data/sample_messages.json / Add Messages UI)
  │
  ▼
bakery/extractor.py ──► Optional Gemini SDK (GEMINI_API_KEY + GEMINI_MODEL)
  │                         └─► Strict Schema Validator (ignores AI prices)
  │                     Fallback on missing key / error / invalid output
  ▼                         ▼
bakery/parser.py ─────► Deterministic Local Parser (informal text + relative dates)
  │
  ▼
bakery/engine.py ─────► Chronological State Machine (BakeryEngine)
  │                       ├─ Idempotent merge_messages (SHA-256 fingerprint)
  │                       ├─ Order matching (modify / cancel / payment)
  │                       ├─ 24h notice + 0.5 kg / integer item validation
  │                       └─ 4.0 kg/day capacity recalculation
  │
  ├──► bakery/billing.py  (Decimal paise math, discounts, delivery, reported vs verified pay)
  ├──► bakery/planner.py  (Daily baking plan, Green/Amber/Red utilization, alt-date hints)
  ├──► bakery/replies.py  (Consolidated draft replies + Pending/Handled signatures)
  ├──► bakery/diff.py     (Before-and-After comparison table for live batches)
  └──► bakery/exports.py  (Orders, Bills, Baking Plan, Replies, and Audit CSVs)
  │
  ▼
app.py (7-page Streamlit SaaS UI) + bakery/storage.py (local JSON) + bakery/submission.py
```

## Module Responsibilities

| File | Responsibility |
|---|---|
| [config.py](bakery/config.py) | Single source of truth for prices, discounts, notice, and 4 kg capacity |
| [models.py](bakery/models.py) | Dataclasses (`Message`, `Order`, `OrderItem`, `PaymentRecord`, `BillBreakdown`, `EventRecord`, `ParsedMessage`) |
| [parser.py](bakery/parser.py) | Deterministic regex/rule extractor and WhatsApp export format parser |
| [extractor.py](bakery/extractor.py) | Hybrid Gemini + deterministic orchestrator and payload validator |
| [engine.py](bakery/engine.py) | Chronological state machine, duplicate detection, and capacity recalculation |
| [billing.py](bakery/billing.py) | `Decimal` billing, cupcake box optimization, and revenue/payment summaries |
| [planner.py](bakery/planner.py) | Daily baking schedule, conflict breakdown, and alternative date suggestions |
| [replies.py](bakery/replies.py) | Consolidated WhatsApp draft replies with `Pending`/`Handled` state |
| [diff.py](bakery/diff.py) | Before-and-After summary generator |
| [exports.py](bakery/exports.py) | CSV exporters for all 5 operational tables |
| [storage.py](bakery/storage.py) | Local JSON persistence (`sample_messages.json`, `messages_history.json`, `state.json`) |
| [submission.py](bakery/submission.py) | Generates `submission/` artifacts and `Meera_Bakery_OS_Final_Submission.zip` |
| [app.py](app.py) | 7-page Streamlit SaaS dashboard (`Overview`, `Orders`, `Bills & Dues`, `Baking Plan`, `Customer Replies`, `Add Messages`, `Message History`) |
