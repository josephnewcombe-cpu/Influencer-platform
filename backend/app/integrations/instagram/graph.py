"""Live client for the Instagram API via Unified Login (graph.facebook.com).

Written against Meta's published docs but NOT yet run against a real app: every call here
needs checking on the team's Meta app with a tester account before it is trusted. Items
flagged "VERIFY" are the ones the docs were unclear on.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlencode

import httpx

from app.config import Settings
from app.integrations.instagram.client import (
    AccountInfo,
    ApiAccessBlocked,
    ContainerStatus,
    InsightValues,
    InstagramError,
    MediaItem,
    NoInstagramAccount,
    PublishingQuota,
    RateLimited,
    TokenExpired,
    TrialCapReached,
    TrialFollowerRequirement,
)

log = logging.getLogger(__name__)

SCOPES = [
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_insights",
    "instagram_manage_comments",
    # Facebook Login reaches the Instagram account through the Facebook Page it is linked to.
    "pages_show_list",
    "pages_read_engagement",
]

# VERIFY: exact reel metric names on the current Graph version.
REEL_METRICS = [
    "views",
    "reach",
    "likes",
    "comments",
    "saved",
    "shares",
    "total_interactions",
    "ig_reels_avg_watch_time",
    "ig_reels_video_view_total_time",
]


def classify_error(payload: dict) -> InstagramError:
    err = payload.get("error", {}) if isinstance(payload, dict) else {}
    msg = " ".join(str(err.get(k, "")) for k in ("message", "error_user_msg", "error_user_title"))
    low = msg.lower()
    if "trial reel follower requirement" in low:
        return TrialFollowerRequirement(msg, raw=payload)
    if "maximum number of trial reels" in low:
        return TrialCapReached(msg, raw=payload)
    if "api access blocked" in low:
        return ApiAccessBlocked(msg, raw=payload)
    if err.get("code") == 190:
        return TokenExpired(msg, raw=payload)
    if err.get("code") in (4, 17, 32, 613) or "rate limit" in low:
        return RateLimited(msg, raw=payload)
    return InstagramError(msg or "unknown Instagram error", raw=payload)


COMMENT_CAP = 300  # per reel


class GraphInstagramClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.s = settings
        self.base = f"https://graph.facebook.com/{settings.meta_graph_version}"
        self.http = http or httpx.Client(timeout=30)

    def _call(self, method: str, path: str, token: str | None = None, **params) -> dict:
        if token:
            params["access_token"] = token
        r = self.http.request(method, f"{self.base}/{path.lstrip('/')}", params=params)
        data = r.json() if r.content else {}
        if r.status_code >= 400 or "error" in data:
            exc = classify_error(data)
            # Meta's code and subcode say why; keep them, since the message alone is often vague.
            level = logging.WARNING if isinstance(exc, ApiAccessBlocked | TokenExpired) else logging.INFO
            log.log(level, "Instagram refused %s %s (%s): %s meta=%s", method, path, exc.code, exc, exc.meta)
            raise exc
        return data

    # --- Login (VERIFY: Unified Login dialog and token exchange) ---
    def login_url(self, state: str) -> str:
        q = urlencode(
            {
                "client_id": self.s.meta_app_id,
                "redirect_uri": self.s.meta_redirect_uri,
                "state": state,
                "response_type": "code",
                # Unified Login takes its permissions from the configuration, not from a scope list.
                **(
                    {"config_id": self.s.meta_login_config_id}
                    if self.s.meta_login_config_id
                    else {"scope": ",".join(SCOPES)}
                ),
            }
        )
        return f"https://www.facebook.com/{self.s.meta_graph_version}/dialog/oauth?{q}"

    def exchange_code(self, code: str) -> tuple[str, datetime]:
        short = self._call(
            "GET",
            "oauth/access_token",
            client_id=self.s.meta_app_id,
            client_secret=self.s.meta_app_secret,
            redirect_uri=self.s.meta_redirect_uri,
            code=code,
        )
        if self.s.meta_login_config_id:
            # Unified Login hands back the business's own long-lived token; there is nothing to swap.
            return short["access_token"], self._expiry(short)
        return self.refresh_token(short["access_token"])

    @staticmethod
    def _expiry(data: dict) -> datetime:
        """When a token runs out. A token with no stated end (set to never expire) gets a far date."""
        seconds = int(data.get("expires_in") or 0)
        return datetime.now(UTC) + (timedelta(seconds=seconds) if seconds else timedelta(days=3650))

    def refresh_token(self, token: str) -> tuple[str, datetime]:
        if self.s.meta_login_config_id:
            # VERIFY: a Unified Login token that expires is renewed through Meta's system-user token
            # API, which we do not call yet. Until then keep using it; a dead token surfaces as
            # TokenExpired on the next call and the creator is asked to reconnect.
            return token, datetime.now(UTC) + timedelta(days=60)
        data = self._call(
            "GET",
            "oauth/access_token",
            grant_type="fb_exchange_token",
            client_id=self.s.meta_app_id,
            client_secret=self.s.meta_app_secret,
            fb_exchange_token=token,
        )
        expires = datetime.now(UTC) + timedelta(seconds=int(data.get("expires_in", 60 * 24 * 3600)))
        return data["access_token"], expires

    # --- Reads ---
    def account(self, token: str) -> AccountInfo:
        # A Facebook Login token belongs to the Facebook user; the Instagram professional account
        # hangs off a Page they manage (Meta: "Instagram API with Facebook Login", get started).
        me = self._call("GET", "me", token, fields="id")
        # Unified Login: the creator picks the Instagram account to share, with no Page involved.
        try:
            shared = self._call("GET", "me/assigned_instagram_accounts", token, fields="id,username").get("data", [])
        except InstagramError:
            shared = []  # a Facebook Login token has no such list
        if shared and shared[0].get("id"):
            ig_id = shared[0]["id"]
            more = self._call("GET", ig_id, token, fields="username,followers_count")
            return AccountInfo(
                ig_id,
                more.get("username") or shared[0].get("username", ""),
                int(more.get("followers_count", 0)),
                me.get("id"),
            )
        if self.s.meta_login_config_id:
            err = NoInstagramAccount("No Instagram account was shared with this app.")
            err.pages = None
            raise err
        pages = self._call(
            "GET", "me/accounts", token, fields="instagram_business_account{id,username,followers_count}", limit=100
        )
        for page in pages.get("data", []):
            ig = page.get("instagram_business_account")
            if ig and ig.get("id"):
                # VERIFY: which id Meta's data-deletion callback sends for this login. Callbacks are
                # matched against both the stored meta_user_id (Facebook user) and the Instagram id.
                return AccountInfo(ig["id"], ig.get("username", ""), int(ig.get("followers_count", 0)), me.get("id"))
        n = len(pages.get("data", []))
        err = NoInstagramAccount(
            "No Instagram professional account is linked to a Facebook Page you manage."
            if n
            else "No Facebook Page was shared with this app."
        )
        err.pages = n
        raise err

    def followers(self, token: str, ig_user_id: str) -> int:
        """The account's follower total right now, read from the account itself. account() is no
        good for this: it returns whichever account the login lists first, which need not be this one."""
        data = self._call("GET", ig_user_id, token, fields="followers_count")
        if data.get("followers_count") is None:
            raise InstagramError(f"no follower total for {ig_user_id}", raw=data)
        return int(data["followers_count"])

    def list_reels(self, token: str, ig_user_id: str, limit: int = 50) -> list[MediaItem]:
        out: list[MediaItem] = []
        fields = "id,caption,media_product_type,is_shared_to_feed,permalink,timestamp,media_url,thumbnail_url"
        params = {"fields": fields, "limit": 50}
        path = f"{ig_user_id}/media"
        while path and len(out) < limit:
            data = self._call("GET", path, token, **params)
            for m in data.get("data", []):
                if m.get("media_product_type") != "REELS":
                    continue
                out.append(
                    MediaItem(
                        m["id"],
                        m.get("caption", ""),
                        datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")),
                        m.get("permalink"),
                        m.get("media_url"),
                        m.get("thumbnail_url"),
                        shared_to_feed=m.get("is_shared_to_feed"),
                    )
                )
            after = data.get("paging", {}).get("cursors", {}).get("after")
            if not data.get("paging", {}).get("next") or not after:
                break
            params["after"] = after
        return out[:limit]

    def insights(self, token: str, ig_media_id: str) -> InsightValues:
        data = self._call("GET", f"{ig_media_id}/insights", token, metric=",".join(REEL_METRICS))
        vals = {d["name"]: (d.get("values") or [{}])[0].get("value") for d in data.get("data", [])}
        return InsightValues(
            views=vals.get("views"),
            reach=vals.get("reach"),
            likes=vals.get("likes"),
            comments=vals.get("comments"),
            saves=vals.get("saved"),
            shares=vals.get("shares"),
            total_interactions=vals.get("total_interactions"),
            avg_watch_time_ms=vals.get("ig_reels_avg_watch_time"),
            total_watch_time_ms=vals.get("ig_reels_video_view_total_time"),
            skip_rate=vals.get("reels_skip_rate"),
            raw=data,
        )

    def follower_gains(self, token: str, ig_user_id: str, days: int = 30) -> list[tuple[date, int]]:
        """New followers per day for about the last month (Meta keeps no more, and returns nothing
        for accounts under 100 followers). Figures can lag by up to two days."""
        until = datetime.now(UTC)
        data = self._call(
            "GET",
            f"{ig_user_id}/insights",
            token,
            metric="follower_count",
            period="day",
            since=int((until - timedelta(days=min(days, 30))).timestamp()),
            until=int(until.timestamp()),
        )
        out: list[tuple[date, int]] = []
        for series in data.get("data", []):
            for v in series.get("values", []):
                if v.get("end_time") and v.get("value") is not None:
                    # end_time closes the day it counts.
                    end = datetime.fromisoformat(v["end_time"].replace("+0000", "+00:00"))
                    out.append(((end - timedelta(hours=1)).date(), int(v["value"])))
        return out

    def audience(self, token: str, ig_user_id: str) -> dict:
        """Who follows the account and who engaged with it in the last 30 days, by age, gender,
        city and country. Meta returns counts for groups only, the top 45 of each, and nothing
        under 100 followers (or 100 engagements). Anything it will not give is left out."""
        out: dict[str, dict[str, list]] = {}
        for name, metric in (("followers", "follower_demographics"), ("engaged", "engaged_audience_demographics")):
            for by in ("age", "gender", "city", "country"):
                try:
                    data = self._call(
                        "GET",
                        f"{ig_user_id}/insights",
                        token,
                        metric=metric,
                        period="lifetime",
                        metric_type="total_value",
                        timeframe="this_month",
                        breakdown=by,
                    )
                except ApiAccessBlocked:
                    raise  # the rest would be refused too
                except InstagramError:
                    continue
                rows: list[list] = []
                for series in data.get("data", []):
                    for b in (series.get("total_value") or {}).get("breakdowns", []):
                        for r in b.get("results", []):
                            values = r.get("dimension_values") or []
                            if values and r.get("value"):
                                rows.append([str(values[-1]), int(r["value"])])
                if rows:
                    out.setdefault(name, {})[by] = sorted(rows, key=lambda x: -x[1])
        return out

    def comments(
        self, token: str, ig_media_id: str, exclude_username: str | None = None
    ) -> list[tuple[str, str, datetime]]:
        """Top-level comments and their replies, newest first, without the creator's own. The
        username is read only to drop the creator's replies and is never returned or stored."""
        own = (exclude_username or "").lower()
        out: list[tuple[str, str, datetime]] = []

        def take(c: dict) -> None:
            if own and (c.get("username") or "").lower() == own:
                return
            if c.get("id") and c.get("timestamp"):
                at = datetime.fromisoformat(c["timestamp"].replace("+0000", "+00:00"))
                out.append((c["id"], c.get("text", ""), at))

        params = {"fields": "id,text,timestamp,username,replies{id,text,timestamp,username}", "limit": 50}
        while len(out) < COMMENT_CAP:
            data = self._call("GET", f"{ig_media_id}/comments", token, **params)
            for c in data.get("data", []):
                take(c)
                for r in (c.get("replies") or {}).get("data", []):
                    take(r)
            after = data.get("paging", {}).get("cursors", {}).get("after")
            if not data.get("paging", {}).get("next") or not after:
                break
            params["after"] = after
        return out[:COMMENT_CAP]

    def publishing_quota(self, token: str, ig_user_id: str) -> PublishingQuota:
        data = self._call("GET", f"{ig_user_id}/content_publishing_limit", token, fields="quota_usage,config")
        row = (data.get("data") or [{}])[0]
        return PublishingQuota(int(row.get("quota_usage", 0)), int(row.get("config", {}).get("quota_total", 50)))

    # --- Publishing ---
    def create_reel_container(self, token, ig_user_id, *, video_url, caption, trial) -> str:
        params = {"media_type": "REELS", "video_url": video_url, "caption": caption}
        if trial:
            params["trial_params"] = json.dumps({"graduation_strategy": "MANUAL"})
        return self._call("POST", f"{ig_user_id}/media", token, **params)["id"]

    def container_status(self, token, container_id) -> ContainerStatus:
        d = self._call("GET", container_id, token, fields="status_code,status")
        return ContainerStatus(d.get("status_code", "IN_PROGRESS"), d.get("status"))

    def publish(self, token, ig_user_id, container_id) -> str:
        return self._call("POST", f"{ig_user_id}/media_publish", token, creation_id=container_id)["id"]
