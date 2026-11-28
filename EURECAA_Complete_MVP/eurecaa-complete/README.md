# EURECAA — runnable peer-to-peer learning MVP
# EURECAA — React + FastAPI + PostgreSQL

Based on the supplied EURECAA pitch deck, landing page, and clickable prototype. This implementation is a standalone full-stack MVP with persistent SQLite storage, a responsive frontend, password-based login, student/teacher/both roles, admin approval, a searchable class catalog, teacher publishing, enrollment, ratings, and a student/teacher dashboard.
EURECAA connects college students with verified teachers, professors and faculty for practical online learning. This repository retains the supplied React + Vite UI and adds a FastAPI backend with PostgreSQL persistence.

## Start (Python 3.10+, no pip dependencies)
## Repository layout

```bash
python server.py
- `frontend/` — original React + Vite application; existing pages and styles are retained.
- `backend/app/main.py` — compatibility API and shared SQLAlchemy models/security.
- `backend/app/complete.py` — verification, teacher profiles, private documents, class schedules, payment gateway, payouts, notifications, admin and support APIs.
- `backend/alembic/` — database migrations.
- `backend/tests/` — isolated automated API and workflow tests.
- `render.yaml` — Render Blueprint for API, PostgreSQL and private upload disk.
- `server.py` and `eurecaa.sqlite3` — legacy SQLite MVP retained for reference/migration only; not used in production.

## Run locally (Windows PowerShell)

1. Install PostgreSQL and create a database/user named `eurecaa`.
2. Configure the backend:

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

3. Set `DATABASE_URL` in `backend/.env`, then run:

```powershell
alembic upgrade head
python create_admin.py your-email@gmail.com
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

4. In a second terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Frontend: `http://localhost:5173` · API: `http://localhost:8000` · Swagger: `http://localhost:8000/docs`.

## Feature-to-API mapping

| Workflow | API |
|---|---|
| Signup / login / logout | `POST /api/signup`, `/api/login`, `/api/logout` |
| OTP send / verify | `POST /api/v1/auth/send-otp`, `/api/v1/auth/verify-otp` |
| Manual student verification | `POST /api/v1/verification/documents`; admin list/download/decision under `/api/v1/admin/verification/documents` |
| Teacher application / decision | `POST /api/v1/teachers/apply`; admin `/api/v1/admin/teacher-applications` and decision route; legacy approval route retained |
| Profiles / teacher profile | `/api/v1/profiles/me`, `/api/v1/teachers/{user_id}` |
| Class discovery / detail / CRUD | `GET /api/classes`, `/api/v1/classes`, `/api/v1/classes/{id}`; teacher update/cancel routes |
| Class schedule / meeting access | `POST /api/v1/classes/{id}/sessions`, `GET /api/v1/sessions/{id}`, attendance route |
| Enroll / booking history / cancel | `POST /api/enroll`, `GET /api/v1/bookings`, `POST /api/v1/bookings/{id}/cancel` |
| Payments / webhooks | `/api/v1/payments/orders`, mock completion, Razorpay verify + webhook |
| Student / teacher dashboards | legacy `/api/dashboard`; richer `/api/v1/dashboard/student` and `/api/v1/dashboard/teacher` |
| Notifications | `/api/v1/notifications`, mark one/read all |
| Reviews | legacy `/api/reviews`; completed-class/attendance-aware `/api/v1/reviews` |
| Contact / interest | `POST /api/v1/contact`, `POST /api/v1/interest` |
| Admin analytics / finance / support | `/api/v1/admin/overview/full`, payments, payouts, commission rules, contacts, support issues, users and categories |

## Security and operations

- Passwords use Argon2; JWTs have expiry and logout revocation.
- Production protected routes require approved college verification. Pending users can upload a fee slip/ID using a short-lived authenticated session.
- Documents are validated and stored outside public static paths. Admin download is protected. Set a private persistent storage disk or object-storage adapter before horizontal scaling.
- Authentication/OTP throttling is process-local. Add shared Redis/edge rate limiting before multiple instances.
- Configure exact CORS origins, strong secrets, HTTPS, daily Postgres backups and a private upload disk.

## Email and student verification

Configure SMTP variables in `.env`. In development without SMTP, the OTP is returned in the signup/send-OTP response as `development_otp`. This is never returned in production. Users with non-college email can upload a college fee slip or ID card; an admin approves/rejects the document. `DELETE_VERIFIED_DOCUMENTS=true` deletes the private file after approval, but the retention policy must be confirmed before enabling it.

## Payments and financial rules

- Default commission: 23% on amounts up to ₹1,000; 27% above ₹1,000.
- Tax allocation: 3%. **The SRS does not specify whether this applies to gross transaction or platform commission.** Default is gross and is configurable using `TAX_ALLOCATION_BASE`; confirm with finance before live payments. Admin can also manage a persisted commission rule.
- `PAYMENT_PROVIDER=mock` simulates pending/success/failure in development and never moves money.
- For live Razorpay set `PAYMENT_PROVIDER=razorpay`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`; configure webhook endpoint `/api/v1/payments/razorpay/webhook`. The backend verifies signatures server-side and handles duplicate webhook IDs idempotently.
- Teacher payout ledger and admin status tracking are implemented. Actual bank transfers are not performed by this application until a payout provider/rail is selected and configured.

## Video sessions and reminders

The SRS does not select a video provider. Teachers can store HTTPS meeting URLs on scheduled sessions; the API reveals them only to the teacher, admin or confirmed enrolled students. A provider-specific meeting-creation adapter can be added after selection. Configure a Render Cron job to POST `/api/v1/admin/sessions/send-reminders` with `X-Cron-Secret` every 10 minutes. It sends in-app reminders and SMTP email when configured and marks ended sessions completed.

## Render deployment

The Blueprint provisions a paid Render Postgres instance, API service and private disk. Review the estimated plan costs before deploying. Set `CORS_ORIGINS`, SMTP values, and Razorpay variables in Render. `PAYMENT_PROVIDER` is intentionally `sync: false` so you choose it. Keep `ALLOW_DEMO_CHECKOUT=false` in production. Apply migrations through the configured pre-deploy command.

## Tests

```powershell
cd backend
pytest -q
```

The suite currently covers OTP verification, JWT logout revocation, teacher approval, class publishing, booking, mock payment, commission threshold, private document upload, contact persistence and invalid payment signatures. Tests use an isolated in-memory SQLite database; production must use PostgreSQL.

## Remaining provider / policy decisions before launch

1. SMTP provider credentials and sending-domain verification.
2. Razorpay account, keys, webhook configuration and live test payment.
3. Finance approval of the 3% tax base and applicable tax/accounting treatment.
4. Teacher payout rail and payout reconciliation process.
5. Video meeting provider for automatic meeting creation.
6. College-email domain allowlist and document retention policy.
7. Shared rate limiter and production object storage if running multiple instances.

These are external credentials/business decisions; no fake credentials or fake payment/meeting outcomes are included.
