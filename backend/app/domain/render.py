"""FFmpeg rendering: cut and join clips, burn in on-screen text, export to Instagram's spec.

Instagram reels: MP4, H.264 video, AAC audio, 23-60 fps, at most 1920 px wide,
3 s to 15 min, at most 300 MB; 9:16 recommended. We export 1080x1920 at 30 fps.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
MIN_DURATION_S, MAX_DURATION_S = 3.0, 15 * 60.0
MAX_BYTES = 300 * 1024 * 1024


@dataclass(frozen=True)
class ProbeResult:
    duration_s: float
    width: int
    height: int
    fps: float
    has_audio: bool
    raw: dict


def ffmpeg_bin() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("ffmpeg not found on PATH")
    return path


def probe(path: str | Path) -> ProbeResult:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    raw = json.loads(out.stdout)
    video = next((s for s in raw.get("streams", []) if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError("no video stream")
    num, _, den = video.get("avg_frame_rate", "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    return ProbeResult(
        duration_s=float(raw.get("format", {}).get("duration", 0.0)),
        width=int(video["width"]),
        height=int(video["height"]),
        fps=fps,
        has_audio=any(s.get("codec_type") == "audio" for s in raw["streams"]),
        raw=raw,
    )


def clip_problems(p: ProbeResult, min_s: float = 1.0) -> list[str]:
    """Reasons to ask the creator to re-shoot a clip."""
    problems = []
    if p.duration_s < min_s:
        problems.append(f"Clip is {p.duration_s:.1f}s; film at least {min_s:.0f}s.")
    if p.width > p.height:
        problems.append("Clip is landscape; film it upright (9:16).")
    if p.fps and p.fps < 23:
        problems.append(f"Clip is {p.fps:.0f} fps; Instagram needs at least 23.")
    return problems


HOOK_CHARS_PER_LINE = 22
HOOK_MAX_LINES = 4


def wrap_hook(text: str, width: int = HOOK_CHARS_PER_LINE, max_lines: int = HOOK_MAX_LINES) -> str:
    """Wrap on-screen text so it stays inside a 1080 px frame."""
    lines = textwrap.wrap(" ".join(text.split()), width=width, break_long_words=True) or [""]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: width - 1].rstrip() + "\u2026"
    return "\n".join(lines)


def build_command(
    inputs: Sequence[str | Path],
    output: str | Path,
    hook_text: str = "",
    hook_seconds: float = 3.0,
    input_has_audio: Sequence[bool] | None = None,
    input_durations: Sequence[float] | None = None,
    font_file: str | None = None,
) -> list[str]:
    """Concatenate inputs (scaled/padded to 9:16), burn the hook into the opening seconds."""
    if not inputs:
        raise ValueError("no inputs")
    has_audio = list(input_has_audio) if input_has_audio is not None else [True] * len(inputs)
    if not all(has_audio) and input_durations is None:
        raise ValueError("input_durations needed when an input has no audio")
    cmd = [ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error"]
    for path in inputs:
        cmd += ["-i", str(path)]
    # One silent source per input without audio, so concat always gets an audio stream.
    silent_idx: dict[int, int] = {}
    for i, ok in enumerate(has_audio):
        if not ok:
            silent_idx[i] = len(inputs) + len(silent_idx)
            cmd += [
                "-f",
                "lavfi",
                "-t",
                f"{input_durations[i]:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=48000",
            ]

    parts = []
    for i in range(len(inputs)):
        parts.append(
            f"[{i}:v]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease,"
            f"pad={OUT_W}:{OUT_H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={OUT_FPS},format=yuv420p[v{i}]"
        )
        src = f"{i}:a" if has_audio[i] else f"{silent_idx[i]}:a"
        parts.append(f"[{src}]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
    concat_in = "".join(f"[v{i}][a{i}]" for i in range(len(inputs)))
    parts.append(f"{concat_in}concat=n={len(inputs)}:v=1:a=1[vc][ac]")
    if hook_text:
        # textfile avoids drawtext escaping rules and keeps the line breaks from wrap_hook.
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as hook_file:
            hook_file.write(wrap_hook(hook_text))
        font = f"fontfile='{font_file}':" if font_file else ""
        parts.append(
            f"[vc]drawtext={font}textfile='{hook_file.name}':fontcolor=white:fontsize=64:line_spacing=14:"
            f"box=1:boxcolor=black@0.55:boxborderw=24:x=(w-text_w)/2:y=h*0.16:"
            f"enable='lt(t,{hook_seconds})'[vout]"
        )
        vlabel = "[vout]"
    else:
        vlabel = "[vc]"
    cmd += [
        "-filter_complex",
        ";".join(parts),
        "-map",
        vlabel,
        "-map",
        "[ac]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-profile:v",
        "high",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        str(output),
    ]
    return cmd


def render(inputs: Sequence[str | Path], output: str | Path, hook_text: str = "", **kw) -> ProbeResult:
    if "input_has_audio" not in kw:
        probes = [probe(p) for p in inputs]
        kw["input_has_audio"] = [pr.has_audio for pr in probes]
        kw["input_durations"] = [pr.duration_s for pr in probes]
    subprocess.run(build_command(inputs, output, hook_text, **kw), check=True, capture_output=True)
    result = probe(output)
    check_instagram_spec(result, Path(output).stat().st_size)
    return result


def check_instagram_spec(p: ProbeResult, size_bytes: int) -> None:
    if not (MIN_DURATION_S <= p.duration_s <= MAX_DURATION_S):
        raise ValueError(f"duration {p.duration_s:.1f}s outside Instagram's 3s to 15min")
    if p.width > 1920:
        raise ValueError("wider than 1920 px")
    if not (23 <= p.fps <= 60):
        raise ValueError(f"{p.fps} fps outside 23-60")
    if size_bytes > MAX_BYTES:
        raise ValueError("over 300 MB")
