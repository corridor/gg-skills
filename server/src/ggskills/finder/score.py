"""A fit score out of 10 for each suggested skill, so a visitor can compare them at a glance.

    score = 10 × (0.60 × match + 0.25 × place + 0.15 × popularity), to one decimal

- match: how close the skill is in meaning to the task itself (cosine of their bge-small vectors). With this model
  a real task and a real skill land between about 0.55 (unrelated) and 0.80 (made for it), so that range is
  stretched to 0–1.
- place: the finder's own order (it read the skills and the task): 1 for its first pick, then 0.8, then 0.6.
- popularity: the repo's GitHub stars on a log scale: 10 stars is 0.25, 100 is 0.5, 10,000 or more is 1.
"""

import math

WEAK, STRONG = 0.55, 0.80
PLACES = (1.0, 0.8, 0.6)


def match(cosine: float) -> float:
    return min(1.0, max(0.0, (cosine - WEAK) / (STRONG - WEAK)))


def popularity(stars: int) -> float:
    return min(1.0, math.log10(max(0, stars) + 1) / 4)


def fit_score(cosine: float, place: int, stars: int) -> float:
    """`place` counts from 0 for the finder's first pick."""
    p = PLACES[min(place, len(PLACES) - 1)]
    return round(10 * (0.60 * match(cosine) + 0.25 * p + 0.15 * popularity(stars)), 1)
