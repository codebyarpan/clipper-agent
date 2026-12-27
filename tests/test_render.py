import subprocess

import pytest

from clipper_agent import render, tools
from clipper_agent.director import Plan
from clipper_agent.framing import Box, Frame
from clipper_agent.media import Media, Word
from tests.test_speaker import wav


def can_draw():
    try:
        return " ass " in tools.run("ffmpeg", "-hide_banner", "-filters")
    except tools.ToolFailed:
        return False


needs_ffmpeg = pytest.mark.skipif(not can_draw(), reason="needs ffmpeg with subtitles")


@pytest.fixture
def raw(tmp_path):
    f = tmp_path / "raw.mp4"
    tools.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=15:d=5", "-f", "lavfi", "-i", "sine=440:d=5",
              "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(f))
    return f


@needs_ffmpeg
def test_a_real_clip_comes_out_upright_with_sound(raw, tmp_path):
    wav(tmp_path / "v.wav", 0.5)
    plan = Plan(Frame((Box(0, 0, 320, 360, 100, 100), Box(320, 0, 320, 360, 400, 100)), True), "It's 100% \\ {real}: a, b", "Hey", "", "")
    cut = render.Cut(1, 4, 0.8, 3)
    made = render.Render().render(raw, cut, [Word(1, 2, "hi")], plan, [render.Voice(tmp_path / "v.wav", 0.1, 0.5, "Hey")], tmp_path / "out.mp4")
    assert (made.width, made.height) == (1080, 1920) and abs(made.seconds - 3) < 0.2
    assert made.loudness > -40 and made.black == 0 and made.frozen == 0
    assert Media().shape(tmp_path / "out.mp4") == (1080, 1920) and Media().length(tmp_path / "out.mp4") == pytest.approx(3, abs=0.2)


@needs_ffmpeg
def test_the_picture_is_held_where_the_layout_is_different(raw, tmp_path):
    """The sides turn black here. With the picture held, no black is left."""
    odd = tmp_path / "odd.mp4"
    tools.run("ffmpeg", "-v", "error", "-i", str(raw), "-vf", "drawbox=c=black:t=fill:enable='lt(t,1.5)+gt(t,3.5)'", "-preset", "ultrafast", str(odd))
    frame, cut = Frame((Box(0, 0, 640, 360, 1, 1),), True), render.Cut(0, 5, 1.6, 3.4)
    good = render.Cut(0, 5, 1.6, 3.4, 1.6, 3.4)
    loose = render.Render().render(odd, cut, [], Plan(frame, "T", "", "", ""), [], tmp_path / "a.mp4")
    held = render.Render().render(odd, good, [], Plan(frame, "T", "", "", ""), [], tmp_path / "b.mp4")
    assert loose.black > 2 and held.black == 0 and abs(held.seconds - loose.seconds) < 0.2


@needs_ffmpeg
def test_each_part_is_shown_with_its_own_framing(raw, tmp_path):
    """The left half is black for the first part, the right half for the second. The right framing never shows either."""
    odd = tmp_path / "odd.mp4"
    tools.run("ffmpeg", "-v", "error", "-i", str(raw), "-vf", "drawbox=w=320:c=black:t=fill:enable='lt(t,2.5)',"
              "drawbox=x=320:w=320:c=black:t=fill:enable='gte(t,2.5)'", "-preset", "ultrafast", str(odd))
    left, right = Frame((Box(0, 0, 320, 360, 1, 1),), True), Frame((Box(320, 0, 320, 360, 330, 1),), True)
    cut = render.Cut(0.5, 5, 0, 4.5)
    good = render.Render().render(odd, cut, [], Plan(right, "T", "", "", "", scenes=((0, right), (2.5, left))), [], tmp_path / "a.mp4")
    bad = render.Render().render(odd, cut, [], Plan(left, "T", "", "", "", scenes=((0, left), (2.5, right))), [], tmp_path / "b.mp4")
    assert good.black == 0 and bad.black > 3 and abs(good.seconds - 4.5) < 0.2


@needs_ffmpeg
def test_a_sudden_change_of_picture_is_timed(raw, tmp_path):
    odd = tmp_path / "odd.mp4"
    tools.run("ffmpeg", "-v", "error", "-i", str(raw), "-vf", "negate=enable='gt(t,3)'", "-preset", "ultrafast", str(odd))
    assert Media().jumps(odd, 1, 5) == [pytest.approx(3, abs=0.15)]
    assert Media().jumps(raw, 1, 5) == []


@needs_ffmpeg
def test_black_and_silence_are_noticed(tmp_path):
    f = tmp_path / "raw.mp4"
    subprocess.run([tools.find("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:r=15:d=4", "-f", "lavfi", "-i",
                    "anullsrc=d=4", "-shortest", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(f)], check=True)
    plan = Plan(Frame((Box(0, 0, 640, 360, 1, 1),), True), "T", "", "", "")
    made = render.Render().render(f, render.Cut(0, 3, 0, 3), [], plan, [], tmp_path / "out.mp4")
    assert made.black > 2 and (made.loudness is None or made.loudness < -50)
