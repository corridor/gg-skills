"""Grades a repo round: runs its tests in a fresh sandbox and reads their JUnit report.

`run` runs the repo's own tests; `submit` adds the hidden tests of the parts open to the visitor, written to
`_grader/stageN/` only in the sandbox that grades them, so neither the visitor nor an agent ever sees their files.
"""

import logging
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

from ggskills.sandbox.base import SandboxError, SandboxProvider, SandboxTimeout

log = logging.getLogger(__name__)

WORKSPACE = "/workspace"
GRADER_DIR = "_grader"
REPORT_DIR = "/tmp/ggr"
REPORT = f"{REPORT_DIR}/report.xml"
TIMEOUT_S = 90.0
OUTPUT_CHARS = 64_000
MESSAGE_CHARS = 600
DETAILS_CHARS = 4_000
REPORT_BYTES = 5_000_000
# what the visible tests are called in a submission's summary
OWN_TESTS = "Existing tests"
ENV = {"PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1", "CI": "1"}

Language = Literal["python", "typescript"]
Status = Literal["pass", "fail", "error", "skip"]

_STAGE = re.compile(rf"{GRADER_DIR}[./\\]stage(\d+)[./\\]")


@dataclass(frozen=True)
class TestResult:
    name: str
    file: str
    # 0 for the repo's own tests, N for part N's hidden tests
    stage: int
    status: Status
    message: str = ""
    details: str = ""
    duration_ms: int = 0


@dataclass(frozen=True)
class Graded:
    results: dict[str, Any]
    output: str
    passed: bool


def command_for(language: str, *, hidden: bool) -> list[str]:
    """The command that runs the tests from the repo root, writing a JUnit report to REPORT."""
    if language == "python":
        targets = ["tests", GRADER_DIR] if hidden else ["tests"]
        return [
            "python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--import-mode=importlib",
            "-o", "pythonpath=.", "--color=no", "-o", "junit_family=xunit1", f"--junitxml={REPORT}", *targets,
        ]  # fmt: skip
    if language == "typescript":
        targets = ["tests/**/*.test.ts", *([f"{GRADER_DIR}/**/*.test.ts"] if hidden else [])]
        return [
            "node", "--test", "--test-reporter=spec", "--test-reporter-destination=stdout",
            "--test-reporter=junit", f"--test-reporter-destination={REPORT}", *targets,
        ]  # fmt: skip
    raise ValueError(f"unknown language {language!r}")


def stage_of(*where: str) -> int:
    for text in where:
        match = _STAGE.search(text.replace("\\", "/") + "/")
        if match:
            return int(match.group(1))
    return 0


def _relative(path: str) -> str:
    prefix = WORKSPACE + "/"
    return path[len(prefix) :] if path.startswith(prefix) else path


def _ms(raw: str | None) -> int:
    try:
        return max(0, round(float(raw or 0) * 1000))
    except ValueError:
        return 0


def parse_junit(xml: bytes) -> list[TestResult]:
    """Every test case in a pytest (xunit1) or node:test JUnit report. Raises ValueError if it isn't one."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise ValueError(f"unreadable test report: {e}") from e
    results: list[TestResult] = []
    for case in root.iter("testcase"):
        name = case.get("name", "")
        classname = case.get("classname", "")
        file = _relative(case.get("file", ""))
        status: Status = "pass"
        message = details = ""
        for child, kind in (("failure", "fail"), ("error", "error"), ("skipped", "skip")):
            found = case.find(child)
            if found is not None:
                status = kind  # type: ignore[assignment]
                message = (found.get("message") or "").strip()
                details = (found.text or "").strip()
                break
        else:
            if case.get("failure"):  # node puts the message on the case too
                status, message = "fail", case.get("failure", "").strip()
        if not file and classname:
            file = classname.replace(".", "/") + ".py" if "/" not in classname else classname
        results.append(
            TestResult(
                name=name,
                file=file,
                stage=stage_of(file, classname, name),
                status=status,
                message=message[:MESSAGE_CHARS],
                details=details[:DETAILS_CHARS],
                duration_ms=_ms(case.get("time")),
            )
        )
    return results


def summarize(tests: Sequence[TestResult], stage_titles: Sequence[str], graded: int) -> dict[str, Any]:
    """Pass counts for the repo's own tests and each graded part. A part with no test in the report (its file didn't
    even load) counts as failed, so it can't pass by accident."""
    stages: list[dict[str, Any]] = []
    for stage in range(0, graded + 1):
        mine = [t for t in tests if t.stage == stage]
        passed = sum(t.status in ("pass", "skip") for t in mine)
        title = OWN_TESTS if stage == 0 else stage_titles[stage - 1]
        stages.append({"stage": stage, "title": title, "passed": passed, "total": len(mine)})
    ok = all(s["passed"] == s["total"] for s in stages) and all(s["total"] > 0 for s in stages if s["stage"] > 0)
    return {"stages": stages, "passed": ok}


def _clip(text: str) -> str:
    return text if len(text) <= OUTPUT_CHARS else "…\n" + text[-OUTPUT_CHARS:]


async def grade(
    provider: SandboxProvider,
    *,
    language: str,
    files: Mapping[str, str],
    stage_tests: Sequence[Mapping[str, str]],
    stage_titles: Sequence[str],
    timeout_s: float = TIMEOUT_S,
) -> Graded:
    """Runs the tests: the repo's own, plus each of `stage_tests` (part 1 first) when given. Never raises for what the
    code under test does; raises SandboxError only when the sandbox itself fails."""
    hidden = len(stage_tests) > 0
    writes = {
        f"{WORKSPACE}/{path}": text.encode()
        for path, text in files.items()
        # the visitor's own files can't stand in for, or sit among, the hidden tests
        if not (hidden and (path == GRADER_DIR or path.startswith(GRADER_DIR + "/")))
    }
    for n, tests in enumerate(stage_tests, start=1):
        writes.update({f"{WORKSPACE}/{GRADER_DIR}/stage{n}/{path}": text.encode() for path, text in tests.items()})
    argv = ["sh", "-c", f'mkdir -p {REPORT_DIR} && exec "$@"', "sh", *command_for(language, hidden=hidden)]

    box = await provider.create()
    started = time.monotonic()
    lines: list[str] = []
    size = 0
    timed_out = False
    try:
        if writes:
            await box.write_files(writes)
        try:
            async for line in box.exec_lines(argv, env=ENV, cwd=WORKSPACE, timeout_s=timeout_s):
                if size < OUTPUT_CHARS * 2:
                    lines.append(line)
                    size += len(line) + 1
        except SandboxTimeout:
            timed_out = True
        stderr = box.last_stderr.strip()
        report = None if timed_out else (await box.collect_files(REPORT_DIR, max_files=4)).get("report.xml")
    finally:
        try:
            await box.close()
        except SandboxError as e:
            log.warning("closing grading sandbox %s failed: %s", box.id, e)
    duration_ms = round((time.monotonic() - started) * 1000)
    output = _clip("\n".join(lines) + (f"\n{stderr}" if stderr else ""))

    error: str | None = None
    tests: list[TestResult] = []
    if timed_out:
        error = f"The tests took longer than {round(timeout_s)} seconds and were stopped."
    elif report is None or len(report) > REPORT_BYTES:
        error = "The tests didn't run. The output below says why."
    else:
        try:
            tests = parse_junit(report)
        except ValueError:
            error = "The test report couldn't be read. The output below may say why."
    summary = summarize(tests, stage_titles, len(stage_tests))
    passed = error is None and summary["passed"]
    results = {
        "tests": [asdict(t) for t in tests],
        "stages": summary["stages"],
        "passed": passed,
        "duration_ms": duration_ms,
        "error": error,
    }
    return Graded(results=results, output=output, passed=passed)
