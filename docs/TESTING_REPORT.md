# Testing report
- Backend: **123 tests pass**, 91% line coverage (`pytest --cov=app`), real PostgreSQL, schema via Alembic; `alembic check` shows no drift.
- Covered: auth/OTP/lockout/sessions, verification and documents, teacher approval, class CRUD/search, booking, payments, webhook signatures and duplicates, concurrent overbooking and duplicate-booking tests, commission maths, refunds, payouts, reminders, reviews, admin, RBAC.
- Frontend: production build passes; Playwright e2e (`frontend/e2e/run.mjs`) runs 35 checks including register, OTP, teacher flow, booking with mock payment, dashboards; no horizontal overflow at 390px.
## Not verified
Razorpay against the live API; SMTP delivery; hold expiry and "pending" UI; OTP resend, non-college document upload, reviews, profile edit, teacher edit/cancel/reschedule, and admin mutation flows in the browser (most have backend tests); scheduler job coverage 69%; load/performance; multi-instance behaviour.
