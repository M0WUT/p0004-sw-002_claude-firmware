"""pytest plugin: the suite in chunks, each run by itself, and one report of them all
(issue #67). Loaded by conftest.py.

Every test has exactly one chunk mark, pytest.mark.<name><number>: the Service it most
exercises (core1, web1, ...), basic for what everything rests on, or integration for
what is about several Services at once. Collecting a test with none, or two, fails.
A new test goes in its Service's last chunk while that chunk stays under TARGET_MIN
(45 min, its time in the last full run plus the new tests'); only past that does it
start the next number.

    pytest hardware_tests --gte-chunk web1      runs that chunk and saves its result
    pytest hardware_tests --gte-merge           joins the results into REPORT.html and
                                                report.xml

A result is of the code it ran on: the parent commit and the staged changes, with
nothing unstaged, checked at the start and the end. The merge takes each chunk's latest
complete result and refuses unless they are all of the code as it is now, with one
firmware version and one set of options, and hold every collected test exactly once.
Boards may differ: chunks can run on several rigs at once.

Results are in hardware_tests/logs/chunks (not in git); --gte-results=DIR adds another
directory, such as another checkout's.

An attempt that was cut short is kept too, and the report lists every attempt, so
running one again until it passes shows.

In an Instrument repo (gte_project.py) the whole suite is Core's tests, without those
marked test_app, and the Instrument's own, in chunks instrument1, instrument2, ...:
    pytest core/hardware_tests hardware_tests --gte-chunk instrument1
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import gte_project
import gte_report

NAMES = (
    "basic",
    "integration",
    "core",
    "network",
    "web",
    "display",
    "ui",
    "thermal",
    "power",
    "storage",
    "usb_device",
    "usb_host",
    "scpi",
    "home_assistant",
    "application",
    "oss_licences",
    "instrument",  # an Instrument repo's own tests
)
CHUNK_RE = re.compile(rf"(?:{'|'.join(NAMES)})[1-9]")
TARGET_MIN = 45  # for a chunk as tests are added to it (see the docstring)
LIMIT_MIN = 58  # split it; a full wait for a rig and then a run must be under 2 h
COMPLETE, CUT_SHORT, CODE_CHANGED = "complete", "cut short", "the code changed"


class Run:
    """This run of a chunk, as it is saved."""

    def __init__(self, config, name: str):
        self.config, self.name = config, name
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.path = results_dir() / f"{name}-{stamp}-{os.getpid()}.json"
        self.xml = self.path.with_suffix(".xml")
        self.state = code_state()
        self.started = time.time()
        self.record: dict = {
            "chunk": name,
            "status": CUT_SHORT,  # until it ends well
            "started": self.started,
            "state": self.state,
            "options": options(config),
        }

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.record, indent=1))


_run: list[Run] = []


def results_dir() -> Path:
    return gte_project.TESTS / "logs/chunks"


def repo() -> Path:
    return gte_project.PROJECT


def code_state() -> dict:
    return gte_report.git_state(repo())


def options(config) -> dict:
    """What changes which tests count, and so must be the same for every chunk."""
    names = ("manual", "require_io_board", "require_instrument_board")
    return {n: bool(config.getoption(n, False)) for n in names}


def chunk_marks(item) -> list[str]:
    return [m.name for m in item.iter_markers() if CHUNK_RE.fullmatch(m.name)]


def pytest_addoption(parser):
    parser.addoption(
        "--gte-chunk", metavar="NAME", help="run one chunk and save its result"
    )
    parser.addoption(
        "--gte-merge",
        action="store_true",
        help="join the chunks' results into one report (runs no test)",
    )
    parser.addoption(
        "--gte-results",
        metavar="DIR",
        action="append",
        default=[],
        help="with --gte-merge: results from another directory too",
    )


def whole_suite_only(config):
    """A chunk is the whole of its mark, and a merge is of the whole suite."""
    for name, option in (
        ("-k", "keyword"),
        ("-m", "markexpr"),
        ("--no-flash", "no_flash"),
        ("-x or --maxfail", "maxfail"),
        ("--deselect", "deselect"),
        ("--ignore", "ignore"),
        ("--ignore-glob", "ignore_glob"),
        ("--last-failed", "lf"),
        ("--stepwise", "stepwise"),
        ("--collect-only", "collectonly"),
        ("--gte-fuzz-cases", "gte_fuzz_cases"),
    ):
        if config.getoption(option, None):
            raise pytest.UsageError(f"--gte-chunk and --gte-merge don't take {name}")
    if config.getoption("gte_fuzz_scale", 1) != 1:
        raise pytest.UsageError(
            "--gte-chunk and --gte-merge don't take --gte-fuzz-scale"
        )
    base = Path(str(config.invocation_params.dir))
    if [(base / a).resolve() for a in config.args] != gte_project.test_dirs():
        dirs = " ".join(str(d.relative_to(repo())) for d in gte_project.test_dirs())
        raise pytest.UsageError(
            f"--gte-chunk and --gte-merge need the whole suite: pytest {dirs}"
        )
    if config.rootpath != repo():  # every test's name starts from there
        raise pytest.UsageError(f"run this from {repo()} (and write --gte-results=DIR)")


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    for name in NAMES:
        for n in range(1, 10):
            config.addinivalue_line("markers", f"{name}{n}: a chunk (gte_chunks.py)")
    _run.clear()
    chunk, merge = config.getoption("--gte-chunk"), config.getoption("--gte-merge")
    if chunk and merge:
        raise pytest.UsageError("--gte-chunk or --gte-merge, not both")
    if not chunk and not merge:
        return
    whole_suite_only(config)
    state = code_state()
    if state["unstaged"] != "no":
        raise pytest.UsageError(
            "unstaged or untracked changes: stage them, so that what is tested is what "
            "the staged-changes hash says"
        )
    if chunk:
        if not CHUNK_RE.fullmatch(chunk):
            raise pytest.UsageError(f"no such chunk: {chunk}")
        run = Run(config, chunk)
        _run.append(run)
        config.option.xmlpath = str(run.xml)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    if gte_project.INSTRUMENT:
        # Core's tests that need the test Application (gte_fixtures.uses_test_app)
        left_out = [i for i in items if i.get_closest_marker("test_app")]
        if left_out:
            config.hook.pytest_deselected(items=left_out)
            items[:] = [i for i in items if not i.get_closest_marker("test_app")]
            gte_report.META.setdefault("extra", {})[
                gte_report.LEFT_OUT_ROW
            ] = f"{len(left_out)}: they need the test Application (marked test_app)"
    ours = [
        i
        for i in items
        if any(i.path.is_relative_to(d) for d in gte_project.test_dirs())
    ]
    bad = [
        f"{i.nodeid}: {', '.join(marks) or 'none'}"
        for i in ours
        if len(marks := chunk_marks(i)) != 1
    ]
    if bad:
        _run.clear()
        raise pytest.UsageError(
            "a test needs exactly one chunk mark (gte_chunks.py), but has:\n"
            + "\n".join(bad[:20])
        )
    if _run:
        run = _run[0]
        mine = [i for i in items if chunk_marks(i) == [run.name]]
        if not mine:
            _run.clear()  # nothing to save
            raise pytest.UsageError(f"no test is in chunk {run.name}")
        config.hook.pytest_deselected(items=[i for i in items if i not in mine])
        items[:] = mine


def pytest_collection_finish(session):
    if _run:
        _run[0].record["collected"] = [i.nodeid for i in session.items]
        _run[0].save()


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    if not session.config.getoption("--gte-merge"):
        return None
    if session.testsfailed:
        return None  # collection errors, which pytest reports
    try:
        text = merge(session.config, session.items)
    except Refused as e:
        pytest.exit(f"not joined: {e}", returncode=pytest.ExitCode.USAGE_ERROR)
    print(f"\n{text}")
    return True


def pytest_sessionfinish(session, exitstatus):
    if not _run or "collected" not in _run[0].record:
        return
    run = _run[0]
    rigs = sys.modules.get("rigs")
    rig = rigs.current() if rigs else None
    waited = rigs.waited_s if rigs else 0.0
    record = run.record
    record["meta"] = gte_report.META
    record["rig"] = rig.stlink if rig else "none"
    record["duration"] = time.time() - run.started - waited
    record["results"] = {
        nodeid: {**r, **gte_report._info.get(nodeid, {})}
        for nodeid, r in gte_report._results.items()
    }
    ended = exitstatus in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED)
    if ended and list(record["results"]) == record["collected"]:
        same = code_state() == run.state
        record["status"] = COMPLETE if same else CODE_CHANGED
    run.save()


def pytest_terminal_summary(terminalreporter):
    if _run and "results" in _run[0].record:
        r = _run[0].record
        terminalreporter.write_line(
            f"chunk {r['chunk']}: {r['status']}, {r['duration'] / 60:.1f} min, "
            f"saved in {_run[0].path}"
        )


# ---------------------------------------------------------------------- joining


class Refused(Exception):
    pass


def load(directories: list[Path]) -> list[dict]:
    """Every saved attempt, oldest first."""
    found = []
    for d in directories:
        if not d.is_dir():
            raise Refused(f"no directory {d}")
        for p in d.glob("*.json"):
            record = json.loads(p.read_text())
            record["xml"] = p.with_suffix(".xml")
            found.append(record)
    return sorted(found, key=lambda r: r["started"])


def counts(record: dict) -> str:
    return gte_report.summary(record["results"]) if "results" in record else "-"


def choose(
    attempts: list[dict], state: dict, needed: set[str]
) -> dict[str, list[dict]]:
    """Each needed chunk's attempts on this code, the one that counts (the latest
    complete one) last."""
    chosen: dict[str, list[dict]] = {}
    problems = []
    for name in sorted(needed):
        mine = [a for a in attempts if a["chunk"] == name]
        here = [
            a
            for a in mine
            if all(a["state"][k] == state[k] for k in ("parent", "staged"))
        ]
        complete = [a for a in here if a["status"] == COMPLETE]
        if not mine:
            problems.append(f"{name} has not been run")
        elif not here:
            problems.append(
                f"{name} was run on other code (parent {mine[-1]['state']['parent']}, "
                f"staged {mine[-1]['state']['staged']})"
            )
        elif not complete:
            problems.append(f"{name} has no complete run: {here[-1]['status']}")
        else:
            chosen[name] = [a for a in here if a is not complete[-1]] + [complete[-1]]
    if problems:
        raise Refused("; ".join(problems))
    return chosen


def check(chosen: dict[str, list[dict]], collected: list[str]):
    last = {name: attempts[-1] for name, attempts in chosen.items()}
    for what, of in (
        ("options", lambda r: json.dumps(r["options"])),
        ("firmware versions", lambda r: r["meta"].get("firmware_version")),
    ):
        seen = {n: of(r) for n, r in last.items() if of(r)}
        if len(set(seen.values())) > 1:
            raise Refused(f"different {what}: {seen}")
    for name, r in last.items():
        if r["duration"] > LIMIT_MIN * 60:
            raise Refused(
                f"{name} took {r['duration'] / 60:.0f} min, over {LIMIT_MIN}: split it"
            )
    tests = [t for r in last.values() for t in r["results"]]
    for what, wrong in (
        ("missing", set(collected) - set(tests)),
        ("repeated", {t for t in tests if tests.count(t) > 1}),
        ("not in the suite", set(tests) - set(collected)),
    ):
        if wrong:
            raise Refused(f"{len(wrong)} tests {what}: {', '.join(sorted(wrong)[:5])}")


def joined_values(last: list[dict], key: str) -> str:
    return ", ".join(sorted({r["meta"][key] for r in last if r["meta"].get(key)}))


def merge(config, items: list) -> str:
    """Write the joined REPORT.html and report.xml; returns its result line."""
    state = code_state()
    collected = [i.nodeid for i in items]
    needed = {name for i in items for name in chunk_marks(i)}
    directories = [results_dir()] + [Path(d) for d in config.getoption("--gte-results")]
    directories = [d for d in directories if d != results_dir() or d.is_dir()]
    chosen = choose(load(directories), state, needed)
    check(chosen, collected)
    last = {name: attempts[-1] for name, attempts in chosen.items()}
    by_test = {t: r for a in last.values() for t, r in a["results"].items()}
    results = {t: by_test[t] for t in collected}
    ran = list(last.values())
    total = sum(r["duration"] for r in ran)
    meta: dict = {
        k: joined_values(ran, k) or "unknown"
        for k in ("firmware_version", "board_serial", "io_board", "instrument_board")
    }
    extra = {k: v for r in ran for k, v in r["meta"].get("extra", {}).items()}
    extra[gte_report.JOINED_ROW] = (
        f"{len(ran)} chunks, on {len({r['rig'] for r in ran})} rig(s)"
    )
    meta["extra"] = extra
    summary = gte_report.summary(results)
    lines = gte_report._header(repo(), summary, total, meta)
    lines += ["<h2>Chunks</h2>", '<table id="chunks">']
    lines.append(
        gte_report.tr(
            ["Chunk", "Rig (STLINK)", "Board serial", "IO Board", "Instrument Board"]
            + ["Started", "Time", "Result", "Earlier attempts"],
            "th",
        )
    )
    for name, (*earlier, r) in chosen.items():
        before = "; ".join(f"{a['status']}: {counts(a)}" for a in earlier) or "none"
        m = r["meta"]
        cells = [name, r["rig"], m.get("board_serial", "-"), m.get("io_board", "-")]
        cells += [
            m.get("instrument_board", "-"),
            f"{datetime.datetime.fromtimestamp(r['started']):%Y-%m-%d %H:%M}",
            f"{r['duration'] / 60:.1f} min",
            counts(r),
            before,
        ]
        lines.append(gte_report.tr([gte_report.escape(str(c)) for c in cells]))
    lines += ["</table>"] + gte_report.results_table(results, results)
    xml = joined_xml([r["xml"] for r in ran], len(collected))
    xml.write(
        gte_project.TESTS / gte_report.XML_NAME, encoding="utf-8", xml_declaration=True
    )
    (gte_project.TESTS / gte_report.REPORT_NAME).write_text(gte_report.page(lines))
    return f"joined {len(ran)} chunks: {summary}"


def joined_xml(paths: list[Path], count: int) -> ET.ElementTree:
    """One <testsuite> of every chunk's test cases."""
    total: ET.Element | None = None
    sums = {"errors": 0, "failures": 0, "skipped": 0, "tests": 0, "time": 0.0}
    for p in paths:
        if not p.exists():
            raise Refused(f"no {p}")
        suite = next(ET.parse(p).getroot().iter("testsuite"))
        for k in sums:
            sums[k] += float(suite.get(k, "0"))
        if total is None:
            total = ET.Element("testsuite", dict(suite.attrib))
        first = min(total.get("timestamp", ""), suite.get("timestamp", ""))
        total.set("timestamp", first)
        total.extend(list(suite))
    assert total is not None
    for k, v in sums.items():
        total.set(k, f"{v:.3f}" if k == "time" else str(int(v)))
    cases = len(list(total.iter("testcase")))
    if cases != count:
        raise Refused(f"the chunks' XML files hold {cases} tests, not {count}")
    root = ET.Element("testsuites")
    root.append(total)
    return ET.ElementTree(root)
