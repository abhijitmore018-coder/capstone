# Meera's Bakery OS — Short Viva Guide

1. **Why separate AI extraction from the business-rule engine?**  
   LLMs are non-deterministic and can make arithmetic errors or follow prompt-injected instructions inside customer messages. Restricting Gemini to JSON entity extraction—followed by strict Python schema validation and deterministic `Decimal` billing—ensures 100% reproducible prices, discounts, capacity limits, and audit trails.

2. **How does the system behave when `GEMINI_API_KEY` is missing or the API fails?**  
   `bakery/extractor.py` detects missing credentials or catches any SDK/network/validation exception and seamlessly falls back to `bakery/parser.py` (`extraction_source="deterministic"` or `"deterministic_fallback"`), so the entire application runs offline with zero failures.

3. **How do you prevent double-counting on modifications, duplicates, and batch re-imports?**  
   - **Batch re-imports:** `merge_messages` computes a SHA-256 `Message.fingerprint()` over `(received_date, received_time, customer, normalized_text)` and skips already-ingested lines.
   - **Duplicate customer messages at different timestamps:** `BakeryEngine._find_duplicate_order` flags identical `(customer, items, requested_date, fulfilment, address)` as `DUPLICATE` (like Divya's 15:00 message), retaining it in the audit log while keeping only one order.
   - **Modifications:** `MODIFY_ORDER` replaces the matched product quantity in place (Rohit's cupcakes `6 → 12`, not `18`).

4. **Why did Thursday initially show 4.5 kg before Anjali cancelled, and how is it handled?**  
   Anjali (`1 kg`), Kavya (`2 kg`), and Imran (`1.5 kg`) total `4.5 kg` at `11:45`. When Anjali cancels at `13:05`, `_recalculate_daily_capacities()` recomputes Thursday's cake demand chronologically, bringing confirmed cake weight to `3.5 kg` (`<= 4.0 kg`) so Imran becomes `Accepted` automatically.

5. **How are unverified payments and unverified 24-hour notices represented?**  
   WhatsApp payment messages (`Paid 1000 advance on GPay`) are recorded as `verification_status="Customer-Reported"` and distinguished from bank-verified payments in **Bills & Dues**. Next-day orders without an exact `HH:MM` clock time (`Kavya`, `Imran`) are flagged `notice_verified=False` (`Provisional — Confirm Time`).
