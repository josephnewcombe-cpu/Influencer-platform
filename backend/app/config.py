"""Application settings, read from environment variables (prefix CTP_)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CTP_", env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5432/ctp"

    # Symmetric key for encrypting Instagram tokens at rest in dev/test.
    # In production this is replaced by Cloud KMS (see app/integrations/crypto.py).
    token_encryption_key: str = ""

    # Integrations. "fake" runs everything offline; "live" needs Meta / Gemini credentials.
    instagram_mode: str = "fake"
    model_mode: str = "fake"
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_redirect_uri: str = "http://localhost:8000/auth/meta/callback"
    meta_graph_version: str = "v24.0"
    gemini_api_key: str = ""
    # An alias that tracks Google's current fast multimodal model; pin a version for the pilot.
    gemini_model: str = "gemini-flash-latest"
    # JSON overrides for app.domain.verdict.Thresholds, e.g. {"min_reach": 200}
    verdict_thresholds: dict = {}

    media_root: str = "/tmp/ctp-media"
    media_signing_secret: str = "dev-only-change-me"
    # Instagram fetches video_url from here at publish time, so it must be publicly reachable.
    public_base_url: str = "http://localhost:8000"
    # "queue" defers background jobs to the worker; "off" skips them (tests call services directly).
    jobs: str = "queue"
    # Shared secret for the verdict review console until team sign-in exists.
    admin_token: str = ""

    # Publishing policy (see the API findings doc).
    planned_daily_post_limit: int = 50
    trial_min_followers: int = 200


@lru_cache
def get_settings() -> Settings:
    return Settings()
