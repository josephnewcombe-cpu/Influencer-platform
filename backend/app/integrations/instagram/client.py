"""Instagram access through Meta's official API.

New apps must use Meta's Unified Login (Instagram Login closed to new apps in late October
2026), which runs on graph.facebook.com with the instagram_basic, instagram_content_publish,
instagram_manage_insights and instagram_manage_comments permissions.

Everything the rest of the system needs goes through the InstagramClient protocol, so the
loop runs end to end on FakeInstagramClient until Meta credentials exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol


class InstagramError(Exception):
    code = "instagram_error"

    def __init__(self, message: str, *, raw: dict | None = None):
        super().__init__(message)
        self.raw = raw or {}

    @property
    def meta(self) -> dict:
        """Meta's own error code, subcode, type and trace id, for the logs and for Meta support."""
        err = self.raw.get("error", {}) if isinstance(self.raw, dict) else {}
        err = err if isinstance(err, dict) else {}
        return {k: err.get(k) for k in ("code", "error_subcode", "type", "fbtrace_id") if err.get(k) is not None}


class NoInstagramAccount(InstagramError):
    """The Facebook login worked, but no Page it can see has an Instagram professional account."""


class TokenExpired(InstagramError):
    code = "token_expired"


class RateLimited(InstagramError):
    code = "rate_limited"


class ApiAccessBlocked(InstagramError):
    """'API access blocked.': Meta refuses every call for this account (or this app) until something
    is fixed on Meta's side. Retrying does not help, so the account is paused and backed off."""

    code = "api_access_blocked"


class AccountPaused(ApiAccessBlocked):
    """Raised by us, without calling Meta, while a blocked account waits out its back-off."""

    code = "account_paused"


class TrialFollowerRequirement(InstagramError):
    """'The instagram account does not meet the trial reel follower requirement...'"""

    code = "trial_follower_requirement"


class TrialCapReached(InstagramError):
    """'You reached maximum number of trial reels that is allowed to be published...'

    Can block trials for more than 24 hours while ordinary reels still publish.
    """

    code = "trial_cap_reached"


@dataclass
class AccountInfo:
    ig_user_id: str
    username: str
    followers_count: int
    # Meta's app-scoped user id, when it differs from the Instagram account id.
    meta_user_id: str | None = None


@dataclass
class MediaItem:
    ig_media_id: str
    caption: str
    published_at: datetime
    permalink: str | None = None
    media_url: str | None = None
    thumbnail_url: str | None = None
    is_reel: bool = True
    # False for a reel kept off the profile grid. Instagram has no trial flag; a trial reel is
    # one of these, so it is how we recognise trials posted outside this app. None when unknown.
    shared_to_feed: bool | None = None


@dataclass
class InsightValues:
    views: int | None = None
    reach: int | None = None
    likes: int | None = None
    comments: int | None = None
    saves: int | None = None
    shares: int | None = None
    total_interactions: int | None = None
    avg_watch_time_ms: int | None = None
    total_watch_time_ms: int | None = None
    skip_rate: float | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class ContainerStatus:
    status_code: str  # IN_PROGRESS, FINISHED, ERROR, EXPIRED, PUBLISHED
    message: str | None = None


@dataclass
class PublishingQuota:
    used: int
    limit: int

    @property
    def remaining(self) -> int:
        return max(self.limit - self.used, 0)


class InstagramClient(Protocol):
    def login_url(self, state: str) -> str: ...
    def exchange_code(self, code: str) -> tuple[str, datetime]: ...
    def refresh_token(self, token: str) -> tuple[str, datetime]: ...
    def account(self, token: str) -> AccountInfo: ...
    def list_reels(self, token: str, ig_user_id: str, limit: int = 50) -> list[MediaItem]: ...
    def insights(self, token: str, ig_media_id: str) -> InsightValues: ...
    def comments(
        self, token: str, ig_media_id: str, exclude_username: str | None = None
    ) -> list[tuple[str, str, datetime]]: ...
    def followers(self, token: str, ig_user_id: str) -> int: ...
    def follower_gains(self, token: str, ig_user_id: str, days: int = 30) -> list[tuple[date, int]]: ...
    def audience(self, token: str, ig_user_id: str) -> dict: ...
    def publishing_quota(self, token: str, ig_user_id: str) -> PublishingQuota: ...
    def create_reel_container(
        self, token: str, ig_user_id: str, *, video_url: str, caption: str, trial: bool
    ) -> str: ...
    def container_status(self, token: str, container_id: str) -> ContainerStatus: ...
    def publish(self, token: str, ig_user_id: str, container_id: str) -> str: ...


def get_instagram_client() -> InstagramClient:
    from app.config import get_settings

    s = get_settings()
    if s.instagram_mode == "fake":
        from app.integrations.instagram.fake import FakeInstagramClient

        return FakeInstagramClient.shared()
    from app.integrations.instagram.graph import GraphInstagramClient

    return GraphInstagramClient(s)
