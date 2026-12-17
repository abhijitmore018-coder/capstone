# Meera's Bakery OS — Final Report

## 1. Problem Statement
Meera operates a home bakery in Bengaluru receiving informal customer WhatsApp messages (orders, modifications, cancellations, advance payments, inquiries, and duplicates). Manual tracking risks missed notices, miscalculated cupcake/discount/delivery bills, double-counted modifications or duplicates, and exceeding the 4 kg/day cake baking capacity. **Meera's Bakery OS** converts raw messages chronologically into structured orders, exact INR bills, daily baking plans, audit logs, and draft replies.

## 2. Five-Line Implementation Plan
1. Extract structured information from customer messages.
2. Maintain order state across updates, cancellations and payments.
3. Calculate bills using deterministic business rules.
4. Generate baking schedules and pending customer replies.
5. Build a reusable dashboard and verify outputs through testing.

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
- **Messages Processed:** 12
- **Confirmed / Accepted Orders:** 4 (Cancelled: 1, Rejected: 1, Needs Clarification: 1)
- **Total Item Subtotal (Pre-Discount):** Rs 6,330.00
- **Total Repeat-Customer Discounts:** Rs 232.00
- **Total Delivery Fees:** Rs 80.00
- **Total Booked Revenue:** Rs 6,178.00
- **Customer-Reported Payments:** Rs 1,000.00 (Bank-Verified: Rs 0.00)
- **Total Outstanding Dues:** Rs 5,178.00
- **Refunds Due:** Rs 0.00

## 6. Final Baking Capacity Summary
Default scheduling assumption: all items are baked on their requested fulfilment date (4.0 kg/day cake limit; non-cake items tracked separately).

- **2026-12-17**: 3.5 kg / 4 kg (87.5%), remaining 0.5 kg, cupcakes=0, brownies=12, cookie_jars=0 (Within capacity)
- **2026-12-18**: 0.5 kg / 4 kg (12.5%), remaining 3.5 kg, cupcakes=12, brownies=0, cookie_jars=0 (Within capacity)
- **2026-12-19**: 0 kg / 4 kg (0.0%), remaining 4 kg, cupcakes=10, brownies=0, cookie_jars=3 (Within capacity)

- **Total Production Across Schedule:** 4 kg cake, 22 cupcakes, 12 brownies, 3 cookie jars.
- **Capacity Conflicts:** 0
- **Pending Draft Replies:** 8

## 7. Business Rule Validation
- 10% repeat-customer discount (`Anjali`, `Farhan`, `Kavya`, case-insensitive) applied to items only, never delivery.
- Delivery fee (Rs 80) waived on pickup or when discounted item subtotal >= Rs 1,500.
- Cupcake pricing auto-optimizes 6-piece boxes (Rs 270) + singles (Rs 50).
- Minimum 24-hour notice enforced (same-day rejected; next-day without exact HH:MM flagged provisionally).
- Cake weights validated as positive multiples of 0.5 kg; discrete items validated as positive whole integers; 4 kg/day capacity enforced without silent rescheduling.
- Modifications replace quantities; duplicates & inactive orders excluded from revenue and baking; refunds preserved on cancelled paid orders.

## 8. Test Results
21 passed in 4.24s (pytest -v: 19 unit/integration + 2 Streamlit AppTest UI suites); live gemini-3.5-flash-lite extraction verified separately.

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
Where did the AI go wrong, and how did I catch it?
Early in development, the AI-written regex splitter in bakery/parser.py split decimal cake weights like "0.75 kg" on the period and used a greedy \w+ modifier pattern that captured "6" instead of "12" in "make the cupcakes 12 not 6", which was caught immediately by running pytest on the 0.75 kg boundary and 12-message end-to-end tests and fixed with a non-decimal clause regex and [a-z]+ modifier pattern.
