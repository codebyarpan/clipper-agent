"""The words on the picture, as a subtitle file: the title, what is said, and the narration."""
from __future__ import annotations

import textwrap

from .checks import SLURS
from .media import Word

FONT = "Helvetica Neue"
TITLE_WIDTH = 24
GROUP_WORDS, GROUP_LETTERS = 4, 20
PAUSE = 0.7
LIT = r"{\c&H00D7FF&}"  # yellow; subtitle files write colours backwards
PLAIN = r"{\c&HFFFFFF&}"
HEAD = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: Title,{FONT},66,&H00101010,&H00FFFFFF,&H00FFFFFF,-1,3,16,0,5,40,40,0
Style: Said,{FONT},78,&H00FFFFFF,&H00000000,&H00000000,-1,1,7,2,5,60,60,0
Style: Voice,{FONT},58,&H00FFFFFF,&H00602818,&H00602818,-1,3,14,0,5,60,60,0

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _plain(text: str) -> str:
    """Braces and backslashes would be read as styling, so they are swapped. Slurs are covered."""
    text = " ".join(text.replace("\\", "/").replace("{", "(").replace("}", ")").split())
    return SLURS.sub(lambda m: m[0][0] + "*" * (len(m[0]) - 1), text)


def _time(s: float) -> str:
    n = round(max(0, s) * 100)
    return f"{n // 360000}:{n // 6000 % 60:02}:{n // 100 % 60:02}.{n % 100:02}"


def _line(style: str, start: float, end: float, y: int, text: str) -> str:
    return f"Dialogue: 0,{_time(start)},{_time(end)},{style},,0,0,0,,{{\\pos(540,{y})}}{text}\n"


def _groups(words: list[Word]) -> list[list[Word]]:
    out: list[list[Word]] = []
    for w in words:
        g = out[-1] if out else None
        if (g and len(g) < GROUP_WORDS and w.start - g[-1].end < PAUSE and g[-1].text[-1:] not in ".?!"
                and sum(len(x.text) + 1 for x in g) + len(w.text) <= GROUP_LETTERS):
            g.append(w)
        else:
            out.append([w])
    return out


def write(title: str, words: list[Word], voice: list[tuple[float, float, str]], seconds: float, title_y: int, words_y: int,
          moves: list[tuple[float, int, int]] = ()) -> str:
    """`moves` are later times at which the title and the words go to another height."""
    spots = [(0, title_y, words_y), *moves]

    def low(t: float) -> int:
        return next(y for start, _, y in reversed(spots) if start <= max(0, t))
    out = HEAD
    for n, (start, y, _) in enumerate(spots):
        end = spots[n + 1][0] if n + 1 < len(spots) else seconds
        out += _line("Title", start, end, y, r"\N".join(textwrap.wrap(_plain(title), TITLE_WIDTH)[:3]))
    words = [Word(w.start, w.end, _plain(w.text)) for w in words if _plain(w.text)]
    groups = _groups(words)
    for n, g in enumerate(groups):
        after = groups[n + 1][0].start if n + 1 < len(groups) else seconds
        for i, w in enumerate(g):
            end = g[i + 1].start if i + 1 < len(g) else min(after, w.end + 0.4)
            if end > w.start:
                text = " ".join(f"{LIT}{x.text}{PLAIN}" if x is w else x.text for x in g)
                out += _line("Said", w.start, end, low(g[0].start), text)
    for start, end, text in voice:
        out += _line("Voice", start, end, low(start), r"\N".join(textwrap.wrap(_plain(text), 30)))
    return out
