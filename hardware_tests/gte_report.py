"""pytest plugin: writes REPORT.md, the human-readable summary of a hardware test run.

Loaded by hardware_tests/conftest.py. Enabled with --gte-report DIR (the pre-commit hook
passes it).
The JUnit file (report.xml) comes from pytest's own --junitxml.

Fixtures fill META (firmware version, board serial, fitted Boards). Anything left unset
is
reported as "unknown". The hook also uses write_not_run() so a skipped run produces the
same
header in the same format.

Each test's "What it checks" text is the first paragraph of its docstring.
"""

import datetime
import hashlib
import inspect
import re
import subprocess
import time
from pathlib import Path

REPORT_NAME = "REPORT.md"
XML_NAME = "report.xml"
JOINED_ROW = "Joined from"  # the row that says a report is a joined one
# The report files themselves are excluded from the staged/unstaged checks.
_EXCLUDE = [
    f":(exclude)hardware_tests/{REPORT_NAME}",
    f":(exclude)hardware_tests/{XML_NAME}",
]

META: dict = {}
_results: dict = {}
_descriptions: dict = {}
_start = [0.0]


def _git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


def git_state(root: Path) -> dict:
    """What is about to be committed, relative to the parent commit."""
    parent = _git(root, "rev-parse", "--short=12", "HEAD") or "none (first commit)"
    staged = subprocess.run(
        ["git", "-C", str(root), "diff", "--cached", "--binary", "--", ".", *_EXCLUDE],
        capture_output=True,
    ).stdout
    staged_hash = (
        "sha256:" + hashlib.sha256(staged).hexdigest()[:16] if staged else "none"
    )
    unstaged = bool(_git(root, "diff", "--name-only", "--", ".", *_EXCLUDE)) or bool(
        _git(root, "ls-files", "--others", "--exclude-standard", "--", ".", *_EXCLUDE)
    )
    return {
        "parent": parent,
        "staged": staged_hash,
        "unstaged": "yes" if unstaged else "no",
    }


def _header(
    root: Path, result: str, duration: float | None, meta: dict | None = None
) -> list[str]:
    g = git_state(root)
    meta = META if meta is None else meta
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = [
        ("Result", result),
        ("Parent commit", g["parent"]),
        ("Staged changes", g["staged"]),
        ("Unstaged changes in working tree", g["unstaged"]),
        ("Firmware version", meta.get("firmware_version", "unknown")),
        ("Board serial (STM32 UID)", meta.get("board_serial", "unknown")),
        ("IO Board", meta.get("io_board", "unknown")),
        ("Instrument Board", meta.get("instrument_board", "unknown")),
        ("Run", now + (f", {duration:.1f} s" if duration is not None else "")),
    ]
    rows += [(k, v) for k, v in meta.get("extra", {}).items()]
    return ["# Hardware test report", "", "| | |", "|---|---|"] + [
        f"| {k} | {v} |" for k, v in rows
    ]


def describe(doc: str | None) -> str:
    """A docstring's first paragraph, as one line of literal text for a Markdown table
    cell."""
    text = " ".join(inspect.cleandoc(doc or "").split("\n\n")[0].split())
    # Entities, as not every Markdown renderer accepts backslash escapes for these.
    for char, entity in (("&", "&amp;"), ("<", "&lt;"), ("|", "&#124;")):
        text = text.replace(char, entity)
    return re.sub(r"([\\`*_\[\]])", r"\\\1", text)


def summary(results: dict) -> str:
    counts: dict = {}
    for r in results.values():
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    order = ["passed", "failed", "error", "skipped", "xfailed", "xpassed"]
    return ", ".join(f"{counts[k]} {k}" for k in order if counts.get(k)) or "no tests"


def results_table(results: dict, descriptions: dict) -> list[str]:
    lines = ["", "## Tests", ""]
    lines += ["| Test | What it checks | Result | Time |", "|---|---|---|---|"]
    for nodeid, r in results.items():
        lines.append(
            f"| `{nodeid}` | {descriptions.get(nodeid, '')} "
            f'| {r["outcome"]} | {r["duration"]:.2f} s |'
        )
    return lines


def joined_report_matches(report_dir: Path, root: Path) -> bool:
    """Whether REPORT.md is a joined one (gte_chunks.py) of the code that is staged."""
    path = Path(report_dir) / REPORT_NAME
    if not path.exists() or not (Path(report_dir) / XML_NAME).exists():
        return False
    rows = {}
    for line in path.read_text().splitlines():
        if line.startswith("## "):
            break
        cells = line.strip("| ").split(" | ")
        if len(cells) == 2:
            rows[cells[0]] = cells[1]
    state = git_state(root)
    return (
        JOINED_ROW in rows
        and state["unstaged"] == "no" == rows.get("Unstaged changes in working tree")
        and rows.get("Parent commit") == state["parent"]
        and rows.get("Staged changes") == state["staged"]
    )


def write_not_run(report_dir: Path, root: Path, reason: str) -> Path:
    lines = _header(root, f"not run: {reason}", None)
    p = Path(report_dir) / REPORT_NAME
    p.write_text("\n".join(lines) + "\n")
    return p


def pytest_addoption(parser):
    parser.addoption(
        "--gte-report", metavar="DIR", default=None, help="write REPORT.md into DIR"
    )


def pytest_sessionstart(session):
    _start[0] = time.time()
    _results.clear()
    _descriptions.clear()


def pytest_itemcollected(item):
    _descriptions[item.nodeid] = describe(item.obj.__doc__)


def pytest_runtest_logreport(report):
    r = _results.setdefault(report.nodeid, {"outcome": None, "duration": 0.0})
    r["duration"] += report.duration
    if report.when == "call" or report.outcome != "passed":
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if report.outcome == "skipped" else "xpassed"
        elif report.when != "call" and report.outcome == "failed":
            outcome = "error"
        else:
            outcome = report.outcome
        if r["outcome"] in (None, "passed"):
            r["outcome"] = outcome


def pytest_sessionfinish(session, exitstatus):
    out = session.config.getoption("--gte-report")
    if not out:
        return
    root = Path(str(session.config.rootpath))
    top = _git(root, "rev-parse", "--show-toplevel")
    lines = _header(
        Path(top) if top else root, summary(_results), time.time() - _start[0]
    )
    lines += results_table(_results, _descriptions)
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / REPORT_NAME).write_text("\n".join(lines) + "\n")
