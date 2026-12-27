from clipper_agent import moments


def chatter(seconds, every=2, text="nice stream"):
    return [(t, text) for t in range(0, seconds, every)]


def flood(at, count, text="LMFAOOO"):
    return [(at + n % 8, text) for n in range(count)]


def test_a_laughing_flood_is_found_with_the_lead_up_before_it():
    [m] = moments.find(sorted(chatter(3600) + flood(1800, 60)), 3600)
    assert m.start <= 1800 - 45 and m.end >= 1808  # chat laughs after the moment, so look back
    assert m.end - m.start <= moments.LONGEST
    assert m.peak == 1800 and m.reactions == 60


def test_busy_talk_that_is_not_a_reaction_is_not_a_moment():
    assert moments.find(sorted(chatter(3600) + flood(1800, 80, "what song is this")), 3600) == []


def test_a_quiet_stream_has_no_moments():
    assert moments.find([], 3600) == []
    assert moments.find(chatter(3600), 3600) == []


def test_a_spike_is_judged_against_the_chat_around_it():
    """A busy hour must not hide a big reaction in a slow one."""
    busy = [(t, "LOL") for t in range(0, 1800) for _ in range(6)]
    found = moments.find(sorted(busy + chatter(3600)[900:] + flood(3000, 40)), 3600)
    assert found[0].peak == 3000


def test_two_floods_close_together_are_one_moment():
    [m] = moments.find(sorted(chatter(3600) + flood(1800, 60) + flood(1830, 50)), 3600)
    assert m.end >= 1838


def test_moments_come_best_first_and_a_long_stream_gives_more():
    said = chatter(8 * 3600)
    for n in range(40):
        said += flood(600 + n * 700, 30 + n)
    found = moments.find(sorted(said), 8 * 3600)
    assert found[0].score == max(m.score for m in found)
    assert len(found) == moments.MOST
    assert len(moments.find(sorted(m for m in said if m[0] < 3600), 3600)) == 5


def test_a_moment_stays_inside_the_stream():
    first, last = sorted(moments.find(sorted(chatter(3600) + flood(10, 60) + flood(3590, 60)), 3600), key=lambda m: m.start)
    assert first.start == 0 and last.end == 3600


def test_reactions_are_recognised_as_people_type_them():
    for said in ("LMAOOOO", "lol", "😭😭", "KEKW", "hahaha", "💀", "O NAH", "WTFFF", "OMGGG", "?????", "sob", "xqcL OMEGALUL", "HOLY"):
        assert moments.reacts(said), said
    for said in ("hello", "what game", "lollipop", "good stream", "how are you?", "holiday", "", "omelette"):
        assert not moments.reacts(said), said
