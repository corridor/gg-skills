import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CorpusSkill:
    source: str
    name: str
    installs: int
    path: str  # INDEX.csv path inside the corpus folder; the skill folder is its parent


def read_corpus(corpus_dir: Path, limit: int | None) -> list[CorpusSkill]:
    with (corpus_dir / "INDEX.csv").open(newline="", encoding="utf-8") as f:
        rows = sorted(csv.DictReader(f), key=lambda r: int(r["leaderboard_rank"]))
    if limit is not None:
        rows = rows[:limit]
    return [CorpusSkill(r["source"], r["skill"], int(r["installs"]), r["path"]) for r in rows]
