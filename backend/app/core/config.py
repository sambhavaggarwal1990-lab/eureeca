"""Environment-driven configuration. Every business rule that the SRS leaves
ambiguous is exposed here (or in the DB-backed commission config) instead of
being hard-coded."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- general ---------------------------------------------------------
    ENVIRONMENT: str = "development"  # development | test | production
    APP_NAME: str = "EURECAA API"
    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    TRUST_PROXY_HEADERS: bool = False  # true behind Render's load balancer

    # --- database --------------------------------------------------------
    DATABASE_URL: str = "postgresql+psycopg://eurecaa:eurecaa@localhost:5432/eurecaa"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # --- auth ------------------------------------------------------------
    SECRET_KEY: str = "dev-insecure-secret-change-me-dev-insecure-secret"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720  # absolute lifetime
    SESSION_IDLE_TIMEOUT_MINUTES: int = 60  # SRS 3.1: expire after inactivity
    PASSWORD_MIN_LENGTH: int = 8
    LOGIN_MAX_FAILURES: int = 5
    LOGIN_LOCKOUT_MINUTES: int = 15
    OTP_LENGTH: int = 6
    OTP_TTL_MINUTES: int = 10
    OTP_MAX_ATTEMPTS: int = 5
    OTP_RESEND_COOLDOWN_SECONDS: int = 30
    DEV_EXPOSE_OTP: bool = False  # returns the OTP in the API response (dev only)
    # Domain suffixes treated as "college email" (SRS 3.1). Regex on the domain.
    COLLEGE_EMAIL_DOMAIN_REGEX: str = r"(\.edu(\.[a-z]{2})?|\.ac\.[a-z]{2})$"

    # --- bootstrap admin (created at start-up if both are set) ------------
    ADMIN_EMAIL: str | None = None
    ADMIN_PASSWORD: str | None = None
    ADMIN_NAME: str = "EURECAA Admin"

    # --- rate limiting ---------------------------------------------------
    RATE_LIMIT_ENABLED: bool = True
    AUTH_RATE_LIMIT_PER_MINUTE: int = 10
    PUBLIC_FORM_RATE_LIMIT_PER_MINUTE: int = 5
    GLOBAL_RATE_LIMIT_PER_MINUTE: int = 300

    # --- uploads ---------------------------------------------------------
    UPLOAD_DIR: str = str(BACKEND_DIR / "storage")  # PRIVATE: never served statically
    MAX_UPLOAD_MB: int = 5
    # SRS 7.4: "Fee slips and ID cards are deleted once verification is complete
    # (to be confirmed)". Configurable until the policy is confirmed.
    DELETE_DOCS_AFTER_VERIFICATION: bool = True

    # --- email / sms -----------------------------------------------------
    EMAIL_PROVIDER: str = "console"  # console | smtp
    EMAIL_FROM: str = "EURECAA <no-reply@eurecaa.example>"
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_USE_TLS: bool = True
    SMS_PROVIDER: str = "none"  # none | console  (real provider = future work)

    # --- payments --------------------------------------------------------
    PAYMENT_PROVIDER: str = "mock"  # mock | razorpay
    ALLOW_MOCK_PAYMENTS_IN_PRODUCTION: bool = False
    RAZORPAY_KEY_ID: str | None = None
    RAZORPAY_KEY_SECRET: str | None = None
    RAZORPAY_WEBHOOK_SECRET: str | None = None
    CURRENCY: str = "INR"
    # Defaults used to seed the DB-backed commission config (SRS 2.5 / FR-06)
    COMMISSION_THRESHOLD_INR: int = 1000
    COMMISSION_RATE_LOW_PERCENT: str = "23"
    COMMISSION_RATE_HIGH_PERCENT: str = "27"
    TAX_RATE_PERCENT: str = "3"
    # ASSUMPTIONS awaiting sign-off (see docs/ASSUMPTIONS.md):
    #   gross      -> 3% of the gross transaction  (literal reading of the SRS)
    #   commission -> 3% of the platform commission
    TAX_BASIS: str = "gross"
    TAX_DEDUCTED_FROM_TEACHER: bool = True
    BOOKING_HOLD_MINUTES: int = 15
    REFUND_CUTOFF_HOURS: int = 24
    PAYOUT_HOLD_DAYS: int = 0

    # --- classes ---------------------------------------------------------
    # The existing UI/pitch deck sells classes at INR 29-199. The commission
    # service supports >INR 1,000 (27% tier); raise MAX_CLASS_PRICE_INR to use it.
    MIN_CLASS_PRICE_INR: int = 29
    MAX_CLASS_PRICE_INR: int = 199
    MAX_CLASS_CAPACITY: int = 500
    MAX_CLASS_SESSIONS: int = 12
    DEFAULT_CLASS_DURATION_MINUTES: int = 60
    REVIEW_REQUIRES_ATTENDANCE: bool = False

    # --- video -----------------------------------------------------------
    VIDEO_PROVIDER: str = "mock"  # mock (placeholder URLs) | manual-only is always allowed
    REMINDER_HOURS: str = "24,1"

    # --- background jobs -------------------------------------------------
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_INTERVAL_SECONDS: int = 30

    # ---- derived --------------------------------------------------------
    @property
    def sqlalchemy_url(self) -> str:
        url = self.DATABASE_URL
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def reminder_hours(self) -> list[int]:
        return sorted({int(h) for h in self.REMINDER_HOURS.split(",") if h.strip()})

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"

    def validate_for_runtime(self) -> None:
        """Refuse to boot in production with unsafe settings."""
        if not self.is_production:
            return
        problems = []
        if "insecure" in self.SECRET_KEY or len(self.SECRET_KEY) < 32:
            problems.append("SECRET_KEY must be a random value of 32+ characters")
        if self.PAYMENT_PROVIDER == "mock" and not self.ALLOW_MOCK_PAYMENTS_IN_PRODUCTION:
            problems.append(
                "PAYMENT_PROVIDER=mock moves no real money; set a real provider or "
                "ALLOW_MOCK_PAYMENTS_IN_PRODUCTION=true for a clearly-labelled demo"
            )
        if self.PAYMENT_PROVIDER == "razorpay" and not (
            self.RAZORPAY_KEY_ID and self.RAZORPAY_KEY_SECRET and self.RAZORPAY_WEBHOOK_SECRET
        ):
            problems.append("Razorpay credentials / webhook secret are missing")
        if self.DEV_EXPOSE_OTP:
            problems.append("DEV_EXPOSE_OTP must be false in production")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
