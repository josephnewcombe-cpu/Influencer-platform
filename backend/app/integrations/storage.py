"""Private media storage. Local disk in dev; Cloud Storage with signed URLs in production.

Instagram needs a publicly reachable video_url at publish time, so production issues a
short-lived signed URL and lets it expire once Instagram has fetched the file.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from pathlib import Path
from typing import Protocol

from app.config import get_settings


class MediaStorage(Protocol):
    def path_for(self, key: str) -> Path: ...
    def upload_url(self, key: str, ttl_s: int = 3600) -> str: ...
    def public_url(self, key: str, ttl_s: int = 3600) -> str: ...


class LocalStorage:
    def __init__(self, root: str, secret: bytes = b"dev-only", base_url: str = ""):
        self.root = Path(root)
        self.base_url = base_url.rstrip("/")
        self.root.mkdir(parents=True, exist_ok=True)
        self.secret = secret

    def path_for(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("key escapes storage root")
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _sign(self, key: str, exp: int) -> str:
        return hmac.new(self.secret, f"{key}:{exp}".encode(), hashlib.sha256).hexdigest()

    def verify(self, key: str, exp: int, sig: str) -> bool:
        return exp > time.time() and hmac.compare_digest(self._sign(key, exp), sig)

    def upload_url(self, key: str, ttl_s: int = 3600) -> str:
        exp = int(time.time()) + ttl_s
        return f"{self.base_url}/api/media/upload/{key}?exp={exp}&sig={self._sign(key, exp)}"

    def public_url(self, key: str, ttl_s: int = 3600) -> str:
        exp = int(time.time()) + ttl_s
        return f"{self.base_url}/api/media/file/{key}?exp={exp}&sig={self._sign(key, exp)}"


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = LocalStorage(s.media_root, s.media_signing_secret.encode(), s.public_base_url)
    return _storage
