"""Environment-driven configuration. Every business rule that the SRS leaves
ambiguous is exposed here (or in the DB-backed commission config) instead of
being hard-coded."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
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

    # --- uploads / file storage ------------------------------------------
    # local: files live in UPLOAD_DIR (ephemeral on Render's free plan: lost on every restart/deploy).
    # s3:    any S3-compatible bucket. Used with Supabase Storage (free plan, no credit card):
    #        S3_ENDPOINT_URL=https://<project-ref>.storage.supabase.co/storage/v1/s3
    STORAGE_BACKEND: str = "local"  # local | s3
    UPLOAD_DIR: str = str(BACKEND_DIR / "storage")  # PRIVATE: never served statically (local backend only)
    S3_ENDPOINT_URL: str | None = None
    S3_REGION: str = "us-east-1"  # Supabase: the region shown on its S3 Connection page
    S3_BUCKET: str | None = None  # keep the bucket PRIVATE; the API streams files itself
    S3_ACCESS_KEY_ID: str | None = None
    S3_SECRET_ACCESS_KEY: str | None = None
    MAX_UPLOAD_MB: int = 5
    CLASS_MEDIA_MAX_MB: int = 3  # per image / PDF attached to a class description
    MAX_CLASS_MEDIA: int = Field(default=5, ge=0, le=10)  # files per class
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
    # Product rules. The Field() bounds make them strict: an environment variable may tighten
    # a limit but can never loosen it (the app refuses to start instead).
    MIN_CLASS_PRICE_INR: int = Field(default=59, ge=59)  # minimum class price: Rs 59
    MAX_CLASS_PRICE_INR: int = 199
    MAX_CLASS_CAPACITY: int = Field(default=10, ge=1, le=10)  # available seats: 1..10
    MAX_CLASS_SESSIONS: int = Field(default=10, ge=1, le=10)  # number of sessions: 1..10
    DEFAULT_CLASS_DURATION_MINUTES: int = 60
    REVIEW_REQUIRES_ATTENDANCE: bool = False

    # --- video -----------------------------------------------------------
    # manual: teachers paste their own (free) Google Meet link; a link is required to publish a class.
    # mock:   fake `.invalid` placeholder links, for local development and tests only.
    VIDEO_PROVIDER: str = "manual"  # manual | mock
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

    @property
    def meeting_link_required(self) -> bool:
        """True when teachers must supply a real meeting link to publish (no placeholder links)."""
        return self.VIDEO_PROVIDER.lower() == "manual"

    def validate_storage(self) -> None:
        """Fail fast (in every environment) when file storage is mis-configured."""
        backend = self.STORAGE_BACKEND.lower()
        if backend not in ("local", "s3"):
            raise RuntimeError(f"STORAGE_BACKEND must be 'local' or 's3', got '{self.STORAGE_BACKEND}'")
        if backend == "s3":
            missing = [n for n in ("S3_ENDPOINT_URL", "S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")
                       if not getattr(self, n)]
            if missing:
                raise RuntimeError("STORAGE_BACKEND=s3 needs these settings: " + ", ".join(missing))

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
