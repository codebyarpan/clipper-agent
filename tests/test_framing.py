import pytest

from clipper_agent import framing
from clipper_agent.framing import Box, Frame

LEFT, RIGHT = [6, 181, 630, 354], [643, 181, 631, 354]


def answer(**change):
    return {"layout": "stack", "top": LEFT, "top_focus": [300, 300], "bottom": RIGHT, "bottom_focus": [900, 300], "sure": True, **change}


def test_boxes_seen_in_a_small_picture_are_scaled_to_the_real_one():
    f = framing.read(answer(), 1920, 1080)
    assert f.sure and f.boxes[0] == Box(9, 272, 945, 531, 450, 450)


@pytest.mark.parametrize("bad", [answer(top=[0, 0, 5, 5]), answer(top="left"), answer(bottom=[]), answer(top=[1270, 0, 600, 300]),
                                 answer(bottom=[20, 190, 600, 340]), answer(layout="spiral"), {}, None])
def test_an_answer_that_makes_no_sense_shows_the_whole_picture_and_says_so(bad):
    f = framing.read(bad, 1920, 1080)
    assert f == Frame((Box(0, 0, 1920, 1080, 960, 540),), False)


def test_a_box_a_little_outside_the_picture_is_trimmed():
    f = framing.read(answer(top=[-4, 181, 640, 354]), 1280, 720)
    assert f.boxes[0].x == 0 and f.boxes[0].w == 636


def test_one_box_is_shown_whole():
    f = framing.read(answer(layout="whole", top=[80, 116, 1120, 604], bottom=[]), 1280, 720)
    assert f.boxes == (Box(80, 116, 1120, 604, 300, 300),) and f.sure


def test_two_equal_panels_share_the_height():
    assert framing.heights(framing.read(answer(), 1280, 720)) == (960, 960)


def test_a_tall_panel_gets_more_of_the_height():
    f = framing.read(answer(top=[920, 0, 360, 220], bottom=[381, 92, 330, 586]), 1280, 720)
    top, bottom = framing.heights(f)
    assert top + bottom == 1920 and bottom >= 1200


def test_a_crop_fills_its_cell_and_follows_the_face_without_leaving_the_panel():
    b = Box(100, 100, 800, 450, 180, 300)  # the face is near the left edge
    x, y, w, h = framing.crop(b, 1080, 960)
    assert abs(w / h - 1080 / 960) < 0.01 and x == 100 and (y, h) == (100, 450)
    assert all(v % 2 == 0 for v in (w, h))


def test_words_sit_clear_of_the_people():
    stacked, wide = framing.read(answer(), 1280, 720), framing.read(answer(layout="whole", top=[0, 0, 1280, 720]), 1280, 720)
    assert framing.places(stacked) == (960, 1580)
    title, captions = framing.places(wide)
    picture = 1080 * 720 / 1280
    assert title < 960 - picture / 2 and 960 + picture / 2 < captions <= 1560
