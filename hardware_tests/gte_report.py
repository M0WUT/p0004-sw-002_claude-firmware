"""pytest plugin: writes REPORT.html, the human-readable summary of a hardware test run.

Loaded by hardware_tests/conftest.py. Enabled with --gte-report DIR (the pre-commit hook
passes it).
The JUnit file (report.xml) comes from pytest's own --junitxml.

Fixtures fill META (firmware version, board serial, fitted Boards). Anything left unset
is
reported as "unknown". The hook also uses write_not_run() so a skipped run produces the
same
header in the same format.

Each test function is one row of the Tests table. Its "What it checks" text is the first
paragraph of its docstring. A parametrized test's docstring also holds a table of its
cases, whose first column, Case, is the case id; the report shows that table, with each
case's Result and Time added, inside the test's "What it checks".

How a test's docstring is written, for a reader of the report who knows the product but
not the test code:
- The first paragraph says what the test does to the board, then, after a colon, what
  it expects to see: "Sets the power-on count to its maximum, 2147483647, and restarts:
  it still reads 2147483647 instead of wrapping round." One or two sentences, about 200
  characters, with real values where they help. It makes sense without the test's name.
- Issue numbers, open questions and other background go in later paragraphs, which the
  report doesn't show.
- A parametrized test's table follows: | Case | ...its own columns... |, one row per
  case id, saying what each case changes (the value sent, the expected error, the setup
  that matters). Give the cases short ids that read well (ids=[...]). Leave out Result
  and Time: the report adds them. Cells are plain text.
pytest --collect-only --gte-doc-check checks all of this but the wording
(test_harness.py::test_every_test_documented runs it).

The page is also well-formed XML, so that the tests (test_harness.py) can read it.
"""

import datetime
import hashlib
import html
import inspect
import re
import subprocess
import sys
import time
from pathlib import Path

import gte_project

REPORT_NAME = "REPORT.html"
XML_NAME = "report.xml"
JOINED_ROW = "Joined from"  # the row that says a report is a joined one
LEFT_OUT_ROW = "Core tests left out"  # in an Instrument repo (gte_project.py)
# The report files themselves are excluded from the staged/unstaged checks.
_EXCLUDE = [
    f":(exclude)hardware_tests/{REPORT_NAME}",
    f":(exclude)hardware_tests/{XML_NAME}",
]

META: dict = {}
_results: dict = {}
_info: dict = {}  # node id: what the report shows of the test, from report_info()
_start = [0.0]
_waited = [0.0]  # rigs.waited_s already taken off a test's time


def _git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


FIRST_COMMIT = "none (first commit)"
# git's empty tree: what a first commit's changes are relative to
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def diff_hash(root: Path, *revs: str) -> str:
    """The report's "Staged changes": a hash of git diff with revs (--cached for what
    is staged), the report files left out. Full object ids, so that the hash of a
    commit's changes stays the same however long git's abbreviations grow."""
    diff = subprocess.run(
        ["git", "-C", str(root), "diff", "--binary", "--full-index", "--no-color"]
        + ["--no-ext-diff", "--no-textconv", *revs, "--", ".", *_EXCLUDE],
        capture_output=True,
    ).stdout
    return "sha256:" + hashlib.sha256(diff).hexdigest()[:16] if diff else "none"


def commit_state(root: Path, commit: str = "HEAD") -> dict:
    """What git_state() gave just before commit was made, if nothing was left
    unstaged: the report of exactly that commit's code has these rows."""
    parent = _git(root, "rev-parse", "--short=12", f"{commit}^")
    base = f"{commit}^" if parent else EMPTY_TREE
    return {
        "parent": parent or FIRST_COMMIT,
        "staged": diff_hash(root, base, commit),
        "unstaged": "no",
    }


def git_state(root: Path) -> dict:
    """What is about to be committed, relative to the parent commit."""
    parent = _git(root, "rev-parse", "--short=12", "HEAD") or FIRST_COMMIT
    staged_hash = diff_hash(root, "--cached")
    unstaged = bool(_git(root, "diff", "--name-only", "--", ".", *_EXCLUDE)) or bool(
        _git(root, "ls-files", "--others", "--exclude-standard", "--", ".", *_EXCLUDE)
    )
    return {
        "parent": parent,
        "staged": staged_hash,
        "unstaged": "yes" if unstaged else "no",
    }


def hms(seconds: float) -> str:
    """seconds as "1 h 02 min 03 s", leaving out hours, then minutes, while zero."""
    m, s = divmod(round(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h} h {m:02} min {s:02} s" if h else f"{m} min {s:02} s" if m else f"{s} s"


def usage(used: int, total: int) -> str:
    """A Flash or RAM use for the summary: "123,456 / 524,288 B (23.5 %)"."""
    return f"{used:,} / {total:,} B ({100 * used / total:.1f} %)"


def _header(
    root: Path, result: str, duration: float | None, meta: dict | None = None
) -> list[str]:
    g = git_state(root)
    meta = META if meta is None else meta
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = [
        ("Result", result),
        ("Parent commit", g["parent"]),
        ("GTE Core commit", gte_project.core_commit()),
        ("Staged changes", g["staged"]),
        ("Unstaged changes in working tree", g["unstaged"]),
        ("Firmware version", meta.get("firmware_version", "unknown")),
        ("Board serial (STM32 UID)", meta.get("board_serial", "unknown")),
        ("IO Board", meta.get("io_board", "unknown")),
        ("Instrument Board", meta.get("instrument_board", "unknown")),
        ("Run", now),
    ]
    if duration is not None:
        rows.append(("Total test time (not waiting for a rig)", hms(duration)))
    rows += [(k, v) for k, v in meta.get("extra", {}).items()]
    lines = ['<table id="summary">']
    lines += [tr([(escape(k), "th"), escape(str(v))]) for k, v in rows]
    return lines + ["</table>"]


# The SCPI manual's look (p0004-sw-003_scpi-manual-generator, webpage_template): dark,
# orange headings and header rules, tables like its Error Codes table.
STYLE = """
body { margin: 0; font-size: 1rem; line-height: 1.5; background-color: #121212;
  color: #fff; font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI",
  Roboto, "Helvetica Neue", Arial, "Noto Sans", sans-serif; }
.container { max-width: 1280px; margin: 0 auto; padding: 0 .75rem 2rem; }
h1, h2 { font-weight: 700; color: #eee; margin: 0; padding-top: 1.5rem;
  padding-bottom: .5rem; }
h1 { font-size: 2em; border-bottom: 5px solid #e1970c; }
h2 { font-size: 1.5rem; }
table { border-collapse: collapse; margin: .5rem 0; }
th { text-align: left; vertical-align: bottom; border-bottom: 3px solid #e1970c;
  padding: .25rem .5rem; }
td { text-align: left; vertical-align: top; border-bottom: 1px solid #444;
  padding: .25rem .5rem; }
#summary th { color: #e1970c; vertical-align: top; border-bottom: 1px solid #444; }
#tests { width: 100%; }
td table { font-size: .875rem; margin: .5rem 0 0; }
code { font-family: Menlo, Monaco, Consolas, "Liberation Mono", "Courier New",
  monospace; background-color: #2a2a2a; color: #eee; border-radius: .25rem;
  padding: .1rem .3rem; }
.file { display: block; color: #aaa; font-size: .875rem; }
.nowrap { white-space: nowrap; }
.passed { color: #4ac26b; }
.failed, .error, .xpassed { color: #ff7b72; font-weight: 700; }
.skipped, .xfailed { color: #aaa; }
"""


def page(body: list[str]) -> str:
    """The whole report: an HTML page holding these lines of HTML."""
    head = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8"/>',
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>',
        "<title>Hardware test report</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        '<div class="container">',
        "<h1>Hardware test report</h1>",
    ]
    tail = ["</div>", "</body>", "</html>"]
    return "\n".join(head + body + tail) + "\n"


def summary_rows(text: str) -> dict[str, str]:
    """A report's summary table: what was tested, where, and the result."""
    table = text.partition('<table id="summary">')[2].partition("</table>")[0]
    cells = re.findall(r"<tr><th>(.*?)</th><td>(.*?)</td></tr>", table)
    return {html.unescape(k): html.unescape(v) for k, v in cells}


def describe(doc: str | None) -> str:
    """A docstring's first paragraph, as one line of text."""
    return " ".join(inspect.cleandoc(doc or "").split("\n\n")[0].split())


def escape(text: str) -> str:
    """Literal text for an HTML table cell."""
    return html.escape(text, quote=False)


def tr(cells: list, tag: str = "td") -> str:
    """An HTML table row. Each cell is HTML, or (HTML, tag) or (HTML, tag, class)."""
    out = []
    for cell in cells:
        text, kind, cls = (cell, tag, "") if isinstance(cell, str) else (*cell, "")[:3]
        attr = f' class="{cls}"' if cls else ""
        out.append(f"<{kind}{attr}>{text}</{kind}>")
    return "<tr>" + "".join(out) + "</tr>"


SEVERITY = ["error", "failed", "xpassed", "skipped", "xfailed", "passed"]


def worst(outcomes: list) -> str:
    """The outcome a group of results is coloured as."""
    return next((o for o in SEVERITY if o in outcomes), "")


def case_table(doc: str | None) -> tuple[list[str], list[list[str]]] | None:
    """The table of cases in a docstring after its first paragraph: its column names and
    rows of cells, as written."""
    rest = inspect.cleandoc(doc or "").split("\n\n", 1)[1:]
    lines = [ln.strip() for ln in "".join(rest).splitlines()]
    table = [ln for ln in lines if ln.startswith("|")]
    if len(table) < 2:
        return None
    columns, _, *rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in table]
    return columns, rows


def function_of(nodeid: str) -> str:
    """The test function a node id is of: the id without its case."""
    return nodeid.split("[")[0]


def report_info(item) -> dict:
    """What the report shows of a collected test: its function, what it checks, and for
    a parametrized test its case id and the cells of its row in the case table."""
    doc = item.obj.__doc__
    info: dict = {"test": function_of(item.nodeid), "checks": describe(doc)}
    callspec = getattr(item, "callspec", None)
    if callspec is not None:
        info["case"] = callspec.id
        columns, rows = case_table(doc) or ([""], [])
        info["columns"] = columns[1:]
        info["cells"] = next((r[1:] for r in rows if r[0] == callspec.id), [])
    return info


# An issue number such as #68 (not a colour such as #080808), or an open question.
ISSUE_REF = r"#\d{1,4}\b(?![0-9a-f])|open question"


def doc_problems(items: list) -> list[str]:
    """What is wrong with the docstrings of these collected tests, as the report needs
    them: the first paragraph must stand alone, and a parametrized test needs a table of
    exactly its cases."""
    tests: dict[str, list] = {}
    for item in items:
        tests.setdefault(function_of(item.nodeid), []).append(item)
    problems = []
    for test, cases in tests.items():
        doc = cases[0].obj.__doc__
        first = describe(doc)
        problems += [
            f"{test}: the first paragraph refers to {m.group()}"
            for m in re.finditer(ISSUE_REF, first, re.IGNORECASE)
        ]
        if getattr(cases[0], "callspec", None) is not None:
            problems += [f"{test}: {p}" for p in table_problems(doc, cases)]
    return problems


def table_problems(doc: str | None, items: list) -> list[str]:
    """What is wrong with a parametrized test's table of cases."""
    table = case_table(doc)
    if table is None:
        return ["no table of cases"]
    columns, rows = table
    problems = []
    if columns[0] != "Case":
        problems.append(f"the table's first column is {columns[0]}, not Case")
    problems += [
        f"the table has a {c} column, which the report adds"
        for c in ("Result", "Time")
        if c in columns
    ]
    ids = [r[0] for r in rows]
    cases = [i.callspec.id for i in items]
    problems += [f"case {c} has {ids.count(c)} rows" for c in cases if ids.count(c) > 1]
    problems += [
        f"row {r[0]} has {len(r)} cells, not {len(columns)}"
        for r in rows
        if len(r) != len(columns)
    ]
    problems += [f"no row for case {c}" for c in cases if c not in ids]
    problems += [f"row {i} is not a case" for i in ids if i not in cases]
    return problems


def summary(results: dict) -> str:
    counts: dict = {}
    for r in results.values():
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    order = ["passed", "failed", "error", "skipped", "xfailed", "xpassed"]
    return ", ".join(f"{counts[k]} {k}" for k in order if counts.get(k)) or "no tests"


def results_table(results: dict, info: dict) -> list[str]:
    """The Tests table, one row per test function, a parametrized test's cases in a
    table inside what it checks. It is HTML, with no blank line, which would end it.

    info holds report_info() for each node id."""
    tests: dict[str, list[str]] = {}
    for nodeid in results:
        tests.setdefault(info.get(nodeid, {}).get("test", nodeid), []).append(nodeid)
    lines = ["<h2>Tests</h2>", '<table id="tests">']
    lines.append(tr(["Test", "What it checks", "Result", "Time"], "th"))
    for test, nodeids in tests.items():
        first = info.get(nodeids[0], {})
        checks = escape(first.get("checks", ""))
        time_s = sum(results[n]["duration"] for n in nodeids)
        outcomes = [results[n]["outcome"] for n in nodeids]
        if "case" in first:
            outcome = summary({n: results[n] for n in nodeids})
            checks = "\n".join([checks, *case_lines(nodeids, results, info)])
        else:
            outcome = str(outcomes[0])
        file, _, name = test.removeprefix("hardware_tests/").partition("::")
        where = f'<span class="file">{escape(file)}</span><code>{escape(name)}</code>'
        result = (outcome, "td", f"{worst(outcomes)} nowrap")
        lines.append(tr([where, checks, result, (f"{time_s:.2f} s", "td", "nowrap")]))
    return lines + ["</table>"]


def case_lines(nodeids: list[str], results: dict, info: dict) -> list[str]:
    """A parametrized test's table of cases, with each case's result and time."""
    columns = info[nodeids[0]]["columns"]
    lines = ["<table>", tr(["Case", *map(escape, columns), "Result", "Time"], "th")]
    for n in nodeids:
        cells = info[n]["cells"] + [""] * (len(columns) - len(info[n]["cells"]))
        r = results[n]
        row = [escape(c) for c in [info[n]["case"], *cells]]
        result = (str(r["outcome"]), "td", f'{r["outcome"]} nowrap')
        time_s = (f'{r["duration"]:.2f} s', "td", "nowrap")
        lines.append(tr(row + [result, time_s]))
    return lines + ["</table>"]


def joined_report_matches(report_dir: Path, root: Path) -> bool:
    """Whether REPORT.html is a joined one (gte_chunks.py) of the code that is
    staged."""
    path = Path(report_dir) / REPORT_NAME
    if not path.exists() or not (Path(report_dir) / XML_NAME).exists():
        return False
    rows = summary_rows(path.read_text())
    state = git_state(root)
    return (
        JOINED_ROW in rows
        and state["unstaged"] == "no" == rows.get("Unstaged changes in working tree")
        and rows.get("Parent commit") == state["parent"]
        and rows.get("Staged changes") == state["staged"]
    )


def write_not_run(report_dir: Path, root: Path, reason: str) -> Path:
    p = Path(report_dir) / REPORT_NAME
    p.write_text(page(_header(root, f"not run: {reason}", None)))
    return p


def pytest_addoption(parser):
    parser.addoption(
        "--gte-report", metavar="DIR", default=None, help="write REPORT.html into DIR"
    )
    parser.addoption(
        "--gte-doc-check",
        action="store_true",
        help="check the collected tests' docstrings for the report, then stop",
    )


def pytest_sessionstart(session):
    _start[0] = time.time()
    _results.clear()
    _info.clear()
    _waited[0] = 0.0


def pytest_itemcollected(item):
    _info[item.nodeid] = report_info(item)


def pytest_collection_finish(session):
    if not session.config.getoption("--gte-doc-check"):
        return
    import pytest  # here, as the pre-commit hook imports this module without pytest

    problems = doc_problems(session.items)
    if problems:
        pytest.exit(
            f"{len(problems)} docstring problems:\n" + "\n".join(problems),
            returncode=pytest.ExitCode.TESTS_FAILED,
        )
    pytest.exit("docstrings OK", returncode=pytest.ExitCode.OK)


def rig_wait() -> float:
    """How long this run has waited for its rig (rigs.py), 0 if it takes none."""
    rigs = sys.modules.get("rigs")
    return rigs.waited_s if rigs else 0.0


def pytest_runtest_logreport(report):
    r = _results.setdefault(report.nodeid, {"outcome": None, "duration": 0.0})
    # A test that takes the rig waits for it in its setup: the wait isn't its time
    waited = rig_wait() - _waited[0]
    _waited[0] += waited
    r["duration"] += max(report.duration - waited, 0.0)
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
        Path(top) if top else root,
        summary(_results),
        time.time() - _start[0] - rig_wait(),
    )
    lines += results_table(_results, _info)
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / REPORT_NAME).write_text(page(lines))
