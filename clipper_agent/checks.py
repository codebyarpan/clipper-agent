"""Words a person should look at before a clip goes out. A flag never blocks; it asks for a decision."""
from __future__ import annotations

import re

SLURS = re.compile(r"\b(nigg(a|er)s?|fagg?(ot)?s?|retard(ed|s)?|trann(y|ies)|kikes?|chinks?|spics?|pak[iy]s?)\b", re.I)


def flags(text: str) -> list[str]:
    return ["slur"] if SLURS.search(text) else []
