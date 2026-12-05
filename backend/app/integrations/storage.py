"""Private media storage. Local disk in dev; a private Cloud Storage bucket when hosted.

Nothing in the bucket is public. The phone uploads straight to storage through a resumable
upload link, and anything that has to read a file (the creator's preview, FFmpeg, Instagram
fetching a video at publish time) gets a short-lived signed link.
"""

from __future__ import annotations

import hashlib
import hmac
import shutil
import time
from datetime import timedelta
from pathlib import Path
from typing import Protocol

from app.config import get_settings


class MediaStorage(Protocol):
    def upload_url(self, key: str, ttl_s: int = 3600) -> str:
        """Where the phone PUTs the file in chunks (Cloud Storage's resumable protocol)."""

    def public_url(self, key: str, ttl_s: int = 3600) -> str:
        """A link anyone can GET until it expires."""

    def source(self, key: str) -> str:
        """Something FFmpeg can read the file from: a local path or a short-lived link."""

    def size(self, key: str) -> int | None:
        """Bytes stored, or None when the file is not (fully) there."""

    def put_file(self, key: str, path: str | Path) -> None: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> int: ...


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

    def source(self, key: str) -> str:
        return str(self.path_for(key))

    def size(self, key: str) -> int | None:
        p = self.path_for(key)
        return p.stat().st_size if p.is_file() else None

    def put_file(self, key: str, path: str | Path) -> None:
        shutil.move(str(path), self.path_for(key))

    def delete(self, key: str) -> None:
        self.path_for(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> int:
        folder = self.path_for(prefix.rstrip("/") + "/x").parent
        if not folder.is_dir():
            return 0
        n = sum(1 for f in folder.rglob("*") if f.is_file())
        shutil.rmtree(folder)
        return n


class GcsStorage:
    """A private bucket. The service signs links with its own identity (IAM signBlob), so no
    key file exists anywhere; the service account needs the Token Creator role on itself."""

    def __init__(self, bucket: str, origin: str):
        import google.auth
        from google.cloud import storage

        self._credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        self.bucket = storage.Client(credentials=self._credentials).bucket(bucket)
        self.origin = origin.rstrip("/")

    def _signing(self) -> dict:
        import google.auth.transport.requests

        if not self._credentials.valid:
            self._credentials.refresh(google.auth.transport.requests.Request())
        email = getattr(self._credentials, "service_account_email", None)
        if not email or email == "default" or hasattr(self._credentials, "sign_bytes"):
            return {}  # a key file (local testing) signs by itself
        return {"service_account_email": email, "access_token": self._credentials.token}

    def upload_url(self, key: str, ttl_s: int = 3600) -> str:
        # A resumable session started here and finished by the phone. The link itself is the
        # credential and lasts a week at most; origin lets the browser call it cross-site.
        return self.bucket.blob(key).create_resumable_upload_session(content_type="video/mp4", origin=self.origin)

    def public_url(self, key: str, ttl_s: int = 3600) -> str:
        return self.bucket.blob(key).generate_signed_url(
            version="v4", expiration=timedelta(seconds=min(ttl_s, 7 * 86400)), method="GET", **self._signing()
        )

    def source(self, key: str) -> str:
        return self.public_url(key, 3600)

    def size(self, key: str) -> int | None:
        blob = self.bucket.get_blob(key)
        return None if blob is None else blob.size

    def put_file(self, key: str, path: str | Path) -> None:
        self.bucket.blob(key).upload_from_filename(str(path), content_type="video/mp4")

    def delete(self, key: str) -> None:
        from google.cloud.exceptions import NotFound

        try:
            self.bucket.blob(key).delete()
        except NotFound:
            pass

    def delete_prefix(self, prefix: str) -> int:
        blobs = list(self.bucket.list_blobs(prefix=prefix))
        for blob in blobs:
            blob.delete()
        return len(blobs)


_storage: MediaStorage | None = None


def get_storage() -> MediaStorage:
    global _storage
    if _storage is None:
        s = get_settings()
        if s.storage == "gcs":
            _storage = GcsStorage(s.gcs_bucket, s.public_base_url)
        else:
            _storage = LocalStorage(s.media_root, s.media_signing_secret.encode(), s.public_base_url)
    return _storage
