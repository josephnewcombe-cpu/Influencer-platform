"""Application settings, read from environment variables (prefix CTP_)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CTP_", env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5432/ctp"

    # Symmetric key for encrypting Instagram tokens at rest. Hosted, it lives in Secret Manager.
    token_encryption_key: str = ""

    # Sign-in. Sessions are a signed, HttpOnly cookie; creators sign in by emailed link or Instagram.
    session_secret: str = "dev-only-change-me"
    session_days: int = 30
    # "open": anyone with an email can join. "invite": only emails a reviewer has invited.
    signup: str = "open"
    # Comma-separated emails allowed into the verdict review console.
    reviewer_emails: str = ""
    # "console" logs the sign-in link (dev). "smtp" sends it through any SMTP provider.
    mail_mode: str = "console"
    mail_from: str = "Creator testing <no-reply@localhost>"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    # "Sign in with Google". Off unless a client id is set. The redirect URI is
    # {public_base_url}/auth/google/callback and must be listed on the Google OAuth client.
    google_client_id: str = ""
    google_client_secret: str = ""

    # Integrations. "fake" runs everything offline; "live" needs Meta / Gemini credentials.
    instagram_mode: str = "fake"
    model_mode: str = "fake"
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_redirect_uri: str = "http://localhost:8000/auth/meta/callback"
    meta_graph_version: str = "v24.0"
    # Set to a Facebook Login for Business configuration id to use Meta's Unified Login, where the
    # creator shares their Instagram account directly and no Facebook Page is needed.
    meta_login_config_id: str = ""
    gemini_api_key: str = ""
    # An alias that tracks Google's current fast multimodal model; pin a version for the pilot.
    gemini_model: str = "gemini-flash-latest"
    # JSON overrides for app.domain.verdict.Thresholds, e.g. {"min_reach": 200}
    verdict_thresholds: dict = {}

    # "local" keeps media on disk (dev). "gcs" uses a private Cloud Storage bucket.
    storage: str = "local"
    gcs_bucket: str = ""
    media_root: str = "/tmp/ctp-media"
    media_signing_secret: str = "dev-only-change-me"
    # Instagram fetches video_url from here at publish time, so it must be publicly reachable.
    public_base_url: str = "http://localhost:8000"
    # "queue" defers background jobs to the worker; "off" skips them (tests call services directly).
    jobs: str = "queue"
    # Hosted, the worker is a separate service that wakes on demand: the web app pokes this URL
    # after queueing a job so renders start at once instead of on the next scheduled tick.
    worker_url: str = ""
    # Optional shared secret for scripted access to the review console. Reviewers normally sign in.
    admin_token: str = ""

    # Publishing policy (see the API findings doc).
    planned_daily_post_limit: int = 50
    trial_min_followers: int = 200
    # Verdicts reach the creator as soon as the 72-hour numbers are in. Turn off to hold each
    # one for a reviewer to release by hand.
    verdict_auto_release: bool = True

    @property
    def is_prod(self) -> bool:
        return self.env == "prod"

    @property
    def reviewers(self) -> set[str]:
        return {e.strip().lower() for e in self.reviewer_emails.split(",") if e.strip()}

    def production_problems(self) -> list[str]:
        """Settings that must not be left at their development defaults when hosted."""
        problems = []
        if self.session_secret.startswith("dev-only") or len(self.session_secret) < 32:
            problems.append("CTP_SESSION_SECRET must be a long random value")
        if self.media_signing_secret.startswith("dev-only") and self.storage == "local":
            problems.append("CTP_MEDIA_SIGNING_SECRET must be set")
        if not self.token_encryption_key:
            problems.append("CTP_TOKEN_ENCRYPTION_KEY must be set")
        if not self.public_base_url.startswith("https://"):
            problems.append("CTP_PUBLIC_BASE_URL must be the https address of the app")
        if self.mail_mode == "console":
            problems.append("CTP_MAIL_MODE=console would never deliver sign-in links")
        if self.storage == "gcs" and not self.gcs_bucket:
            problems.append("CTP_GCS_BUCKET must be set")
        return problems


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.is_prod and (problems := settings.production_problems()):
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    return settings
