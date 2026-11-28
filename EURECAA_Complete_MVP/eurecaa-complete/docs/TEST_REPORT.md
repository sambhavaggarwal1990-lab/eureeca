# EURECAA Backend Test Report

Date: 28 November 2026

## Automated checks

- Python compilation: passed (`python -m compileall -q backend/app backend/tests`).
- Pytest: **9 passed**.
- FastAPI OpenAPI generation: passed; 65 route paths registered.
- Alembic migration chain: passed against a temporary SQLite database (`0001_initial_schema` → `0002_complete_backend`).

## Covered scenarios

- Signup, development OTP verification, and JWT logout revocation.
- Teacher application, administrator approval, class publishing, student booking and mock payment completion.
- Commission calculation at ₹1,000 and above ₹1,000.
- Manual verification document upload and access denial for non-admin download.
- Production-mode pending user is blocked from protected features but can upload a verification document.
- Contact form persistence.
- Invalid Razorpay webhook signature rejection.

## Not yet externally verified

- A live PostgreSQL server was not available in this workspace; the migration chain was exercised with SQLite. Configure and test against the provisioned Render PostgreSQL database before launch.
- Frontend dependencies could not be installed within the available package-install time; `npm run build` therefore could not be completed here. Run `npm ci && npm run build` in the project directory before deployment.
- Razorpay success/webhook flow requires a real merchant account, secrets and dashboard webhook configuration. Only invalid-signature rejection and local mock payment were tested.
- SMTP delivery requires provider credentials. Development OTP fallback was tested.
- Actual teacher bank payouts and provider-generated video meetings remain dependent on selecting and configuring external providers.
