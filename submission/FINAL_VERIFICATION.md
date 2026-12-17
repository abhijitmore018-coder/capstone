# Meera's Bakery OS — Final Verification Report

**Audit Date:** 2026-12-17  
**Dataset Verified:** Original 12-message challenge baseline (`data/sample_messages.json`) + isolated Phase 8 live-update simulation (`MSG-A` through `MSG-F`)

---

## A. Requirements Coverage

| Requirement | Status | Actual Evidence | Source / Test |
|---|---|---|---|
| Pricing & Decimal Arithmetic | PASS | Exact `Decimal` calculation: Chocolate Rs 800/kg, Red velvet Rs 950/kg, Eggless +Rs 100/kg, Brownie Rs 60, Cupcake box Rs 270 / single Rs 50, Cookie jar Rs 350 | `bakery/config.py`, `bakery/billing.py`, `test_phase7_complete_pricing_validation_capacity_and_reliability` |
| Order of Operations & Discounts | PASS | Item subtotal → 10% case-insensitive repeat discount (`Anjali`, `Farhan`, `Kavya`) → delivery fee (`>= Rs 1,500` free; pickup free) → payments → due | `bakery/billing.py`, `test_rule_1_case_insensitive_discount_on_items_only`, `test_rule_2_and_3_delivery_threshold_after_discount_and_free_pickup` |
| 24-Hour Notice & Provisional Time Flag | PASS | Same-day (`Kiran`) rejected; `<24h` exact next-day rejected; `==24h` valid; missing clock time (`Kavya`, `Imran`) flagged `notice_verified=False` | `bakery/engine.py`, `test_rule_4_and_5_24_hour_notice_and_provisional_unknown_time` |
| Cake Weight & Discrete Quantity Validation | PASS | Positive 0.5 kg cake increments enforced; `0`, `-1`, `0.75` kg cakes and `2.5` / `-3` discrete items flagged `Needs clarification` | `bakery/parser.py`, `bakery/engine.py`, `test_rule_8_cake_weights_must_be_positive_half_kg_multiples`, `test_phase7_complete_pricing_validation_capacity_and_reliability` |
| 4 kg/Day Cake Capacity & Recalculation | PASS | Exactly `4.0 kg` allowed; `4.5 kg` flagged `Needs capacity review` without silent rescheduling; Anjali's cancellation frees capacity so Imran (`1.5 kg`) becomes `Accepted` | `bakery/engine.py`, `bakery/planner.py`, `test_rule_6_7_and_14_capacity_4kg_limit_and_no_silent_reschedule`, `test_phase8_live_update_simulation_sequence_a_through_f` |
| Modifications, Cancellations & Duplicates | PASS | Rohit cupcakes `6 -> 12` (not `18`); Anjali cancelled (`0` revenue/baking); Divya duplicate (`MSG-011`) retained in audit trail, single order kept | `bakery/engine.py`, `test_rule_11_12_13_end_to_end_sample_messages_and_deterministic_rebuild` |
| Payments, Refunds & Unverified Claim Notice | PASS | Payments reduce `outstanding`, never `active_revenue`; paid cancelled order flags refund; UI notes payments are customer-reported pending bank check | `bakery/billing.py`, `app.py`, `test_rule_10_and_15_payment_after_bill_overpayment_and_cancelled_refund` |
| Consolidated Draft Replies & Handled State | PASS | 8 consolidated pending drafts on baseline (one per customer, no duplicate Divya confirmation); `Handled` survives restart unless new event occurs | `bakery/replies.py`, `test_phase6_all_8_baseline_replies_consolidated_and_no_duplicate_confirmation`, `test_reply_consolidation_and_handled_state_persistence` |
| Hybrid Gemini AI + Validation + Fallback | PASS (Mocked) / NOT VERIFIED (Live API) | Mocked `google-genai` extraction validated and ignores prompt-injected prices; API error/invalid JSON falls back to local parser; live API call not verified (`GEMINI_API_KEY` unset) | `bakery/extractor.py`, `test_gemini_extraction_validation_and_api_failure_fallback` |
| Persistence, Idempotency & CSV Exports | PASS | `merge_messages` skips re-imported batches; JSON reload preserves state; all 5 CSV exports match state even on empty datasets | `bakery/engine.py`, `bakery/storage.py`, `bakery/exports.py`, `test_batch_reimport_idempotency_and_repeated_payment_amounts` |
| Streamlit Startup & Runtime Health | PASS | `python -m streamlit run app.py` started and `/_stcore/health` returned `ok` with 0 errors | `app.py` |
| Live Browser Visual Inspection | NOT VERIFIED | Chrome DevTools remote debugging (`DevToolsActivePort`) not enabled on host | — |

---

## B. Financial Reconciliation

| Metric | Expected Original Baseline | Actual Original Baseline | Current Live Dataset | Difference & Reason |
|---|---|---|---|---|
| Active Accepted Orders | 4 | 4 | 4 | 0 (live dataset equals baseline; no organizer new messages pasted) |
| Items Subtotal (Pre-Discount) | Rs 6,330.00 | Rs 6,330.00 | Rs 6,330.00 | Rs 0.00 |
| Total Discounts (Kavya 10%) | Rs 232.00 | Rs 232.00 | Rs 232.00 | Rs 0.00 |
| Items Subtotal (After Discount) | Rs 6,098.00 | Rs 6,098.00 | Rs 6,098.00 | Rs 0.00 |
| Total Delivery Charges (Rohit) | Rs 80.00 | Rs 80.00 | Rs 80.00 | Rs 0.00 |
| Total Booked Revenue | Rs 6,178.00 | Rs 6,178.00 | Rs 6,178.00 | Rs 0.00 |
| Customer-Reported Payments | Rs 1,000.00 | Rs 1,000.00 | Rs 1,000.00 | Rs 0.00 |
| Total Outstanding Dues | Rs 5,178.00 | Rs 5,178.00 | Rs 5,178.00 | Rs 0.00 |

Verification check: `6,330.00 - 232.00 + 80.00 = 6,178.00`; `6,178.00 - 1,000.00 = 5,178.00`.

---

## C. Baking Plan Validation

Default scheduling assumption documented in UI and planner: all items are baked on their requested fulfilment date.

| Date | Expected Cake (kg) | Actual Cake (kg) | Remaining Capacity (kg) | Non-Cake Items | Validation Status |
|---|---|---|---|---|---|
| 2026-12-17 (Thu) | 3.5 kg | 3.5 kg (Kavya 2.0 + Imran 1.5) | 0.5 kg | 12 brownies | PASS (`87.5%`, provisional time confirmation flagged) |
| 2026-12-18 (Fri) | 0.5 kg | 0.5 kg (Rohit 0.5 eggless) | 3.5 kg | 12 cupcakes | PASS (`12.5%`) |
| 2026-12-19 (Sat) | 0.0 kg | 0.0 kg | 4.0 kg | 10 cupcakes, 3 cookie jars | PASS (`0.0%`) |
| **Total** | **4.0 kg** | **4.0 kg** | — | **22 cupcakes, 12 brownies, 3 cookie jars** | **PASS** |

---

## D. Bugs Discovered and Fixed

1. **Decimal & negative/fractional quantity parsing gap**
   - **Description:** Negative cake weights (`-1 kg`) and negative/fractional discrete items (`-3 cupcakes`, `2.5 brownies`) dropped the sign or integer prefix in regex extraction and were not validated in `BakeryEngine`.
   - **Root cause:** Unsigned `\d+` regexes in `bakery/parser.py` and missing discrete integer validation in `bakery/engine.py`.
   - **Files changed:** `bakery/parser.py`, `bakery/engine.py`.
   - **Fix applied:** Updated regexes to capture `-?\d+(?:\.\d+)?` and enforced positive whole-number validation for brownies, cupcakes, and cookie jars.
   - **Regression test result:** `test_phase7_complete_pricing_validation_capacity_and_reliability` PASSED.

2. **Duplicate confirmation & premature reminder clutter in replies**
   - **Description:** Divya's duplicate message (`MSG-011`) generated a second `Order confirmation` reply, and unpaid accepted orders emitted an immediate `Outstanding payment reminder` alongside their initial confirmation.
   - **Root cause:** `bakery/replies.py` emitted separate reply items for `EventType.DUPLICATE` and un-handled orders' balances.
   - **Files changed:** `bakery/replies.py`.
   - **Fix applied:** Consolidated duplicate awareness into the single order confirmation (`8` total drafts for `8` customers) and gated `Outstanding payment reminder` on confirmations already marked `Handled`.
   - **Regression test result:** `test_phase6_all_8_baseline_replies_consolidated_and_no_duplicate_confirmation` PASSED.

3. **Payment claim wording & next-day vague time verification**
   - **Description:** UI labeled customer WhatsApp payment claims as `"Actual cash / UPI collected"`, and `"tomorrow evening"` without an explicit clock time could bypass time-confirmation flagging when `>=24h` from 17:00.
   - **Root cause:** UI copy in `app.py` / `bakery/replies.py` and an `"evening"` shortcut in `_check_notice_requirement`.
   - **Files changed:** `app.py`, `bakery/replies.py`, `bakery/engine.py`.
   - **Fix applied:** Relabeled UI/replies as customer-reported payments pending bank verification, and required explicit `HH:MM` clock time to mark next-day 24h notice as verified.
   - **Regression test result:** `test_phase8_live_update_simulation_sequence_a_through_f` PASSED.
