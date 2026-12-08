"""A small visual fingerprint of a video, to tell when two uploads are the same footage.

A handful of frames are shrunk to 9x8 grey pixels and turned into 64-bit difference hashes.
Re-encoding, resizing and a line of text over the top change only a few bits; different footage
changes about half of them."""

from __future__ import annotations

import subprocess

FRAMES = 6
SAME_FRAME_BITS = 12  # of 64: frames this close are the same picture
SAME_VIDEO = 0.67  # share of frames that must match


def _frame_hash(source: str, at_s: float) -> str | None:
    out = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{at_s:.2f}",
            "-i",
            source,
            "-frames:v",
            "1",
            "-vf",
            "scale=9:8:flags=area,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],  # fmt: skip
        capture_output=True,
        timeout=60,
    )
    px = out.stdout
    if out.returncode != 0 or len(px) < 72:
        return None
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return f"{bits:016x}"


def video_fingerprint(source: str, duration_s: float | None) -> list[str]:
    """Hashes of frames spread through the video (a path or a link ffmpeg can read). Empty if unreadable."""
    if not duration_s or duration_s <= 0:
        return []
    out = []
    for i in range(FRAMES):
        try:
            h = _frame_hash(source, duration_s * (i + 0.5) / FRAMES)
        except Exception:
            h = None
        if h is None:
            return []
        out.append(h)
    return out


def same_video(a: list[str] | None, b: list[str] | None) -> bool:
    if not a or not b or len(a) != len(b):
        return False
    close = sum(bin(int(x, 16) ^ int(y, 16)).count("1") <= SAME_FRAME_BITS for x, y in zip(a, b, strict=True))
    return close / len(a) >= SAME_VIDEO
