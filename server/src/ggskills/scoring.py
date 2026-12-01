import math
from dataclasses import dataclass
from typing import Literal

RANK_MIN_RESULTS = 20


@dataclass(frozen=True)
class Score:
    n: int
    wins: int
    ties: int
    rate: float
    low: float
    high: float


def score(wins: int, ties: int, n: int, z: float = 1.96) -> Score:
    """Win rate of a skill against no-skill, with a Wilson interval clamped to [0, 1]."""
    if n == 0:
        return Score(n=0, wins=0, ties=0, rate=0.5, low=0.0, high=1.0)
    p = (wins + 0.5 * ties) / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return Score(
        n=n,
        wins=wins,
        ties=ties,
        rate=p,
        low=max(0.0, center - margin),
        high=min(1.0, center + margin),
    )


def verdict(s: Score) -> Literal["helps", "unclear", "hurts"]:
    if s.low > 0.5:
        return "helps"
    if s.high < 0.5:
        return "hurts"
    return "unclear"
