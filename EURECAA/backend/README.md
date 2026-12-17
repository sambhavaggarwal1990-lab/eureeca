# EURECAA Backend (FastAPI + PostgreSQL)

This backend integrates with the existing React/Vite MVP. PostgreSQL is the production database; SQLite is only used as a local test/development fallback when `DATABASE_URL` is omitted.

## Implemented workflows

- Student signup/login, Argon2 password hashes, JWT sessions with server-side logout revocation, email OTP verification.
- Student verification by private PDF/JPG/PNG upload and admin-only review/download/decision endpoints.
- Single-account student + teacher capability; teacher application, approval/rejection and audit trail.
- Class discovery, detail, teacher-owned CRUD/status, schedules, capacity checks and enrolled-student views.
- Booking history/cancellation, protected session links and teacher/student dashboards.
- Mock checkout (success/failure/pending simulation) and Razorpay order + signature-verified webhook integration; idempotent webhook events.
- Centralized commission/tax/payout calculation, transaction ledger and payout tracking.
- In-app notifications, email delivery through SMTP, reminder endpoint suitable for Render Cron.
- Persisted contact and pre-launch interest forms, categories, support issues schema, admin metrics and payment/payout views.
- Legacy `/api/*` routes retained for the supplied frontend.

## Setup (Windows PowerShell)

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Create a PostgreSQL database named `eurecaa`, set `DATABASE_URL` in `.env`, then:

```powershell
alembic upgrade head
python create_admin.py
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API docs: `http://127.0.0.1:8000/docs`.

The frontend remains on Vite (`npm install`, `npm run dev`) and proxies `/api` and `/health` to port 8000.

## Email verification

Set SMTP variables to deliver OTP by email. In `APP_ENV=development` without SMTP, `/api/signup` and `/api/v1/auth/send-otp` return `development_otp` so the flow can be tested. Production never returns the OTP. In production, unverified users cannot access protected routes. Students without college email can submit a fee slip or ID card using `POST /api/v1/verification/documents` (`multipart/form-data`, `document_type=fee_slip|id_card`); files are stored outside public static directories. Admin document endpoints are under `/api/v1/admin/verification/documents`.

## Payments

`PAYMENT_PROVIDER=mock` provides local-only simulated outcomes at `POST /api/v1/payments/mock/complete`. It does not collect or move money. For live Razorpay, set `PAYMENT_PROVIDER=razorpay`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET`; point Razorpay webhooks to `/api/v1/payments/razorpay/webhook` and forward its `X-Razorpay-Event-Id` header. The backend verifies the HMAC using the exact raw request body. Do not accept client-side success as payment proof.

Commission defaults: 23% for gross amounts up to ₹1,000, 27% above ₹1,000. Tax allocation defaults to 3% of gross (`TAX_ALLOCATION_BASE=gross`). The SRS does not clarify whether tax is applied to gross or commission; confirm with finance/tax advisor before live transactions. Values are environment-configurable.

Razorpay order creation is implemented. Actual automatic teacher bank payouts are not enabled: an administrator must reconcile the ledger and mark payout status after executing payout through an approved provider. Do not treat a ledger entry as a bank transfer.

## Sessions and reminders

Teachers create schedule rows with `POST /api/v1/classes/{class_id}/sessions`. The meeting URL must be HTTPS and is visible only to the class teacher, admin, or confirmed enrolled students. The selected video provider is not specified in the SRS, so the backend stores teacher-supplied meeting links rather than inventing meetings. Trigger `POST /api/v1/admin/sessions/send-reminders` every 10 minutes with `X-Cron-Secret: $CRON_SECRET` using Render Cron or another scheduler.

## Deployment (Render)

`render.yaml` provisions the web service and PostgreSQL. Set all secrets in Render environment settings. Keep `APP_ENV=production`, `ALLOW_DEMO_CHECKOUT=false`, `PAYMENT_PROVIDER=razorpay`, and a strong `SECRET_KEY`. Configure `CORS_ORIGINS` to the exact frontend origin. Persist private uploads on a private persistent disk or replace local storage with a private object-storage adapter before scaling to multiple instances. Run daily database backups.

## Important launch gates

- Supply real SMTP and Razorpay credentials; none are fabricated or included.
- Confirm the tax allocation base with finance.
- Configure a private persistent file store for multi-instance production.
- Complete Razorpay webhook verification in the actual dashboard and run a small end-to-end test transaction.
- Configure an actual payout rail; current payout status is an admin-controlled ledger workflow.
- Set a video provider if automatic meeting creation is required; current implementation securely stores provided HTTPS links.
- Add a shared Redis-backed rate limiter before horizontal scaling. Current auth/OTP throttling is process-local.
- Review college-email domain allowlist and retention policy with the institution.

## Tests

```bash
pytest -q
```

The test suite uses an isolated in-memory SQLite database; this is for tests only. Use PostgreSQL for deployed data.
