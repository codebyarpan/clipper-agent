import re

from clipper_agent import captions
from clipper_agent.media import Word


def words(text, start=1.0, step=0.3):
    return [Word(round(start + n * step, 2), round(start + n * step + 0.25, 2), w) for n, w in enumerate(text.split())]


def lines(ass, style):
    return [x for x in ass.splitlines() if x.startswith("Dialogue:") and f",{style}," in x]


def test_a_few_words_show_at_a_time_and_the_spoken_one_is_lit():
    ass = captions.write("Title", words("he really did that in front of everyone"), [], 10, 960, 1500)
    first = lines(ass, "Said")[0]
    assert re.sub(r"\{.*?\}", "", first.split(",,")[-1]) == "he really did that"
    assert first.count(captions.LIT) == 1 and first.startswith("Dialogue: 0,0:00:01.00,0:00:01.30")
    assert len(lines(ass, "Said")) == 8  # one for each word


def test_a_pause_starts_a_new_group_and_words_do_not_hang_over_it():
    ass = captions.write("T", words("one two") + words("three", start=6), [], 10, 960, 1500)
    shown = lines(ass, "Said")
    assert "three" not in shown[0] and "0:00:01.95" in shown[1]


def test_nothing_said_can_add_its_own_styling():
    ass = captions.write("T {\\b1} x\\Ny", words("{\\fs400}HUGE \\N"), [(0, 2, "n {x}")], 5, 960, 1500)
    body = "".join(x.split(",,")[-1] for x in ass.splitlines() if x.startswith("Dialogue"))
    assert "fs400" not in re.sub(r"\(.*?\)", "", body) and "{\\b1}" not in body and "{x}" not in body


def test_slurs_are_covered_on_screen():
    ass = captions.write("T", words("you retard."), [], 5, 960, 1500)
    assert "retard" not in ass and "r*****." in ass


def test_a_long_title_wraps_and_stays_on_screen_the_whole_time():
    ass = captions.write("Your Christmas gift to your parents was moving back home", [], [], 12.5, 960, 1500)
    [title] = lines(ass, "Title")
    parts = title.split(",,")[-1].split("}")[-1].split("\\N")
    assert 2 <= len(parts) <= 3 and max(map(len, parts)) <= captions.TITLE_WIDTH and "0:00:12.50" in title


def test_narration_is_shown_in_its_own_style():
    [n] = lines(captions.write("T", [], [(0.2, 3.1, "Watch his face.")], 5, 960, 1500), "Voice")
    assert "0:00:00.20,0:00:03.10" in n and n.endswith("Watch his face.")


def test_words_move_when_the_layout_changes():
    ass = captions.write("T", words("one two") + words("three", start=6), [(5, 7, "voice")], 10, 960, 1500, [(4, 300, 1100)])
    assert ["(540,960)" in x for x in lines(ass, "Title")] == [True, False] and "0:00:04.00" in lines(ass, "Title")[1]
    assert ["(540,1500)" in x for x in lines(ass, "Said")] == [True, True, False] and "(540,1100)" in lines(ass, "Voice")[0]
