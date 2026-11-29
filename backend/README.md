# EURECAA backend

FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL. API docs: Swagger at `/docs`, OpenAPI at `/openapi.json` (91 operations under `/api/v1`).

## Local setup
```bash
createdb eurecaa && createdb eurecaa_test          # PostgreSQL 14+
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                               # set DATABASE_URL, SECRET_KEY (>=32 random chars)
alembic upgrade head
python -m scripts.create_admin                     # uses ADMIN_EMAIL / ADMIN_PASSWORD
uvicorn app.main:app --reload                      # http://127.0.0.1:8000/docs
pytest -q --cov=app                                # uses DB eurecaa_test, schema built via Alembic
```
Frontend: `cd EURECAA_Complete_MVP/eurecaa-complete/frontend && npm i && npm run dev` (Vite proxies `/api` to :8000). For a separately hosted API set `VITE_API_URL=https://your-api` at build time.

## Configuration
All settings are in `.env.example` with comments. Production (`ENVIRONMENT=production`) refuses to start with mock payments, a weak `SECRET_KEY` or `DEV_EXPOSE_OTP=true`. Never commit `.env`.

## Deploy on Render
`render.yaml` (repo root) defines the Docker web service, Postgres and a persistent disk at `/data` for private verification documents. Fill the `sync: false` variables in the dashboard. Migrations run on container start. Set the Razorpay webhook URL to `/api/v1/payments/webhook/razorpay` and use the same secret as `RAZORPAY_WEBHOOK_SECRET`.
Run `python -m scripts.create_admin` once from the Render shell.

## Notes
- Money is split only in `app/services/commission.py`; rules are in the `commission_configs` table and snapshotted per payment.
- See `../docs/ASSUMPTIONS.md` and `../docs/TESTING_REPORT.md`.
