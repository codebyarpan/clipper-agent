"""Where chat suddenly floods with laughing or shock. Those are the parts of a stream worth listening to."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from statistics import median

BIN = 10          # seconds
AROUND = 30       # bins on each side that count as "usual"
STRONG = 3.0      # how far above usual a flood must be
FEWEST = 8        # reactions in one bin
JOIN = 45         # floods this close are one moment
LEAD, TAIL = 75, 12  # chat reacts late, and the setup comes before the laugh
LONGEST = 170
MOST, AN_HOUR = 20, 5

LAUGH = r"l+o+l+(ol)*|l+u+l+w*|l+m+f*a+o+|lo+|rofl|(ha){2,}h?|(he){3,}|\w*(omegalul|kekw?|lulw?|lol)|icant|sob|ded|skull"
SHOCK = r"o+m+g+|w+t+f+|(o+h* )?n+a+h+|no+ way|yo{2,}|ho+ly+|wha+t{2,}|a+yo+|monka\w*|\?{2,}|oh? no+|bro{2,}"
WORDS = re.compile(rf"(?<!\w)({LAUGH}|{SHOCK})(?!\w)", re.I)
FACES = re.compile("[😭😂🤣💀☠😱🤯😳]")


def reacts(text: str) -> bool:
    return bool(FACES.search(text) or WORDS.search(text))


@dataclass(frozen=True)
class Moment:
    start: float
    end: float
    peak: float      # when the biggest flood began
    score: float
    reactions: int   # in the biggest 10 seconds
    usual: float     # reactions in a normal 10 seconds around then
    chat: str        # what was typed most


def find(messages: list[tuple[int, str]], seconds: float) -> list[Moment]:
    bins: dict[int, list[str]] = {}
    for at, text in messages:
        if reacts(text):
            bins.setdefault(int(at // BIN), []).append(text.strip())
    count = int(seconds // BIN) + 1
    sizes = [len(bins.get(n, ())) for n in range(count)]
    spikes = []
    for n, size in enumerate(sizes):
        usual = median(sizes[max(0, n - AROUND):n + AROUND + 1])
        score = (size - usual) / (usual + 4) ** 0.5
        if size >= FEWEST and score >= STRONG:
            spikes.append((score, n, usual))
    groups: list[list[tuple[float, int, float]]] = []
    for spike in sorted(spikes, key=lambda s: s[1]):
        if groups and (spike[1] - groups[-1][-1][1]) * BIN <= JOIN and (spike[1] - groups[-1][0][1] + 1) * BIN + LEAD + TAIL <= LONGEST:
            groups[-1].append(spike)
        else:
            groups.append([spike])
    found = []
    for g in groups:
        score, top, usual = max(g)
        typed = Counter(t.lower().replace("\u034f", "").strip()[:24] for _, n, _ in g for t in bins[n])
        found.append(Moment(max(0, g[0][1] * BIN - LEAD), min(seconds, (g[-1][1] + 1) * BIN + TAIL), top * BIN, round(score, 1),
                            sizes[top], usual, ", ".join(f"{t} x{c}" for t, c in typed.most_common(6))))
    limit = min(MOST, max(5, round(seconds / 3600 * AN_HOUR)))
    return sorted(found, key=lambda m: -m.score)[:limit]
