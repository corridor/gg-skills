from pathlib import Path

import pytest

from ggskills.db.models import RoundAttempt, RoundProblem
from ggskills.rounds.agent import agent_prompt, repo_files, save_back
from ggskills.rounds.grading import command_for, parse_junit, stage_of, summarize
from ggskills.rounds.store import MAX_TOTAL_BYTES, ProblemError, bad_path, read_problem
from ggskills.rounds.worker import next_unlocked

PYTEST_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" errors="1" failures="1" skipped="0" tests="4" time="0.1">
<testcase classname="tests.test_ledger" name="test_balance" file="tests/test_ledger.py" line="3" time="0.002"/>
<testcase classname="test_stage1_refunds" name="test_partial_refund_counts_once"
  file="_grader/stage1/test_stage1_refunds.py" line="9" time="0.010">
  <failure message="AssertionError: assert 1500 == 1000">def test_partial_refund_counts_once():
&gt;       assert ledger.balance() == 1000</failure></testcase>
<testcase classname="test_stage2_split" name="test_split" file="_grader/stage2/test_stage2_split.py" time="0.001"/>
<testcase classname="" name="_grader.stage2.test_stage2_more" time="0.0">
  <error message="collection failure">ImportError: cannot import name 'split'</error></testcase>
</testsuite></testsuites>"""

NODE_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="bucket">
    <testcase name="refills once" time="0.002210" classname="test" file="/workspace/tests/bucket.test.ts"/>
  </testsuite>
  <testcase name="honours retry-after" time="0.001795" classname="test"
    file="/workspace/_grader/stage1/stage1-retry.test.ts" failure="Expected values to be strictly equal">
    <failure type="testCodeFailure" message="Expected values to be strictly equal:&#10;&#10;3 !== 4">stack</failure>
  </testcase>
</testsuites>"""


def test_pytest_report_is_read_per_test_and_part():
    tests = parse_junit(PYTEST_XML)
    assert [(t.name, t.stage, t.status) for t in tests] == [
        ("test_balance", 0, "pass"),
        ("test_partial_refund_counts_once", 1, "fail"),
        ("test_split", 2, "pass"),
        ("_grader.stage2.test_stage2_more", 2, "error"),
    ]
    assert tests[1].message == "AssertionError: assert 1500 == 1000"
    assert "ledger.balance()" in tests[1].details
    assert tests[1].duration_ms == 10


def test_node_report_paths_are_made_relative():
    tests = parse_junit(NODE_XML)
    assert [(t.name, t.file, t.stage, t.status) for t in tests] == [
        ("refills once", "tests/bucket.test.ts", 0, "pass"),
        ("honours retry-after", "_grader/stage1/stage1-retry.test.ts", 1, "fail"),
    ]
    assert tests[1].message.startswith("Expected values to be strictly equal")


def test_unreadable_report_raises():
    with pytest.raises(ValueError):
        parse_junit(b"<testsuites><testcase")


def test_stage_of_finds_the_part_anywhere():
    assert stage_of("tests/test_x.py") == 0
    assert stage_of("_grader/stage3/test_y.py") == 3
    assert stage_of("", "_grader.stage12.test_z") == 12


def test_summary_counts_each_part_and_fails_a_part_with_no_tests():
    tests = parse_junit(PYTEST_XML)
    summary = summarize(tests, ["Fix it", "Split it", "Speed it up"], 3)
    assert summary["stages"] == [
        {"stage": 0, "title": "Existing tests", "passed": 1, "total": 1},
        {"stage": 1, "title": "Fix it", "passed": 0, "total": 1},
        {"stage": 2, "title": "Split it", "passed": 1, "total": 2},
        {"stage": 3, "title": "Speed it up", "passed": 0, "total": 0},
    ]
    assert summary["passed"] is False
    only_own = summarize([t for t in tests if t.stage == 0], ["Fix it"], 0)
    assert only_own["passed"] is True


def test_command_adds_hidden_tests_only_on_submit():
    assert command_for("python", hidden=False)[-1] == "tests"
    assert command_for("python", hidden=True)[-2:] == ["tests", "_grader"]
    assert command_for("typescript", hidden=True)[-2:] == ["tests/**/*.test.ts", "_grader/**/*.test.ts"]
    with pytest.raises(ValueError):
        command_for("cobol", hidden=False)


def test_passing_a_submission_opens_the_next_part():
    assert next_unlocked(1, 1, 3) == 2
    assert next_unlocked(2, 2, 3) == 3
    assert next_unlocked(3, 3, 3) == 3
    assert next_unlocked(3, 1, 3) == 3


@pytest.mark.parametrize(
    "path",
    ["", "/etc/passwd", "../x", "a/../b", "a//b", "./a", "a\\b", "a/", "x" * 201, "a/./b"],
)
def test_bad_paths_are_refused(path):
    assert bad_path(path)


def test_good_paths_are_allowed():
    assert not bad_path("src/ledger/refunds.py")
    assert not bad_path(".gitignore")


def test_only_repo_text_files_come_back_from_an_agent():
    left = {
        "src/a.py": "print(1)\n",
        "src/__pycache__/a.cpython-311.pyc": "",
        ".pytest_cache/v/cache": "{}",
        "node_modules/x/index.js": "",
        "../outside.py": "x",
        "data.bin": "a\x00b",
        "notes.md": "hi",
    }
    assert repo_files(left) == {"src/a.py": "print(1)\n", "notes.md": "hi"}


def _attempt(files):
    return RoundAttempt(files=files, unlocked=1)


def test_what_the_agent_left_becomes_the_files_unless_it_cannot():
    attempt = _attempt({"a.py": "1", "deep/b.py": "2"})
    assert save_back(attempt, {"a.py": "3"}, complete=True)
    assert attempt.files == {"a.py": "3"}

    # more files than gg-login lists: the ones it didn't reach aren't taken as deleted
    attempt = _attempt({"a.py": "1", "deep/b.py": "2"})
    assert save_back(attempt, {"a.py": "3"}, complete=False)
    assert attempt.files == {"a.py": "3", "deep/b.py": "2"}

    # nor are the visitor's own files where the CLI keeps its files, which gg-login leaves out
    attempt = _attempt({"a.py": "1", ".claude/settings.json": "{}"})
    assert save_back(attempt, {"b.py": "2"}, complete=True)
    assert attempt.files == {"b.py": "2", ".claude/settings.json": "{}"}

    # an empty workspace wasn't read right, and one over a round's size can't be kept
    for left, kept in (({}, True), ({"a.py": "x" * (MAX_TOTAL_BYTES + 1)}, False)):
        attempt = _attempt({"a.py": "1"})
        assert save_back(attempt, left, complete=True) is kept
        assert attempt.files == {"a.py": "1"}


def test_a_fresh_session_is_told_what_was_said_before():
    problem = RoundProblem(title="T", language="python", statement="S.", stages=[{"title": "Fix it", "body": "B."}])
    prompt = agent_prompt(problem, 1, "Now fix it", [("Why?", "One key for both."), ("Sure?", "y" * 9000)])
    assert "Developer: Why?\nYou: One key for both." in prompt
    assert len(prompt) < 4000
    assert prompt.endswith("## The developer's message\nNow fix it")


def _problem(tmp_path: Path, yaml_text: str) -> Path:
    folder = tmp_path / "ledger-refunds"
    (folder / "repo" / "ledger").mkdir(parents=True)
    (folder / "repo" / "ledger" / "core.py").write_text("X = 1\n")
    (folder / "repo" / "__pycache__").mkdir()
    (folder / "repo" / "__pycache__" / "junk.pyc").write_bytes(b"\x00")
    (folder / "stage1").mkdir()
    (folder / "stage1" / "test_stage1.py").write_text("def test_x(): pass\n")
    (folder / "solution").mkdir()
    (folder / "solution" / "secret.py").write_text("ANSWER = 42\n")
    (folder / "problem.yaml").write_text(yaml_text)
    return folder


GOOD_YAML = """
slug: ledger-refunds
title: Ledger refunds
difficulty: medium
language: python
tags: [Bug fix]
summary: Fix a refund bug.
statement: |
  A ledger.
stages:
  - title: Fix it
    body: |
      It's broken.
"""


def test_a_problem_folder_is_read_without_its_solution(tmp_path):
    spec = read_problem(_problem(tmp_path, GOOD_YAML))
    assert spec.slug == "ledger-refunds"
    assert spec.files == {"ledger/core.py": "X = 1\n"}
    assert spec.stages == [{"title": "Fix it", "body": "It's broken."}]
    assert spec.stage_tests == [{"test_stage1.py": "def test_x(): pass\n"}]
    assert spec.tags == ["Bug fix"]


FROM_TINYDB = """
interview: {company: Stripe, round: Bug squash, minutes: 45}
source: {name: TinyDB, url: "https://github.com/msiemens/tinydb", license: MIT, stars: 7591}
"""


def test_a_problem_says_which_interview_it_is_like_and_whose_code_it_is(tmp_path):
    spec = read_problem(_problem(tmp_path, GOOD_YAML + FROM_TINYDB))
    assert spec.interview == {"company": "Stripe", "round": "Bug squash", "minutes": 45}
    assert spec.source == {
        "name": "TinyDB",
        "url": "https://github.com/msiemens/tinydb",
        "license": "MIT",
        "stars": 7591,
    }


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        (", minutes: 45", "", "interview needs company, round, minutes"),
        ("minutes: 45", "minutes: about an hour", "interview.minutes must be a whole number"),
        ("minutes: 45", "minutes: 45, reports: 15", "both reports and url"),
        (", license: MIT", "", "source needs name, url, license"),
        ("https://github", "http://github", "source.url must be an https link"),
        ("stars: 7591", "forks: 1", "source has unknown keys: forks"),
    ],
)
def test_a_problem_with_a_wrong_interview_or_source_is_refused(tmp_path, old, new, why):
    with pytest.raises(ProblemError, match=why):
        read_problem(_problem(tmp_path, GOOD_YAML + FROM_TINYDB.replace(old, new)))


@pytest.mark.parametrize(
    ("language", "command"), [("python", "python3 -m pytest"), ("typescript", "node --test 'tests/**/*.test.ts'")]
)
def test_the_agent_is_told_how_to_run_the_tests(language, command):
    problem = RoundProblem(title="T", language=language, statement="S.", stages=[{"title": "Fix it", "body": "B."}])
    prompt = agent_prompt(problem, 1, "Help")
    assert f"`{command}` runs the tests" in prompt
    assert "## Fix it\nB." in prompt and "Part 1" not in prompt


def test_a_problem_with_a_missing_part_is_refused(tmp_path):
    folder = _problem(tmp_path, GOOD_YAML + "  - title: Extend it\n    body: Add a thing.\n")
    with pytest.raises(ProblemError, match="stage 2"):
        read_problem(folder)


def test_a_problem_in_an_unknown_language_is_refused(tmp_path):
    with pytest.raises(ProblemError, match="language"):
        read_problem(_problem(tmp_path, GOOD_YAML.replace("python", "ruby")))
