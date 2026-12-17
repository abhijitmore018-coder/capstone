# Meera's Bakery OS – AI-Powered Solopreneur OS

> **From WhatsApp messages to tomorrow's business plan**

A deterministic operations dashboard and WhatsApp order-processing engine for **Meera's Home Bakery (Bengaluru)**. It converts informal WhatsApp messages into structured orders, exact INR bills, daily baking capacity plans, customer reply drafts, and an auditable event log.

## Key Features

- **7-Page Bakery SaaS Dashboard (`app.py`)**
  - **Overview:** KPI cards (`Active Planned Orders`, `Booked Revenue`, `Reported Payments`, `Outstanding Dues`, `Pending Replies`), Tomorrow's Baking Plan card, and Action-Required Notifications.
  - **Orders:** Real-time search + Customer/Date/Status filters, explicit `24h Notice` badge (`24h Verified` vs `Provisional (Confirm Time)`), and an Unresolved Requests table (`Farhan` clarification, `Sneha` inquiry).
  - **Bills & Dues:** Customer-wise breakdown distinguishing `Verified Paid` from `Customer-Reported Paid`, individual invoice cards, and CSV download.
  - **Baking Plan:** Daily cake capacity progress bars (Green / Amber / Red), conflict breakdown with non-binding alternative date suggestions, and total production metrics.
  - **Customer Replies:** Copy-friendly draft replies with Priority and persistent `Pending` / `Handled` status.
  - **Add Messages:** Preview → Manual Correction → Commit workflow with batch received date selection and idempotent duplicate prevention.
  - **Message History:** Complete audit trail + Before-and-After comparison table for newly added batches.
- **Hybrid WhatsApp Extraction (`bakery/extractor.py` & `bakery/parser.py`)**
  - Optional **Gemini AI** (`google-genai`, `GEMINI_API_KEY`, `GEMINI_MODEL`) with strict schema validation.
  - Automatic fallback to the **Local Deterministic Parser** when no API key is set or if an API call fails.
- **Deterministic Business Rules (`bakery/config.py`, `bakery/engine.py`, `bakery/billing.py`)**
  - `Decimal` paise-precision arithmetic, case-insensitive 10% repeat discount (`Anjali`, `Farhan`, `Kavya`), Rs 80 delivery waived at `>= Rs 1,500` after discount, free pickup, cheapest cupcake box pricing (`6 @ Rs 270` + `singles @ Rs 50`), 24h notice validation, 0.5 kg cake steps, and 4 kg/day cake capacity.

## Project Structure

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full architecture diagram and module table.

## Exact Installation & Execution Commands

### 1. Install Dependencies

```powershell
pip install -r requirements.txt
```

### 2. Optional: Enable Gemini AI Extraction

Copy `.env.example` to `.env` and configure `GEMINI_API_KEY` and `GEMINI_MODEL` (the app runs completely offline without this):

```env
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-3.5-flash-lite
```

### 3. Run All Automated Tests (Unit, Integration & Streamlit AppTest)

```powershell
python -m pytest -v
```

### 4. Launch the Streamlit Dashboard

```powershell
python -m streamlit run app.py
```

Open `http://localhost:8501` in your browser.
