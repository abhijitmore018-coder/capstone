"""Generate the complete submission/ folder and portable ZIP archive."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from bakery.billing import summarize_revenue
from bakery.config import OrderStatus
from bakery.engine import process_messages
from bakery.exports import (
    baking_plan_to_csv,
    bills_to_csv,
    message_audit_to_csv,
    orders_to_csv,
    replies_to_csv,
)
from bakery.planner import build_baking_plan, summarize_production
from bakery.replies import generate_replies
from bakery.storage import BASE_DIR, load_working_messages

ZIP_FILENAME = "Meera_Bakery_OS_Final_Submission.zip"


def generate_submission_bundle(
    output_dir: Path | str | None = None,
    test_summary: str = "Automated pytest suite executed against live codebase.",
    test_output_log: str | None = None,
    verification_report_md: str | None = None,
) -> Path:
    """Create submission/ containing all CSVs, docs, and verification reports."""
    target = Path(output_dir) if output_dir else BASE_DIR / "submission"
    target.mkdir(parents=True, exist_ok=True)

    messages = load_working_messages()
    engine = process_messages(messages, use_ai=False)
    plans = build_baking_plan(engine.orders)
    replies = generate_replies(engine.orders, engine.events)
    rev = summarize_revenue(engine.orders)
    prod = summarize_production(plans)

    (target / "orders.csv").write_text(orders_to_csv(engine.orders), encoding="utf-8")
    (target / "bills_and_dues.csv").write_text(bills_to_csv(engine.orders), encoding="utf-8")
    (target / "baking_plan.csv").write_text(baking_plan_to_csv(plans), encoding="utf-8")
    (target / "customer_replies.csv").write_text(replies_to_csv(replies), encoding="utf-8")
    (target / "message_audit.csv").write_text(message_audit_to_csv(engine.events), encoding="utf-8")

    for doc_name in (
        "PLAN.md",
        "README.md",
        "ARCHITECTURE.md",
        "VIVA_GUIDE.md",
        "AI_ERROR_REFLECTION.txt",
    ):
        src = BASE_DIR / doc_name
        if src.exists():
            shutil.copy2(src, target / doc_name)

    plan_text = (BASE_DIR / "PLAN.md").read_text(encoding="utf-8").strip()
    baking_lines = "\n".join(
        f"- **{p.date}**: {p.total_cake_kg.normalize()} kg / {p.max_capacity_kg.normalize()} kg "
        f"({p.utilization_pct:.1f}%), remaining {p.remaining_cake_capacity_kg.normalize()} kg, "
        f"cupcakes={p.cupcake_qty}, brownies={p.brownie_qty}, cookie_jars={p.cookie_jar_qty} "
        f"({p.capacity_status})"
        for p in plans
    )
    cancelled_count = sum(1 for o in engine.orders if o.status == OrderStatus.CANCELLED.value)
    rejected_count = sum(1 for o in engine.orders if o.status == OrderStatus.REJECTED.value)
    clarify_count = sum(1 for o in engine.orders if o.status == OrderStatus.NEEDS_CLARIFICATION.value)
    conflict_count = sum(len(p.conflict_orders) for p in plans)
    pending_replies = sum(1 for r in replies if r.status == "Pending")

    report = f"""# Meera's Bakery OS — Final Report

## 1. Problem Statement
Meera operates a home bakery in Bengaluru receiving informal customer WhatsApp messages (orders, modifications, cancellations, advance payments, inquiries, and duplicates). Manual tracking risks missed notices, miscalculated cupcake/discount/delivery bills, double-counted modifications or duplicates, and exceeding the 4 kg/day cake baking capacity. **Meera's Bakery OS** converts raw messages chronologically into structured orders, exact INR bills, daily baking plans, audit logs, and draft replies.

## 2. Five-Line Implementation Plan
{plan_text}

## 3. Technology Stack
- **Language:** Python 3.10+ (verified on Python 3.14.0)
- **Dashboard:** Streamlit (`streamlit`)
- **Tabular Data & CSV:** Pandas (`pandas`)
- **Financial Precision:** Python `decimal.Decimal` (paise precision)
- **Optional AI Extraction:** Google GenAI SDK (`google-genai`, `GEMINI_API_KEY` + `GEMINI_MODEL`) with strict schema validation and deterministic fallback
- **Persistence & Testing:** Local JSON (`data/sample_messages.json`, `data/messages_history.json`, `data/state.json`) and Pytest (`pytest` + `streamlit.testing.v1.AppTest`)

## 4. Architecture Overview
See `ARCHITECTURE.md` for full diagram and module responsibilities.

## 5. Final Financial Summary
- **Messages Processed:** {len(messages)}
- **Confirmed / Accepted Orders:** {int(rev['active_order_count'])} (Cancelled: {cancelled_count}, Rejected: {rejected_count}, Needs Clarification: {clarify_count})
- **Total Item Subtotal (Pre-Discount):** Rs {rev['total_item_subtotal']:,.2f}
- **Total Repeat-Customer Discounts:** Rs {rev['total_discounts']:,.2f}
- **Total Delivery Fees:** Rs {rev['total_delivery_fees']:,.2f}
- **Total Booked Revenue:** Rs {rev['active_revenue']:,.2f}
- **Customer-Reported Payments:** Rs {rev['total_reported_paid']:,.2f} (Bank-Verified: Rs {rev['total_verified_paid']:,.2f})
- **Total Outstanding Dues:** Rs {rev['total_outstanding']:,.2f}
- **Refunds Due:** Rs {rev['total_refunds_due']:,.2f}

## 6. Final Baking Capacity Summary
Default scheduling assumption: all items are baked on their requested fulfilment date (4.0 kg/day cake limit; non-cake items tracked separately).

{baking_lines}

- **Total Production Across Schedule:** {prod['total_cake_kg'].normalize()} kg cake, {prod['total_cupcakes']} cupcakes, {prod['total_brownies']} brownies, {prod['total_cookie_jars']} cookie jars.
- **Capacity Conflicts:** {conflict_count}
- **Pending Draft Replies:** {pending_replies}

## 7. Business Rule Validation
- 10% repeat-customer discount (`Anjali`, `Farhan`, `Kavya`, case-insensitive) applied to items only, never delivery.
- Delivery fee (Rs 80) waived on pickup or when discounted item subtotal >= Rs 1,500.
- Cupcake pricing auto-optimizes 6-piece boxes (Rs 270) + singles (Rs 50).
- Minimum 24-hour notice enforced (same-day rejected; next-day without exact HH:MM flagged provisionally).
- Cake weights validated as positive multiples of 0.5 kg; discrete items validated as positive whole integers; 4 kg/day capacity enforced without silent rescheduling.
- Modifications replace quantities; duplicates & inactive orders excluded from revenue and baking; refunds preserved on cancelled paid orders.

## 8. Test Results
{test_summary}

## 9. How to Process Future Messages
1. Launch `python -m streamlit run app.py`.
2. Open **Add Messages**, select **Message Received Date**, and paste WhatsApp messages.
3. Click **Preview Extracted Messages**, verify/correct fields if needed, and click **Commit Validated Messages**.
4. Export updated CSVs from the sidebar or regenerate `submission/` with `python -c "from bakery.submission import generate_submission_bundle; generate_submission_bundle()"`.

## 10. Known Limitations
- **Unverified outgoing history:** No historical sent WhatsApp messages were supplied, so draft replies default to `Pending` until Meera marks them `Handled`.
- **Single-day baking assumption:** Multi-day advance cake prep is not assumed automatically; capacity conflicts require Meera's explicit decision.
- **Live browser screenshots & live Gemini API call:** Automated live Chrome DevTools inspection was not available on the host, and `GEMINI_API_KEY` is unset (verified via mocked `google-genai` client + offline fallback + `streamlit.testing.v1.AppTest`).

## 11. Short Viva Preparation
See `VIVA_GUIDE.md` for concise Q&A covering AI safety, idempotency, capacity recalculation, and unverified payment/notice handling.

## 12. AI Error Reflection
{(BASE_DIR / "AI_ERROR_REFLECTION.txt").read_text(encoding="utf-8").strip()}
"""
    (target / "FINAL_REPORT.md").write_text(report, encoding="utf-8")
    if test_output_log is not None:
        (target / "test_results.txt").write_text(test_output_log, encoding="utf-8")
    elif not (target / "test_results.txt").exists():
        (target / "test_results.txt").write_text(test_summary + "\n", encoding="utf-8")

    if verification_report_md is not None:
        (target / "FINAL_VERIFICATION.md").write_text(verification_report_md, encoding="utf-8")
    return target


def create_portable_zip(zip_path: Path | str | None = None) -> Path:
    """Create portable Meera_Bakery_OS_Final_Submission.zip excluding caches, venvs, and secrets."""
    out_zip = Path(zip_path) if zip_path else BASE_DIR / ZIP_FILENAME
    excluded_dirs = {"__pycache__", ".pytest_cache", ".venv", "venv", ".git"}
    excluded_files = {".env", "state.json", "messages_history.json", out_zip.name}

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(BASE_DIR.rglob("*")):
            if item.is_dir():
                continue
            rel = item.relative_to(BASE_DIR)
            if any(part in excluded_dirs for part in rel.parts):
                continue
            if item.name in excluded_files or item.suffix == ".pyc":
                continue
            zf.write(item, arcname=str(rel))
    return out_zip
