from app.domain import render
from tests.conftest import make_clip


def test_render_joins_clips_burns_hook_and_meets_instagram_spec(tmp_path):
    a = make_clip(tmp_path / "a.mp4", 2, audio=True)
    b = make_clip(tmp_path / "b.mp4", 2.5, audio=False)  # silent clip still gets an audio track
    out = render.render([a, b], tmp_path / "out.mp4", hook_text="Nobody tells you: this 100%")
    assert (out.width, out.height) == (1080, 1920)
    assert 4.0 <= out.duration_s <= 5.2
    assert out.has_audio
    assert 29 <= out.fps <= 31


def test_clip_problems_flags_landscape_and_short(tmp_path):
    p = render.probe(make_clip(tmp_path / "wide.mp4", 0.5, w=1280, h=720))
    problems = render.clip_problems(p)
    assert any("upright" in x for x in problems)
    assert any("at least" in x for x in problems)


def test_wrap_hook_keeps_lines_short():
    out = render.wrap_hook("If you're mums of toddlers who feel alone at 3am, watch this right now please ok")
    lines = out.split("\n")
    assert all(len(line) <= render.HOOK_CHARS_PER_LINE for line in lines)
    assert len(lines) <= render.HOOK_MAX_LINES
