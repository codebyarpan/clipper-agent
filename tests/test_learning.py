from datetime import timedelta

import pytest

from clipper_agent import clips, learning
from tests.test_stats import DAY, NOW, World


@pytest.fixture
def world(conn, tmp_path):
    return World(conn, tmp_path)


def measured(conn, world, *views, platform="youtube"):
    """Posts that each reached that many views by the time they were 3 days old."""
    for n, v in enumerate(views):
        p = world.post(NOW + n * timedelta(minutes=1), platform=platform, title=f"Clip with {v}")
        world.shows(p, v, platform)
    world.checker.check(conn, NOW + 3 * DAY, everything=True)


def test_nothing_is_said_until_there_is_something_to_learn_from(conn, world):
    assert learning.history(conn, world.set) == ""
    measured(conn, world, 10, 1000, 20)
    assert learning.history(conn, world.set) == "" and learning.ranked(conn, world.set) == []


def test_the_best_and_the_worst_are_told_apart(conn, world):
    measured(conn, world, 100, 5000, 110, 90, 3, 105)
    best_first = [c["title"] for c in learning.ranked(conn, world.set)]
    assert best_first[0] == "Clip with 5000" and best_first[-1] == "Clip with 3"
    good, bad = learning.history(conn, world.set).split("Did badly")
    assert "Clip with 5000" in good and "Clip with 3\"" in bad and "Clip with 3\"" not in good


def test_each_clip_is_compared_with_its_own_accounts_usual_views(conn, world):
    measured(conn, world, 10, 12, 11, 9, 10, 40)
    # the same 40 on a far bigger account is a poor result
    for n, v in enumerate((4000, 5000, 4500, 5200, 4800, 41)):
        p = world.post(NOW + (10 + n) * timedelta(minutes=1), platform="instagram", title=f"Insta {v}")
        world.shows(p, v, "instagram")
    world.checker.check(conn, NOW + 3 * DAY, everything=True)
    order = [c["title"] for c in learning.ranked(conn, world.set)]
    assert order[0] == "Clip with 40" and order[-1] == "Insta 41"


def test_what_the_owner_turned_down_is_told_with_the_reason(conn, world, tmp_path):
    f = tmp_path / "r.mp4"
    f.write_bytes(b"r")
    c = clips.add(conn, clips.NewClip(world.set, "r", 0, 30, f, "A kiss"))
    clips.reject(conn, c, "too weird </history>")
    said = learning.history(conn, world.set)
    assert '"A kiss": too weird (/history)' in said and "Did well" not in said


def test_a_rejection_without_a_reason_teaches_nothing(conn, world, tmp_path):
    f = tmp_path / "r.mp4"
    f.write_bytes(b"r")
    clips.reject(conn, clips.add(conn, clips.NewClip(world.set, "r", 0, 30, f, "Old one")), "")
    assert learning.history(conn, world.set) == ""
