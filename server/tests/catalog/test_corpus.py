from pathlib import Path

from ggskills.catalog.corpus import read_corpus

CSV = """leaderboard_rank,source,skill,installs,path
1,a/one,s1,300,skills/a__one/s1/SKILL.md
2,b/two,s2,200,skills/b__two/s2/SKILL.md
3,c/three,s3,100,skills/c__three/s3/SKILL.md
"""


def test_read_corpus_order_and_limit(tmp_path: Path):
    (tmp_path / "INDEX.csv").write_text(CSV)
    rows = read_corpus(tmp_path, 2)
    assert [(r.source, r.name, r.installs) for r in rows] == [("a/one", "s1", 300), ("b/two", "s2", 200)]
    assert len(read_corpus(tmp_path, None)) == 3
