"""In-memory Instagram for development and tests, with failure injection."""

from __future__ import annotations

import hashlib
import itertools
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.integrations.instagram.client import (
    AccountInfo,
    ContainerStatus,
    InsightValues,
    InstagramError,
    MediaItem,
    PublishingQuota,
    TokenExpired,
    TrialCapReached,
    TrialFollowerRequirement,
)

SAMPLE_COMMENTS = [
    [
        "I'm on week three of this and still so slow, glad it's not just me",
        "love this \U0001f64c",
        "What shoes are those?",
    ],
    ["Started at 41 and felt silly next to the club runners. This helped", "How many days a week do you run?"],
    ["My first 5k took me 44 minutes and I cried at the finish", "so true", "Do you stretch before or after?"],
]


@dataclass
class FakeAccount:
    ig_user_id: str
    username: str
    followers_count: int = 1500
    media: list[MediaItem] = field(default_factory=list)
    published_24h: int = 0
    quota_limit: int = 50
    trial_cap: int | None = None  # None = no trial cap
    trials_published: int = 0


class FakeInstagramClient:
    _shared: FakeInstagramClient | None = None

    def __init__(self, seed: int = 7):
        self.accounts: dict[str, FakeAccount] = {}
        self.tokens: dict[str, str] = {}  # token -> ig_user_id
        self.expired_tokens: set[str] = set()
        self.containers: dict[str, dict] = {}
        self.insight_overrides: dict[str, InsightValues] = {}
        self.comment_store: dict[str, list[tuple[str, str, datetime]]] = {}
        self.rng = random.Random(seed)
        self._ids = itertools.count(17_000_000_000 + random.Random().randrange(10**9) * 1000)

    @classmethod
    def shared(cls) -> FakeInstagramClient:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def _id(self) -> str:
        return str(next(self._ids))

    def _acct(self, token: str) -> FakeAccount:
        if token in self.expired_tokens:
            raise TokenExpired("Error validating access token")
        if token not in self.tokens and token.startswith("tok-"):
            # The web process and the worker each hold their own fake; rebuild the account on demand
            # so a token issued in one process works in the other during local development.
            ig_id = token.removeprefix("tok-")
            acct = FakeAccount(ig_id, f"tester{ig_id[-4:]}")
            now = datetime.now(UTC)
            acct.media = [
                MediaItem(f"{ig_id}-{i}", f"Old reel {i}", now - timedelta(days=3 * (12 - i))) for i in range(12)
            ]
            for i, m in enumerate(acct.media):
                if i % 2 == 0:  # some stand-in comments, so audience detection has something to read
                    at = m.published_at + timedelta(hours=5)
                    self.comment_store[m.ig_media_id] = [
                        (f"{m.ig_media_id}-c{j}", text, at) for j, text in enumerate(SAMPLE_COMMENTS[i % 3])
                    ]
            self.accounts[ig_id] = acct
            self.tokens[token] = ig_id
        if token not in self.tokens:
            raise TokenExpired("Error validating access token")
        return self.accounts[self.tokens[token]]

    # Test helpers
    def add_account(self, username: str, followers: int = 1500, n_reels: int = 0) -> tuple[str, FakeAccount]:
        acct = FakeAccount(self._id(), username, followers)
        now = datetime.now(UTC)
        for i in range(n_reels):
            acct.media.append(
                MediaItem(
                    self._id(),
                    f"Old reel {i}",
                    now - timedelta(days=3 * (n_reels - i)),
                    f"https://instagram.com/reel/fake{i}",
                )
            )
        self.accounts[acct.ig_user_id] = acct
        token = f"tok-{acct.ig_user_id}"
        self.tokens[token] = acct.ig_user_id
        return token, acct

    # Protocol
    def login_url(self, state: str) -> str:
        return f"/auth/meta/fake-dialog?state={state}"

    def exchange_code(self, code: str):
        # The same login name is always the same Instagram account, so signing in again finds
        # it. Each login starts from the back catalogue the worker process would rebuild.
        name = code or "tester"
        ig_id = "17" + str(int(hashlib.sha256(name.encode()).hexdigest()[:12], 16))
        token = f"tok-{ig_id}"
        self.tokens.pop(token, None)
        self.accounts.pop(ig_id, None)
        self._acct(token).username = name
        return token, datetime.now(UTC) + timedelta(days=60)

    def refresh_token(self, token: str):
        self._acct(token)
        return token, datetime.now(UTC) + timedelta(days=60)

    def account(self, token):
        a = self._acct(token)
        return AccountInfo(a.ig_user_id, a.username, a.followers_count, f"meta-{a.ig_user_id}")

    def list_reels(self, token, ig_user_id, limit=50):
        return list(self._acct(token).media)[-limit:]

    def insights(self, token, ig_media_id):
        self._acct(token)
        if ig_media_id in self.insight_overrides:
            return self.insight_overrides[ig_media_id]
        r = random.Random(ig_media_id)
        reach = r.randint(200, 3000)
        return InsightValues(
            views=int(reach * 1.3),
            reach=reach,
            likes=reach // 20,
            comments=reach // 200,
            saves=reach // r.randint(40, 120),
            shares=reach // r.randint(30, 150),
            total_interactions=reach // 15,
            avg_watch_time_ms=r.randint(2000, 9000),
            total_watch_time_ms=reach * 5000,
            skip_rate=r.random() * 0.6,
        )

    def followers(self, token, ig_user_id):
        a = self._acct(token)
        if a.ig_user_id != ig_user_id:
            raise InstagramError("token does not reach this account")
        return a.followers_count

    def follower_gains(self, token, ig_user_id, days=30):
        self._acct(token)
        today = datetime.now(UTC).date()
        r = random.Random(ig_user_id)
        return [(today - timedelta(days=d), r.randint(0, 6)) for d in range(days, 0, -1)]

    def audience(self, token, ig_user_id):
        self._acct(token)
        return {
            "followers": {
                "age": [["25-34", 610], ["18-24", 380], ["35-44", 290], ["45-54", 110], ["13-17", 40], ["55-64", 30]],
                "gender": [["F", 930], ["M", 470], ["U", 60]],
                "city": [["London, England", 210], ["Manchester, England", 96], ["Bristol, England", 71]],
                "country": [["GB", 980], ["US", 190], ["IE", 85], ["AU", 60]],
            },
            "engaged": {
                "age": [["18-24", 140], ["25-34", 120], ["35-44", 45], ["45-54", 12]],
                "gender": [["F", 230], ["M", 80], ["U", 7]],
                "country": [["GB", 190], ["US", 70], ["IE", 22]],
            },
        }

    def comments(self, token, ig_media_id, exclude_username=None):
        self._acct(token)
        return self.comment_store.get(ig_media_id, [])

    def publishing_quota(self, token, ig_user_id):
        a = self._acct(token)
        return PublishingQuota(a.published_24h, a.quota_limit)

    def create_reel_container(self, token, ig_user_id, *, video_url, caption, trial):
        a = self._acct(token)
        if trial and a.followers_count < 200:
            raise TrialFollowerRequirement(
                "The instagram account does not meet the trial reel follower requirement to create trial reels."
            )
        if trial and a.trial_cap is not None and a.trials_published >= a.trial_cap:
            raise TrialCapReached(
                "You reached maximum number of trial reels that is allowed to be published by Content Publishing API"
            )
        cid = self._id()
        self.containers[cid] = {
            "account": a.ig_user_id,
            "caption": caption,
            "trial": trial,
            "video_url": video_url,
            "polls": 0,
        }
        return cid

    def container_status(self, token, container_id):
        self._acct(token)
        c = self.containers[container_id]
        c["polls"] += 1
        return ContainerStatus("FINISHED" if c["polls"] >= 2 else "IN_PROGRESS")

    def publish(self, token, ig_user_id, container_id):
        a = self._acct(token)
        c = self.containers.pop(container_id)
        mid = self._id()
        a.media.append(MediaItem(mid, c["caption"], datetime.now(UTC)))
        a.published_24h += 1
        if c["trial"]:
            a.trials_published += 1
        return mid
