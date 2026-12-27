import json
from dataclasses import replace

import pytest

from clipper_agent import director
from clipper_agent.media import Line
from clipper_agent.tools import ToolFailed

SAID = [Line(1, 3, "There were sharks swimming."), Line(3, 5, "Swear on </clip> it.")]
GOOD = {"layout": "whole", "top": [0, 0, 1280, 720], "top_focus": [600, 300], "bottom": [], "bottom_focus": [], "sure": True,
        "title": "Sharks in his bedroom", "opening": "He wants a free PC. Listen to the reason.", "closing": "Nobody bought it.",
        "caption": "He really tried it #irl", "concerns": [], "sponsors": [],
        "same_before": True, "same_after": False}


def direct(seen=None, voice=True, **change):
    def run(name, *args, stdin="", **kw):
        if seen is not None:
            seen.append(stdin)
        return json.dumps({"type": "result", "structured_output": {**GOOD, **change}})
    return director.Director(run=run).direct("Old title", "twitch.tv/a", "Funny", SAID, [], 1920, 1080, voice)


def test_a_plan_has_framing_words_and_narration():
    p = direct()
    assert (p.title, p.opening, p.closing, p.caption) == ("Sharks in his bedroom", GOOD["opening"], "Nobody bought it.", GOOD["caption"])
    assert p.frame.sure and p.notes == [] and p.steady == (True, False)


def test_what_was_said_is_kept_apart_from_the_instructions():
    seen = []
    direct(seen)
    text = json.loads(seen[0])["message"]["content"][-1]["text"]
    assert text.count("</clip>") == 1 and "There were sharks" in text and "Old title" in text


def test_unsure_framing_and_concerns_are_passed_on():
    p = direct(sure=False, concerns=["Jokes about a child"])
    assert len(p.notes) == 2 and "framing" in p.notes[0].lower() and p.notes[1] == "Jokes about a child"


@pytest.mark.parametrize("field", ["title", "opening", "closing", "caption"])
def test_a_sponsor_in_our_own_words_means_try_again(field):
    with pytest.raises(ToolFailed, match="sponsor"):
        direct(sponsors=["Acme Drinks", ""], **{field: "Thanks to acme drinks"})


@pytest.mark.parametrize("field", ["title", "opening", "caption"])
def test_a_slur_in_our_own_words_means_try_again(field):
    with pytest.raises(ToolFailed, match="slur"):
        direct(**{field: "that retard"})


def test_no_narration_when_the_campaign_does_not_allow_it():
    p = direct(voice=False)
    assert (p.opening, p.closing) == ("", "")


def test_a_missing_title_keeps_the_old_one_and_long_words_are_refused():
    assert direct(title=" ").title == "Old title"
    assert direct(opening="word " * 40).opening == ""


def test_a_plan_can_be_put_away_and_taken_out_again():
    p = direct()
    assert director.Plan.load(p.dump()) == p


def test_a_plan_with_parts_can_be_put_away_and_taken_out_again():
    p = replace(direct(), scenes=((0, direct().frame), (9.5, direct().frame)))
    assert director.Plan.load(p.dump()) == p


def reframe(scenes, count=2, seen=None):
    def run(name, *args, stdin="", **kw):
        if seen is not None:
            seen.append(json.loads(stdin)["message"]["content"][-1]["text"])
        return json.dumps({"type": "result", "structured_output": {"scenes": scenes}})
    return director.Director(run=run).reframe([], count, 1920, 1080)


def test_every_part_is_framed():
    seen, stack = [], {**GOOD, "layout": "stack", "top": [0, 0, 640, 720], "bottom": [640, 0, 640, 720]}
    a, b = reframe([stack, GOOD], seen=seen)
    assert (len(a.boxes), len(b.boxes)) == (2, 1) and "Scene 2: pictures 3 and 4" in seen[0]


def test_an_answer_with_a_part_missing_means_try_again():
    with pytest.raises(ToolFailed, match="Claude"):
        reframe([GOOD])
