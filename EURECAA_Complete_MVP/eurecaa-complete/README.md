# EURECAA — runnable peer-to-peer learning MVP

Based on the supplied EURECAA pitch deck, landing page, and clickable prototype. This implementation is a standalone full-stack MVP with persistent SQLite storage, a responsive frontend, password-based login, student/teacher/both roles, admin approval, a searchable class catalog, teacher publishing, enrollment, ratings, and a student/teacher dashboard.

## Start (Python 3.10+, no pip dependencies)

```bash
python server.py
```

Open http://localhost:8000. On Windows you may use `py server.py`.

## Create the first administrator

1. Sign up normally with a college email.
2. Stop the server and run the following in the project folder (replace the email):

```bash
python make_admin.py admin@college.ac.in
```

3. Restart the server and sign in. The admin can approve teacher requests in Dashboard. This command intentionally requires server-side access.

## Important boundaries

- **Demo checkout only.** Enrollment is recorded as `payment_status=demo`; no payment is charged or transferred. Add a compliant payment gateway, server-side webhook verification, refunds, payouts, and transaction ledger before taking real money.
- Faculty approval is an **admin decision**, not automated faculty-email proof. Add verified institutional identity, OTP/email verification and signed faculty approvals before production.
- Google Meet and Calendar are **user-provided links**, not OAuth integrations.
- The recommendation engine and chatbot from the pitch are not yet live AI integrations.
- Session tokens are kept in server memory and expire on server restart. Production requires durable expiring sessions, HTTPS, CSRF/rate limits, audit logs, backups, secure secret management, and database concurrency hardening.
- SQLite is appropriate for a local MVP, not high-volume payments or production seat reservation under concurrent traffic.

## Project files

- `server.py`: HTTP API, authentication, SQLite schema and permissions.
- `index.html`: responsive single-page application.
- `make_admin.py`: first-admin bootstrap tool.
- `references/`: original user-provided reference files.
