import os
import subprocess
import tempfile
from pathlib import Path

os.environ.setdefault("CTP_DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:5432/ctp_test")
os.environ["CTP_JOBS"] = "off"
os.environ["CTP_ADMIN_TOKEN"] = "test-admin"
os.environ["CTP_INSTAGRAM_MODE"] = "fake"
os.environ["CTP_MODEL_MODE"] = "fake"
os.environ["CTP_MEDIA_ROOT"] = tempfile.mkdtemp(prefix="ctp-media-")

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import get_engine  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def engine():
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")  # exercises the real migration
    return get_engine()


@pytest.fixture
def session(engine):
    """Each test runs inside a transaction that is rolled back afterwards."""
    conn = engine.connect()
    trans = conn.begin()
    s = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield s
    s.close()
    trans.rollback()
    conn.close()


@pytest.fixture
def fake_ig():
    from app.integrations.instagram.fake import FakeInstagramClient

    return FakeInstagramClient()


@pytest.fixture
def cipher():
    from cryptography.fernet import Fernet

    from app.integrations.crypto import FernetCipher

    return FernetCipher(Fernet.generate_key())


def make_clip(path: Path, seconds: float = 4, w: int = 720, h: int = 1280, audio: bool = True) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size={w}x{h}:rate=30:duration={seconds}",
    ]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)
    return path
