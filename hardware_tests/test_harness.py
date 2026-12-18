"""The test machinery itself: the report plugin and the pre-commit hook (issue #41).

Each test builds a throwaway git repo containing the real hook and report plugin plus a
dummy
suite (one pass, one fail, one skip, one xfail), so no board is needed.
"""

import ast
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import gte_chunks
import gte_fixtures
import gte_report
import instrument_repo
import lcd
import rigs
from gte_fixtures import (
    HERE,
    OTHER_RAM_TOTAL,
    RAM_LAYOUT,
    REPO,
    ram_slots,
    watchdog_misses,
)
from net_common import take_down

pytestmark = pytest.mark.basic1

DUMMY_CONFTEST = """
import gte_report
pytest_plugins = ['gte_report']
gte_report.META.update(firmware_version='TESTVER', board_serial='TESTSERIAL',
                       io_board='not fitted', instrument_board='not fitted')
"""
DUMMY_TESTS = """
import pytest
def test_pass():
    '''Keeps <a> | *b*
    and c_d.

    Not in the report.'''
def test_fail(): assert False
def test_skip(): pytest.skip('dummy')
@pytest.mark.xfail(reason='dummy')
def test_xfail(): assert False
@pytest.mark.parametrize('n', [1, 2], ids=['one', 'two'])
def test_cases(n):
    '''Tries each n.

    | Case | Value | Expected |
    |---|---|---|
    | one | 1 | passes |
    | two | 2 * 1 | fails |
    '''
    assert n == 1
"""


def clean_env(**extra) -> dict:
    """Environment for git/pytest in the temp repo, without the outer commit's GIT_*
    variables."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_")
        and not k.startswith("PYTEST")
        and k != "GTE_RIG_CLAIM"
    }
    env.update(
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@t",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@t",
    )
    env.update(extra)
    return env


def git(repo: Path, *args, env=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env or clean_env(),
    )


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    (r / "hardware_tests").mkdir(parents=True)
    (r / ".githooks").mkdir()
    for name in ("gte_project.py", "gte_report.py", "gte_chunks.py", "rigs.py"):
        shutil.copy(HERE / name, r / "hardware_tests")
    shutil.copy(REPO / ".githooks/pre-commit", r / ".githooks")
    (r / "hardware_tests/conftest.py").write_text(DUMMY_CONFTEST)
    (r / "hardware_tests/test_dummy.py").write_text(DUMMY_TESTS)
    (r / "docs").mkdir()
    (r / "docs/notes.md").write_text("notes\n")
    (r / ".gitignore").write_text("__pycache__/\nhardware_tests/logs/\n")
    git(r, "init", "-q", "-b", "main")
    git(r, "add", ".")
    assert git(r, "commit", "-qm", "initial").returncode == 0
    git(r, "config", "core.hooksPath", ".githooks")
    return r


def hook_env(**extra) -> dict:
    return clean_env(GTE_HOOK_PYTHON=sys.executable, **extra)


def commit(repo: Path, msg: str, env: dict) -> subprocess.CompletedProcess:
    return git(repo, "commit", "-qm", msg, env=env)


def committed_files(repo: Path) -> list[str]:
    return git(repo, "show", "--name-only", "--format=", "HEAD").stdout.split()


def touch_test_file(repo: Path):
    with open(repo / "hardware_tests/test_dummy.py", "a") as f:
        f.write("# changed\n")
    git(repo, "add", "hardware_tests/test_dummy.py")


REPORT = "hardware_tests/REPORT.html"


def report_table(page: str, table_id: str) -> ET.Element:
    """One of the report's tables. The report is an HTML page that is also well-formed
    XML, so that it can be read here."""
    table = ET.fromstring(page).find(f".//table[@id='{table_id}']")
    assert table is not None, f"no {table_id} table"
    return table


def report_summary(page: str) -> dict[str, str]:
    """The report's summary table: what was tested, where, and the result."""
    rows = report_table(page, "summary").findall("tr")
    return {tr.findtext("th", ""): tr.findtext("td", "") for tr in rows}


def report_chunks(page: str) -> dict[str, list[str]]:
    """A joined report's table of chunks, by chunk: the rest of each row."""
    head, *body = report_table(page, "chunks").findall("tr")
    rows = [[c.text or "" for c in tr] for tr in body]
    return {r[0]: r[1:] for r in rows}


def report_tests(page: str) -> dict:
    """The report's Tests table, by test function: its file, what it checks, its table
    of cases (header first) if any, its result, the result's classes, and the time."""
    head, *body = report_table(page, "tests").findall("tr")
    assert [th.text for th in head] == ["Test", "What it checks", "Result", "Time"]
    rows = {}
    for tr in body:
        test, checks, result, time_s = tr.findall("td")
        cases = checks.find("table")
        rows[test.findtext("code", "")] = {
            "file": test.findtext("span", ""),
            "checks": (checks.text or "").strip(),
            "cases": (
                None
                if cases is None
                else [[c.text or "" for c in r] for r in cases.findall("tr")]
            ),
            "result": result.text,
            "class": set(result.get("class", "").split()),
            "time": time_s.text,
        }
    return rows


def test_report_contents(repo):
    """Runs a dummy suite in a throwaway repo with --gte-report: REPORT.html records the
    code and board tested and the total test time, and one row per test function with
    its result, time and docstring's first paragraph (as literal text), a parametrized
    test's cases in a table within it.

    report.xml lists every case.

    The machinery is from issue #41; these tests need no board."""
    touch_test_file(repo)
    (repo / "docs/notes.md").write_text("unstaged edit\n")  # left unstaged on purpose
    parent = git(repo, "rev-parse", "--short=12", "HEAD").stdout.strip()
    out = repo / "out"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "hardware_tests",
            "--gte-report",
            str(out),
            "--junitxml",
            str(out / "report.xml"),
            "-p",
            "no:cacheprovider",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    md = (out / "REPORT.html").read_text()
    assert md.startswith("<!DOCTYPE html>")
    s = report_summary(md)
    assert s["Result"] == "2 passed, 2 failed, 1 skipped, 1 xfailed"
    assert s["Parent commit"] == parent
    assert s["Staged changes"].startswith("sha256:")
    assert s["Unstaged changes in working tree"] == "yes"
    assert s["Firmware version"] == "TESTVER"
    assert s["Board serial (STM32 UID)"] == "TESTSERIAL"
    assert s["IO Board"] == s["Instrument Board"] == "not fitted"
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", s["Run"])
    assert re.fullmatch(r"\d+ s", s["Total test time (not waiting for a rig)"])
    rows = report_tests(md)
    assert list(rows) == ["test_pass", "test_fail", "test_skip", "test_xfail"] + [
        "test_cases"
    ]
    for name, checks, result in [
        ("test_pass", "Keeps <a> | *b* and c_d.", "passed"),
        ("test_fail", "", "failed"),
        ("test_skip", "", "skipped"),
        ("test_xfail", "", "xfailed"),
    ]:
        assert (rows[name]["checks"], rows[name]["result"]) == (checks, result)
        assert rows[name]["class"] == {result, "nowrap"}
        assert rows[name]["file"] == "test_dummy.py"
        assert rows[name]["cases"] is None
        assert re.fullmatch(r"\d+\.\d\d s", rows[name]["time"])
    assert "Keeps &lt;a&gt; | *b* and c_d." in md  # literal text, as HTML
    # A parametrized test is one row, with its cases in a table in what it checks.
    cases = rows["test_cases"]
    assert (cases["checks"], cases["result"]) == ("Tries each n.", "1 passed, 1 failed")
    assert cases["class"] == {"failed", "nowrap"}  # the worst of its cases
    header, one, two = cases["cases"]
    assert header == ["Case", "Value", "Expected", "Result", "Time"]
    assert one[:4] == ["one", "1", "passes", "passed"]
    assert two[:4] == ["two", "2 * 1", "fails", "failed"]
    assert re.fullmatch(r"\d+\.\d\d s", one[4])
    assert "test_cases[" not in md
    assert "Not in the report" not in md
    cases = ET.parse(out / "report.xml").getroot().iter("testcase")
    assert sorted(c.get("name", "") for c in cases) == [
        "test_cases[one]",
        "test_cases[two]",
        "test_fail",
        "test_pass",
        "test_skip",
        "test_xfail",
    ]


def test_report_numbers():
    """Formats made-up times and memory use for the report's summary: 3723 s reads
    "1 h 02 min 03 s", 61 s "1 min 01 s", 59.6 s "1 min 00 s", and 131,072 of 524,288 B
    "131,072 / 524,288 B (25.0 %)"."""
    assert gte_report.hms(3723) == "1 h 02 min 03 s"
    assert gte_report.hms(61) == "1 min 01 s"
    assert gte_report.hms(59.6) == "1 min 00 s"
    assert gte_report.hms(4.2) == "4 s"
    assert gte_report.usage(131072, 524288) == "131,072 / 524,288 B (25.0 %)"


def test_hook_never_blocks(repo):
    """Commits a change to a dummy failing suite through the pre-commit hook: the commit
    goes through, and the report, showing the failures, is part of that same commit."""
    touch_test_file(repo)
    r = commit(repo, "change a test", hook_env(GTE_HOOK_HARDWARE="present"))
    assert r.returncode == 0, r.stderr
    assert git(repo, "log", "-1", "--format=%s").stdout.strip() == "change a test"
    files = committed_files(repo)
    assert REPORT in files
    assert "hardware_tests/report.xml" in files
    assert "2 failed" in report_summary((repo / REPORT).read_text())["Result"]


def test_hook_runs_for_docs_only(repo):
    """Commits a change to docs only through the pre-commit hook: the suite runs all the
    same, and its new report is committed with the change.

    Every commit is tested, so the report at any commit is of exactly that code."""
    touch_test_file(repo)
    commit(repo, "first", hook_env(GTE_HOOK_HARDWARE="present"))
    before = (repo / REPORT).read_text()
    (repo / "docs/notes.md").write_text("docs only\n")
    git(repo, "add", "docs/notes.md")
    r = commit(repo, "docs", hook_env(GTE_HOOK_HARDWARE="present"))
    assert r.returncode == 0, r.stderr
    assert "running the hardware test suite" in r.stdout + r.stderr, r.stderr
    assert set(committed_files(repo)) == {
        "docs/notes.md",
        "hardware_tests/REPORT.html",
        "hardware_tests/report.xml",
    }
    after = report_summary((repo / REPORT).read_text())
    assert after["Parent commit"] != report_summary(before)["Parent commit"]


def test_hook_no_hardware(repo):
    """Commits through the pre-commit hook with no STLINK-V3 attached: the commit goes
    through, and the committed report says "not run: no hardware attached"."""
    touch_test_file(repo)
    r = commit(repo, "no board", hook_env(GTE_HOOK_HARDWARE="absent"))
    assert r.returncode == 0, r.stderr
    result = report_summary((repo / REPORT).read_text())["Result"]
    assert result == "not run: no hardware attached"
    assert REPORT in committed_files(repo)


def test_hook_skip_env(repo):
    """Commits through the pre-commit hook with GTE_SKIP_TESTS=1: the suite isn't run,
    and the committed report says "not run: skipped by GTE_SKIP_TESTS"."""
    touch_test_file(repo)
    r = commit(repo, "skip", hook_env(GTE_HOOK_HARDWARE="present", GTE_SKIP_TESTS="1"))
    assert r.returncode == 0, r.stderr
    result = report_summary((repo / REPORT).read_text())["Result"]
    assert result == "not run: skipped by GTE_SKIP_TESTS"
    assert REPORT in committed_files(repo)


def test_hook_pytest_missing(repo, tmp_path):
    """Commits through the pre-commit hook with a Python that can't start pytest (as in
    a worktree with no venv): the committed report says "not run: pytest did not start",
    never an earlier run's result."""
    touch_test_file(repo)
    commit(repo, "first", hook_env(GTE_HOOK_HARDWARE="present"))
    no_pytest = tmp_path / "python"
    no_pytest.write_text("#!/bin/sh\necho 'No module named pytest' >&2\nexit 1\n")
    no_pytest.chmod(0o755)
    touch_test_file(repo)
    env = clean_env(GTE_HOOK_PYTHON=str(no_pytest), GTE_HOOK_HARDWARE="present")
    r = commit(repo, "no pytest", env)
    assert r.returncode == 0, r.stderr
    report = (repo / REPORT).read_text()
    result = report_summary(report)["Result"]
    assert result == "not run: pytest did not start (exit 1)", report
    assert "passed" not in r.stdout, r.stdout
    assert REPORT in committed_files(repo)


# ------------------------------------------------------------------------- rigs


def fake_usb(sysfs: Path, name: str, **files: str):
    """A USB device, e.g. "1-2.1.3". Buses 1 and 2 are one host controller's, 3 and 4
    another's."""
    bus = name.partition("-")[0]
    real = sysfs / f"devices/{'a' if bus in '12' else 'b'}/usb{bus}"
    real.mkdir(parents=True, exist_ok=True)
    devices = sysfs / "bus/usb/devices"
    devices.mkdir(parents=True, exist_ok=True)
    if not (devices / f"usb{bus}").exists():
        (devices / f"usb{bus}").symlink_to(real)
    (devices / name).mkdir()
    for f, text in files.items():
        (devices / name / f).write_text(text + "\n")


def fake_rig(sysfs: Path, stlink: str, hub2: str = "1-2.1", hub3: str = "2-2.1"):
    """A hub, seen as hub2 and hub3, with an STLINK, an LCD Board and an Ethernet
    adapter."""
    fake_usb(sysfs, hub2, idVendor="0bda", idProduct="5411")
    fake_usb(sysfs, hub3, idVendor="0bda", idProduct="0411")
    fake_usb(sysfs, f"{hub2}.2", idVendor="0483", idProduct="374f", serial=stlink)
    fake_usb(sysfs, f"{hub2}.3", idVendor="cafe", idProduct="4004")
    fake_usb(sysfs, f"{hub3}.1", idVendor="0bda", idProduct="8153")
    net = sysfs / f"bus/usb/devices/{hub3}.1/{hub3}.1:1.0/net/eth{stlink}"
    net.mkdir(parents=True)


@pytest.fixture
def sysfs(tmp_path) -> Path:
    return tmp_path / "sys"


MISS = "00:00:08.697\t[Watchdog]        \tERROR\t\tWEB missed its check-in: 2038 ms"
LAST = "00:00:01.125\t[CORE]            \tINFO\t\tLast reset: watchdog, Service WEB"
BOOT = "GTE boot env=debug_eeprom version=1 built=2026-01-01T00:00:00Z"


def test_ram_slots_read():
    """Reads the firmware's RAM layout outside AXI SRAM (ram_layout.h) as the report
    does: every slot is found, each where the firmware puts it (the UI state at DTCM
    offset 0x1C000, the LVGL pool after the web clients), and none runs past its region.

    The report's "Other RAM reserved" line is the total of these slots (issue #77)."""
    text = RAM_LAYOUT.read_text()
    slots = ram_slots(text)
    assert len(slots) == text.count("constexpr Slot k")
    assert slots["kUiState"] == ("kDtcm", 0x1C000, 0x1000)
    assert slots["kLvglPool"] == ("kD2Sram2", 22 * 1024, 96 * 1024)
    size = {
        "kDtcm": 128,
        "kD2Sram1": 128,
        "kD2Sram2": 128,
        "kD2Sram3": 32,
        "kD3Sram4": 64,
    }
    assert sum(size.values()) * 1024 == OTHER_RAM_TOTAL
    for region, off, n in slots.values():
        assert off + n <= size[region] * 1024
    with pytest.raises(AssertionError):
        ram_slots("constexpr Slot kNew = First(Region::kDtcm, sizeof(Foo));")


def test_watchdog_miss_split():
    """Splits made-up UART text into a test's own watchdog misses and earlier ones: only
    what comes from the test's first boot on is the test's own; misses printed before
    that boot, and what that boot reports from the reset record, are from before the
    test started.

    From issue #60."""
    assert watchdog_misses(f"{MISS}\n{BOOT}\n{LAST}\nok\n") == ([], [MISS, LAST])
    assert watchdog_misses(f"{BOOT}\n{MISS}\n{BOOT}\n{LAST}\n") == ([MISS, LAST], [])
    assert watchdog_misses(f"stale\n{BOOT}\nok\n") == ([], [])
    assert watchdog_misses(f"{MISS}\n") == ([MISS], [])


def test_rigs_found(sysfs):
    """Finds rigs in a fake sysfs: a rig is a hub with its STLINK and Ethernet adapter
    below it, on both halves of a USB 3 hub, and devices elsewhere, or on the same ports
    of another controller, are not part of it."""
    fake_rig(sysfs, "AAA")
    fake_rig(sysfs, "BBB", "3-2.1", "4-2.1")
    fake_rig(sysfs, "CCC", "1-2.4", "2-2.4")
    fake_usb(sysfs, "2-1", idVendor="0bda", idProduct="8153")
    (sysfs / "bus/usb/devices/2-1/2-1:1.0/net/other").mkdir(parents=True)
    assert rigs.find_rigs(sysfs) == [
        rigs.Rig("AAA", "1-2.1", "ethAAA"),
        rigs.Rig("CCC", "1-2.4", "ethCCC"),
        rigs.Rig("BBB", "3-2.1", "ethBBB"),
    ]
    assert rigs.find_rigs(sysfs / "nothing") == []


def test_rigs_ambiguous(sysfs):
    """Finds rigs in a fake sysfs with two Ethernet adapters, then two STLINKs, on one
    hub: each is refused with an error, not guessed at."""
    fake_rig(sysfs, "AAA")
    (sysfs / "bus/usb/devices/2-2.1.1/2-2.1.1:1.0/net/second").mkdir()
    with pytest.raises(RuntimeError, match="Ethernet"):
        rigs.find_rigs(sysfs)
    shutil.rmtree(sysfs / "bus/usb/devices/2-2.1.1")
    assert rigs.find_rigs(sysfs) == [rigs.Rig("AAA", "1-2.1", None)]
    fake_usb(sysfs, "1-2.1.4", idVendor="0483", idProduct="374f", serial="DDD")
    with pytest.raises(RuntimeError, match="STLINK"):
        rigs.find_rigs(sysfs)


# A dummy hardware suite with the real rigs.py in its conftest, and a test that says
# whether its rig was locked while it ran.
RIG_CONFTEST = """
import sys
sys.path.insert(0, {tests!r})
pytest_plugins = ['rigs']
def pytest_configure(config):
    config.addinivalue_line('markers', 'hardware: x')
"""
RIG_TESTS = """
import os, subprocess, sys, time
import pytest
import rigs
def held():
    return rigs.holds(rigs.current())
@pytest.mark.hardware
def test_marked(rig):
    assert held()
    print('RIG', rig.stlink, flush=True)
    time.sleep(float(os.environ.get('HOLD_S', '0')))
def test_plain(): assert rigs.current() is None
def test_guarded():
    rigs.take()
    assert held()
"""


class RigSuite:
    """pytest on the dummy suite, with made-up rigs (at first one, AAA)."""

    def __init__(self, tmp_path: Path, sysfs: Path):
        self.dir = tmp_path / "suite"
        self.dir.mkdir()
        (self.dir / "conftest.py").write_text(RIG_CONFTEST.format(tests=str(HERE)))
        (self.dir / "test_dummy.py").write_text(RIG_TESTS)
        fake_rig(sysfs, "AAA")
        self.lock = tmp_path / "gte-rig-AAA.claim"
        self._env = {"GTE_RIG_CLAIMS": str(tmp_path), "GTE_SYSFS": str(sysfs)}

    def command(self, *args: str) -> list[str]:
        base = [sys.executable, "-m", "pytest", "-s", "-p", "no:cacheprovider"]
        return [*base, *args, str(self.dir)]

    def env(self, **extra: str) -> dict:
        env = {k: v for k, v in os.environ.items() if k != "GTE_RIG_CLAIM"}
        return {**env, **self._env, **extra}

    def holding(self, hold_s: float, **extra: str) -> subprocess.Popen:
        """A run of the marked test that holds its rig for hold_s, once it has it."""
        p = subprocess.Popen(
            self.command("-k", "marked"),
            env=self.env(HOLD_S=str(hold_s), **extra),
            stdout=subprocess.PIPE,
            text=True,
        )
        assert p.stdout
        while "RIG AAA" not in p.stdout.readline():
            assert p.poll() is None
        return p

    def __call__(self, *args: str, prefix=(), **extra: str):
        return subprocess.run(
            [*prefix, *self.command(*args)],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=self.dir,
            env=self.env(**extra),
        )


@contextlib.contextmanager
def claimed(path: Path):
    """Someone else holds the rig: a claim of a process that is no ancestor of the
    runs the test starts."""
    other = subprocess.Popen(["sleep", "300"])
    rig = rigs.Rig(path.stem.removeprefix("gte-rig-"), "", None)
    rigs.Claim(rig, "someone-else", False, path).write(other.pid)
    try:
        yield
    finally:
        other.kill()
        other.wait()
        path.unlink(missing_ok=True)


@pytest.fixture
def rig_suite(tmp_path, sysfs) -> RigSuite:
    return RigSuite(tmp_path, sysfs)


def test_rig_taken(rig_suite):
    """Runs a dummy hardware test: it takes the free rig by itself, and lets it go
    after."""
    r = rig_suite("-k", "marked")
    assert r.returncode == 0 and "RIG AAA" in r.stdout, r.stdout + r.stderr
    assert not rig_suite.lock.exists()


def test_rig_only_for_hardware(rig_suite):
    """Runs dummy tests while the only rig is taken: a test that doesn't need the board,
    and listing tests, take no rig; code that touches the board takes one even in a test
    that isn't marked as hardware."""
    with claimed(rig_suite.lock):
        r = rig_suite("-k", "plain", GTE_BENCH_WAIT_S="0")
        assert r.returncode == 0, r.stdout + r.stderr
        assert rig_suite("--collect-only", GTE_BENCH_WAIT_S="0").returncode == 0
    r = rig_suite("-k", "guarded")
    assert r.returncode == 0, r.stdout + r.stderr


def test_rig_busy(rig_suite):
    """Runs dummy hardware tests while someone else holds the only rig: nothing runs,
    and the run ends after the wait, failing with the busy exit code, saying who has the
    rig."""
    with claimed(rig_suite.lock):
        for which in ("marked", "guarded"):
            r = rig_suite("-k", which, GTE_BENCH_WAIT_S="1")
            assert r.returncode == rigs.BUSY_EXIT
            assert "passed" not in r.stdout
            assert "all rigs are busy" in r.stdout + r.stderr
            assert "sleep 300" in r.stdout + r.stderr


def test_rig_waits(rig_suite):
    """Runs a dummy hardware test while the rig is held for 3 s more: it waits and
    starts as soon as the rig is free."""
    with claimed(rig_suite.lock):
        threading.Timer(3, rig_suite.lock.unlink, kwargs={"missing_ok": True}).start()
        start = time.time()
        r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="30")
    assert r.returncode == 0, r.stdout + r.stderr
    assert time.time() - start > 2.5


def test_rig_wait_not_in_test_time(rig_suite, tmp_path):
    """Runs a dummy hardware test with --gte-report while the rig is held for 3 s more:
    the report's time for the test leaves out the wait for the rig."""
    out = tmp_path / "out"
    with claimed(rig_suite.lock):
        threading.Timer(3, rig_suite.lock.unlink, kwargs={"missing_ok": True}).start()
        r = rig_suite(
            "-p",
            "gte_report",
            f"--gte-report={out}",
            "-k",
            "marked",
            GTE_BENCH_WAIT_S="30",
            PYTHONPATH=str(HERE),
        )
    assert r.returncode == 0, r.stdout + r.stderr
    time_s = report_tests((out / "REPORT.html").read_text())["test_marked"]["time"]
    assert float(time_s.removesuffix(" s")) < 2


def test_rig_wait_fits():
    """Compares the rig wait with the chunk limit: the wait outlasts a whole chunk, and
    a full wait plus a chunk at its limit stays under the 2 h a background command may
    run."""
    assert gte_chunks.LIMIT_MIN < rigs.WAIT_S / 60 < 120 - gte_chunks.LIMIT_MIN


def test_rig_killed(rig_suite):
    """Kills a dummy run that holds the rig: the rig is free for the next run."""
    p = rig_suite.holding(30)
    p.kill()
    p.wait()
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="5")
    assert r.returncode == 0, r.stdout + r.stderr


def test_rig_random(rig_suite, sysfs):
    """Runs dummy hardware tests with two of three rigs free: runs get either free rig,
    at random, and never the busy one."""
    fake_rig(sysfs, "BBB", "3-2.1", "4-2.1")
    fake_rig(sysfs, "CCC", "1-2.4", "2-2.4")
    with claimed(rig_suite.lock):
        got: set[str] = set()
        for _ in range(30):
            r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="0")
            got |= set(re.findall(r"RIG (\w+)", r.stdout))
            if len(got) == 2:
                break
    assert got == {"BBB", "CCC"}


def test_rig_inherited(rig_suite):
    """Runs a dummy hardware test under "rigs.py run": it uses the rig it was given,
    without waiting for itself."""
    tool = (sys.executable, str(HERE / "rigs.py"), "run", "--")
    r = rig_suite("-k", "marked", prefix=tool, GTE_BENCH_WAIT_S="1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_rig_tool(rig_suite):
    """Runs a command under "rigs.py run": it gets the rig's STLINK serial number, and
    with the rig busy it gives up with the busy exit code, as pytest does."""
    tool = [sys.executable, str(HERE / "rigs.py"), "run", "--"]
    show = [sys.executable, "-c", "import os; print(os.environ['GTE_STLINK'])"]
    env = rig_suite.env(GTE_BENCH_WAIT_S="1")
    r = subprocess.run([*tool, *show], capture_output=True, text=True, env=env)
    assert r.stdout.strip() == "AAA", r.stderr
    with claimed(rig_suite.lock):
        r = subprocess.run([*tool, *show], capture_output=True, text=True, env=env)
    assert r.returncode == rigs.BUSY_EXIT and "busy" in r.stderr


def rigs_tool(rig_suite: RigSuite, *args: str, **extra: str):
    return subprocess.run(
        [sys.executable, str(HERE / "rigs.py"), *args],
        capture_output=True,
        text=True,
        timeout=60,
        env=rig_suite.env(**extra),
    )


def claim_suite(rig_suite: RigSuite) -> str:
    """rigs.py claim; its token."""
    r = rigs_tool(rig_suite, "claim", GTE_BENCH_WAIT_S="1")
    assert r.returncode == 0, r.stderr
    m = re.fullmatch(r"GTE_RIG_CLAIM=(\w+)", r.stdout.strip())
    assert m, r.stdout
    return m.group(1)


def test_suite_claim(rig_suite):
    """Claims a rig for a suite and runs dummy tests with and without the claim's token:
    the suite's runs use the rig, one after another, nobody else gets it even with no
    run going, and after release it is free."""
    token = claim_suite(rig_suite)
    for _ in range(2):
        r = rig_suite("-k", "marked", GTE_RIG_CLAIM=token, GTE_BENCH_WAIT_S="1")
        assert r.returncode == 0 and "RIG AAA" in r.stdout, r.stdout + r.stderr
        r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="1")
        assert r.returncode == rigs.BUSY_EXIT, r.stdout + r.stderr
        assert "a suite" in r.stdout + r.stderr
    assert "a suite (no run now" in rigs_tool(rig_suite, "list").stdout
    r = rigs_tool(rig_suite, "release", token)
    assert r.returncode == 0, r.stderr
    assert not rig_suite.lock.exists()
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_suite_runs_one_at_a_time(rig_suite):
    """Starts two runs of one suite claim at once, then kills one: the second waits for
    the first to end, and a killed run leaves the rig to the suite, not to anyone else.
    """
    token = claim_suite(rig_suite)
    p = rig_suite.holding(3, GTE_RIG_CLAIM=token)
    start = time.time()
    r = rig_suite("-k", "marked", GTE_RIG_CLAIM=token, GTE_BENCH_WAIT_S="30")
    assert r.returncode == 0, r.stdout + r.stderr
    assert p.poll() is not None and time.time() - start > 1.5
    p = rig_suite.holding(30, GTE_RIG_CLAIM=token)
    p.kill()
    p.wait()
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="1")
    assert r.returncode == rigs.BUSY_EXIT, r.stdout + r.stderr
    r = rig_suite("-k", "marked", GTE_RIG_CLAIM=token, GTE_BENCH_WAIT_S="1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_suite_claim_lapses(rig_suite):
    """Lets a suite claim with no run under it lapse: another run then gets the rig, and
    the claim's token fails, saying no rig has that claim."""
    token = claim_suite(rig_suite)
    time.sleep(1.5)
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="1", GTE_RIG_LAPSE_S="1")
    assert r.returncode == 0, r.stdout + r.stderr
    r = rig_suite("-k", "marked", GTE_RIG_CLAIM=token, GTE_BENCH_WAIT_S="1")
    assert r.returncode != 0 and "no rig has that claim" in r.stdout + r.stderr


def test_suite_lapse_after_killed_run(rig_suite):
    """Kills a run under a suite claim 4 s in, with a 2 s lapse time: the claim is still
    held straight after, as the run kept it fresh, and lapses 2 s later."""
    token = claim_suite(rig_suite)
    p = rig_suite.holding(30, GTE_RIG_CLAIM=token, GTE_RIG_LAPSE_S="2")
    time.sleep(4)  # longer than the lapse
    p.kill()
    p.wait()
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="0", GTE_RIG_LAPSE_S="2")
    assert r.returncode == rigs.BUSY_EXIT, r.stdout + r.stderr
    time.sleep(2.5)
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="0", GTE_RIG_LAPSE_S="2")
    assert r.returncode == 0, r.stdout + r.stderr


def test_suite_release_refused(rig_suite):
    """Tries to release a suite claim with the wrong token, and while one of its runs is
    going: both are refused; the right token with no run going releases it."""
    token = claim_suite(rig_suite)
    assert rigs_tool(rig_suite, "release", "wrong").returncode == 1
    tool = [sys.executable, str(HERE / "rigs.py"), "run", "--"]
    release = [sys.executable, str(HERE / "rigs.py"), "release", token]
    r = subprocess.run(
        [*tool, *release],
        capture_output=True,
        text=True,
        env=rig_suite.env(GTE_RIG_CLAIM=token),
    )
    assert r.returncode == 1 and "still uses it" in r.stderr, r.stderr
    assert rigs_tool(rig_suite, "release", GTE_RIG_CLAIM=token).returncode == 0


def test_hook_bench_busy(repo, tmp_path, sysfs):
    """Commits through the pre-commit hook while another run holds every rig: the hook's
    pytest waits, then gives up, the commit goes through, and the report says "not run:
    bench busy"."""
    tests = repo / "hardware_tests"
    (tests / "conftest.py").write_text(
        DUMMY_CONFTEST.replace("['gte_report']", "['gte_report', 'rigs']")
    )
    (tests / "test_dummy.py").write_text(
        "import pytest\npytestmark = pytest.mark.hardware\ndef test_pass(): pass\n"
    )
    git(repo, "add", ".")
    fake_rig(sysfs, "AAA")
    env = hook_env(
        GTE_HOOK_HARDWARE="present",
        GTE_RIG_CLAIMS=str(tmp_path),
        GTE_SYSFS=str(sysfs),
        GTE_BENCH_WAIT_S="2",
    )
    with claimed(tmp_path / "gte-rig-AAA.claim"):
        r = commit(repo, "busy", env)
    assert r.returncode == 0, r.stderr
    report = (tests / "REPORT.html").read_text()
    result = report_summary(report)["Result"]
    assert result == "not run: bench busy", report + r.stdout + r.stderr


# ----------------------------------------------------------------------- chunks

CHUNK_CONFTEST = """
import os
import gte_report
pytest_plugins = ['gte_report', 'gte_chunks']
gte_report.META.update(
    firmware_version=os.environ.get('FW', 'TESTVER'),
    board_serial=os.environ.get('BOARD', 'BOARD1'),
    io_board='not fitted', instrument_board='not fitted')
def pytest_addoption(parser):
    parser.addoption('--manual', action='store_true')
    parser.addoption('--no-flash', action='store_true')
"""
CORE_TESTS = """
import os
import pytest
pytestmark = pytest.mark.core1
def test_a():
    '''Checks a.'''
@pytest.mark.parametrize('n', [1, 2])
def test_b(n):
    '''Checks b.

    | Case | n |
    |---|---|
    | 1 | one |
    | 2 | two |
    '''
    assert n == 1 or os.environ.get('PASS_B')
def test_skip(): pytest.skip('dummy')
"""
WEB_TESTS = """
import os
import pytest
@pytest.mark.web1
def test_c(): pass
@pytest.mark.web2
def test_d():
    if os.environ.get('EXIT'):
        os._exit(9)
    if os.environ.get('TOUCH'):
        open(__file__, 'a').write('# changed')
"""
CHUNKS = ["core1", "web1", "web2"]


@pytest.fixture
def chunk_repo(repo) -> Path:
    tests = repo / "hardware_tests"
    (tests / "conftest.py").write_text(CHUNK_CONFTEST)
    (tests / "test_dummy.py").unlink()
    (tests / "test_core.py").write_text(CORE_TESTS)
    (tests / "test_web.py").write_text(WEB_TESTS)
    git(repo, "add", ".")
    return repo


def chunk(repo: Path, *args: str, **env) -> subprocess.CompletedProcess:
    base = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "hardware_tests"]
    return subprocess.run(
        [*base, *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=clean_env(**env),
        timeout=60,
    )


def run_chunks(repo: Path, names: list[str] = CHUNKS, **env):
    for name in names:
        r = chunk(repo, "--gte-chunk", name, **env)
        assert r.returncode in (0, 1), r.stdout + r.stderr


def joined(repo: Path, *args: str) -> str:
    """The joined report."""
    r = chunk(repo, "--gte-merge", *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return (repo / REPORT).read_text()


def refused(repo: Path, why: str, *args: str):
    """The merge is refused, saying why, and writes no report."""
    r = chunk(repo, "--gte-merge", *args)
    assert r.returncode != 0 and why in r.stdout + r.stderr, r.stdout + r.stderr
    assert not (repo / REPORT).exists()


def saved(repo: Path, name: str) -> Path:
    (path,) = (repo / "hardware_tests/logs/chunks").glob(f"{name}-*.json")
    return path


PRINT_MARKS = """
def pytest_collection_finish(session):
    import gte_chunks
    for i in session.items:
        print('CHUNK', *gte_chunks.chunk_marks(i))
"""


@pytest.mark.test_app  # Core's checkout as the repo under test
def test_chunks_cover_everything(tmp_path):
    """Lists the real suite's chunk marks: every test is in exactly one chunk, and each
    name's chunks are numbered from 1 with no gaps."""
    (tmp_path / "print_marks.py").write_text(PRINT_MARKS)
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "hardware_tests"]
        + ["-p", "no:cacheprovider", "-p", "print_marks", "-s"],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=clean_env(PYTHONPATH=str(tmp_path)),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    marks = [ln.split()[1:] for ln in r.stdout.splitlines() if ln.startswith("CHUNK")]
    m = re.search(r"(\d+) tests collected", r.stdout)
    assert m and len(marks) == int(m.group(1)) > 500
    assert all(len(each) == 1 for each in marks)
    names = {each[0] for each in marks}
    for name in names:
        n = int(name[-1])
        assert n == 1 or f"{name[:-1]}{n - 1}" in names, names


@pytest.mark.parametrize(
    "marks",
    ["", "@pytest.mark.core1\n@pytest.mark.web1", "@pytest.mark.cor1"],
    ids=["none", "two", "unknown"],
)
def test_chunk_mark_required(chunk_repo, marks):
    """Adds a dummy test with the chunk marks below: collection stops, saying a test
    needs exactly one chunk mark.

    | Case | Chunk marks |
    |---|---|
    | none | none |
    | two | core1 and web1 |
    | unknown | cor1, which isn't a chunk |
    """
    path = chunk_repo / "hardware_tests/test_more.py"
    path.write_text(f"import pytest\n{marks}\ndef test_more(): pass\n")
    r = chunk(chunk_repo)
    assert r.returncode != 0 and "exactly one chunk mark" in r.stdout + r.stderr


def test_chunk_runs_its_own(chunk_repo):
    """Runs one chunk of a dummy suite: only its tests run, its result is saved as
    complete, and the run says where it saved it."""
    r = chunk(chunk_repo, "--gte-chunk", "web1")
    assert r.returncode == 0 and "1 passed, 5 deselected" in r.stdout, r.stdout
    record = json.loads(saved(chunk_repo, "web1").read_text())
    assert record["status"] == gte_chunks.COMPLETE
    assert list(record["results"]) == ["hardware_tests/test_web.py::test_c"]
    assert str(saved(chunk_repo, "web1")) in r.stdout


@pytest.mark.parametrize(
    "args",
    [
        ["--gte-chunk", "web1", "-k", "c"],
        ["--gte-chunk", "web1", "-m", "core1"],
        ["--gte-chunk", "web1", "-x"],
        ["--gte-chunk", "web1", "--no-flash"],
        ["--gte-chunk", "web1", "hardware_tests/test_web.py"],
        ["--gte-chunk", "web1", "--gte-merge"],
        ["--gte-chunk", "web3"],
        ["--gte-chunk", "nothing1"],
        ["--gte-merge", "-k", "c"],
    ],
    ids=" ".join,
)
def test_chunk_whole_only(chunk_repo, args):
    """Runs a chunk, or a merge, with the options below: each is refused as a usage
    error, and nothing is saved.

    | Case | Why it is refused |
    |---|---|
    | --gte-chunk web1 -k c | -k narrows the chunk |
    | --gte-chunk web1 -m core1 | -m narrows it |
    | --gte-chunk web1 -x | -x could stop it part-way |
    | --gte-chunk web1 --no-flash | the firmware must be flashed |
    | --gte-chunk web1 hardware_tests/test_web.py | a file narrows it |
    | --gte-chunk web1 --gte-merge | a chunk and a merge at once |
    | --gte-chunk web3 | no such chunk |
    | --gte-chunk nothing1 | no such chunk |
    | --gte-merge -k c | a merge is of the whole suite |
    """
    r = chunk(chunk_repo, *args)
    assert r.returncode == pytest.ExitCode.USAGE_ERROR, r.stdout + r.stderr
    assert not list((chunk_repo / "hardware_tests").glob("logs/chunks/*.json"))


def test_chunk_needs_staged(chunk_repo):
    """Runs a chunk, and a merge, with an untracked file present: both are refused, as
    the staged hash wouldn't say what was tested."""
    (chunk_repo / "new.txt").write_text("untracked")
    for option in (["--gte-chunk", "web1"], ["--gte-merge"]):
        r = chunk(chunk_repo, *option)
        assert r.returncode != 0 and "unstaged" in r.stdout + r.stderr


def test_merge(chunk_repo):
    """Runs a dummy suite's three chunks, one with another board serial, then joins
    them: the joined report and XML hold every test once, in the suite's order, with the
    right counts, each chunk's rig and Boards, each test's description, and the cases of
    a parametrized test."""
    run_chunks(chunk_repo, ["web2", "core1"])
    run_chunks(chunk_repo, ["web1"], BOARD="BOARD2")
    md = joined(chunk_repo)
    s = report_summary(md)
    assert s["Result"] == "4 passed, 1 failed, 1 skipped"
    assert s["Joined from"] == "3 chunks, on 1 rig(s)"
    assert s["Unstaged changes in working tree"] == "no"
    assert s["Firmware version"] == "TESTVER"
    assert s["Board serial (STM32 UID)"] == "BOARD1, BOARD2"
    web1 = report_chunks(md)["web1"]
    assert web1[:2] == ["none", "BOARD2"] and web1[-2:] == ["1 passed", "none"]
    rows = report_tests(md)
    assert list(rows) == ["test_a", "test_b", "test_skip", "test_c", "test_d"]
    assert (rows["test_a"]["checks"], rows["test_a"]["result"]) == (
        "Checks a.",
        "passed",
    )
    b = rows["test_b"]
    assert (b["checks"], b["result"]) == ("Checks b.", "1 passed, 1 failed")
    assert [r[:3] for r in b["cases"]] == [
        ["Case", "n", "Result"],
        ["1", "one", "passed"],
        ["2", "two", "failed"],
    ]
    xml = chunk_repo / "hardware_tests/report.xml"
    (suite,) = ET.parse(xml).getroot().iter("testsuite")
    got = [suite.get(k) for k in ("tests", "failures", "errors", "skipped")]
    assert got == ["6", "1", "0", "1"]
    assert len(list(suite.iter("testcase"))) == 6


def test_merge_refuses_missing(chunk_repo):
    """Joins with no results, with a chunk missing, and with one cut short: each is
    refused, saying which chunk, and no report is written."""
    refused(chunk_repo, "core1 has not been run")
    run_chunks(chunk_repo, ["core1", "web1"])
    refused(chunk_repo, "web2 has not been run")
    assert chunk(chunk_repo, "--gte-chunk", "web2", EXIT="1").returncode == 9
    refused(chunk_repo, "web2 has no complete run: cut short")


def test_merge_refuses_other_code(chunk_repo):
    """Joins chunks run before the staged changes, or the parent commit, changed: each
    is refused, saying which chunk was run on other code."""
    run_chunks(chunk_repo)
    (chunk_repo / "docs/notes.md").write_text("changed\n")
    git(chunk_repo, "add", ".")
    refused(chunk_repo, "web2 was run on other code")
    git(chunk_repo, "config", "core.hooksPath", "none")
    assert commit(chunk_repo, "parent", clean_env()).returncode == 0
    refused(chunk_repo, "core1 was run on other code")


def test_merge_refuses_changed_while_running(chunk_repo):
    """Changes a test file while a chunk runs, then joins: that chunk's result is marked
    code-changed, and the join is refused."""
    run_chunks(chunk_repo, ["core1", "web1"])
    chunk(chunk_repo, "--gte-chunk", "web2", TOUCH="1")
    record = json.loads(saved(chunk_repo, "web2").read_text())
    assert record["status"] == gte_chunks.CODE_CHANGED
    git(chunk_repo, "checkout", "--", "hardware_tests/test_web.py")
    refused(chunk_repo, "web2 has no complete run")


def test_merge_refuses_firmware(chunk_repo):
    """Joins chunks run with different firmware versions: it is refused."""
    run_chunks(chunk_repo, ["core1", "web1"])
    run_chunks(chunk_repo, ["web2"], FW="OTHER")
    refused(chunk_repo, "different firmware versions")


def test_merge_refuses_options(chunk_repo):
    """Joins chunks of which only one ran with --manual: it is refused, saying the
    options differ."""
    run_chunks(chunk_repo, ["core1", "web1"])
    assert chunk(chunk_repo, "--gte-chunk", "web2", "--manual").returncode == 0
    refused(chunk_repo, "different options")


def test_merge_refuses_wrong_tests(chunk_repo):
    """Edits a chunk's saved results so a test is repeated, isn't in the suite, or is
    missing: each join is refused, saying which."""
    run_chunks(chunk_repo)
    path = saved(chunk_repo, "web1")
    record = json.loads(path.read_text())
    (result,) = record["results"].values()
    for nodeid, why in (
        ("hardware_tests/test_core.py::test_a", "1 tests repeated"),
        ("hardware_tests/test_web.py::test_gone", "1 tests not in the suite"),
    ):
        wrong = {**record, "results": {**record["results"], nodeid: result}}
        path.write_text(json.dumps(wrong))
        refused(chunk_repo, why)
    path.write_text(json.dumps({**record, "results": {}}))
    refused(chunk_repo, "1 tests missing: hardware_tests/test_web.py::test_c")


def test_merge_refuses_long(chunk_repo):
    """Edits a chunk's saved time to just over the 58 min limit and joins: it is
    refused, saying which chunk to split."""
    run_chunks(chunk_repo)
    path = saved(chunk_repo, "web1")
    record = json.loads(path.read_text())
    record["duration"] = gte_chunks.LIMIT_MIN * 60 + 1
    path.write_text(json.dumps(record))
    refused(chunk_repo, "web1 took 58 min")


def test_merge_latest_attempt(chunk_repo):
    """Runs a chunk again and cuts another short, then joins: each chunk counts as its
    last complete run, and the Chunks table lists the earlier attempts."""
    run_chunks(chunk_repo)
    run_chunks(chunk_repo, ["core1"], PASS_B="1")
    assert chunk(chunk_repo, "--gte-chunk", "web2", EXIT="1").returncode == 9
    md = joined(chunk_repo)
    assert report_summary(md)["Result"] == "5 passed, 1 skipped"
    chunks = report_chunks(md)
    before = "complete: 2 passed, 1 failed, 1 skipped"
    assert chunks["core1"][-2:] == ["3 passed, 1 skipped", before]
    assert chunks["web2"][-2:] == ["1 passed", "cut short: -"]


def test_merge_other_directory(chunk_repo, tmp_path):
    """Moves a chunk's results to another directory and joins: it is refused, then
    joined with --gte-results naming that directory."""
    run_chunks(chunk_repo)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for p in (chunk_repo / "hardware_tests/logs/chunks").glob("web1-*"):
        shutil.move(p, elsewhere)
    refused(chunk_repo, "web1 has not been run")
    assert "4 passed" in joined(chunk_repo, f"--gte-results={elsewhere}")


def test_hook_uses_joined_report(chunk_repo):
    """Joins a dummy suite's chunks and commits through the pre-commit hook with no
    hardware and GTE_SKIP_TESTS set: the hook commits the joined report and XML
    unchanged, and runs nothing."""
    run_chunks(chunk_repo)
    md = joined(chunk_repo)
    env = hook_env(GTE_HOOK_HARDWARE="absent", GTE_SKIP_TESTS="1")
    r = commit(chunk_repo, "joined", env)
    assert r.returncode == 0, r.stderr
    assert {REPORT, "hardware_tests/report.xml"} <= set(committed_files(chunk_repo))
    assert (chunk_repo / REPORT).read_text() == md


@pytest.mark.parametrize("why", ["staged", "unstaged", "parent", "not joined"])
def test_hook_refuses_other_report(chunk_repo, why):
    """Joins a dummy suite's chunks, then makes the report not match what is committed,
    as below, and commits: the hook runs the suite itself, as if there were no joined
    report.

    | Case | Why the joined report doesn't count |
    |---|---|
    | staged | other changes were staged after it |
    | unstaged | there are unstaged changes |
    | parent | it names another parent commit |
    | not joined | it isn't a joined report |
    """
    run_chunks(chunk_repo)
    md = joined(chunk_repo)
    report = chunk_repo / REPORT
    if why in ("staged", "unstaged"):
        (chunk_repo / "docs/notes.md").write_text("more\n")
    if why == "staged":
        git(chunk_repo, "add", "docs")
    if why == "parent":
        parent = r"(<th>Parent commit</th><td>)\w+"
        report.write_text(re.sub(parent, r"\g<1>0000000", md))
    if why == "not joined":
        report.write_text(re.sub(r"<tr><th>Joined from</th>.*\n", "", md))
    r = commit(chunk_repo, "other", hook_env(GTE_HOOK_HARDWARE="present"))
    assert r.returncode == 0, r.stderr
    assert "running the hardware test suite" in r.stdout + r.stderr
    md = report.read_text()
    s = report_summary(md)
    assert "Joined from" not in s and s["Result"] == "4 passed, 1 failed, 1 skipped"


def test_openocd_and_ports_guarded():
    """Reads conftest.py, gte_project.py and gte_fixtures.py: the real suite loads
    rigs.py, and everything that reaches the board (OpenOCD, the UART and SCPI ports)
    takes a rig, OpenOCD and the UART using that rig's STLINK."""
    assert "pytest_plugins = PLUGINS" in (HERE / "conftest.py").read_text()
    assert re.search(r"PLUGINS = .*\"rigs\"", (HERE / "gte_project.py").read_text())
    text = (HERE / "gte_fixtures.py").read_text()
    for where in ("def openocd(", "class UartCapture", "class Scpi"):
        body = text[text.index(where) :][:1500]  # noqa: E203
        assert "take_rig()" in body, where
    assert "adapter serial {rig.stlink}" in text and "take_rig().vcp" in text


def test_spikes_not_collected():
    """Lists the real suite's tests: none of the bring-up spikes under bringup/ is
    collected, though they still exist."""
    assert list(
        (REPO / "bringup").rglob("test_*.py")
    ), "expected the spikes to still exist under bringup/"
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "hardware_tests",
            "-p",
            "no:cacheprovider",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "bringup" not in r.stdout
    assert "test_boot.py" in r.stdout


def test_every_test_described():
    """Reads every test file: every test function has a docstring."""
    missing = [
        f"{path.name}::{node.name}"
        for path in sorted(HERE.glob("test_*.py"))
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.FunctionDef)
        and node.name.startswith("test_")
        and not ast.get_docstring(node)
    ]
    assert not missing, f"no docstring: {missing}"


BAD_DOCS = """
import pytest
def test_issue():
    '''Fixed in #68.'''
def test_question():
    '''As agreed in Open Question 7.'''
@pytest.mark.parametrize('n', [1, 2])
def test_no_table(n):
    '''Tries n.'''
@pytest.mark.parametrize('n', [1, 2], ids=['a', 'b'])
def test_not_case(n):
    '''Tries n.

    | Id | n |
    |---|---|
    | a | 1 |
    | b | 2 |
    '''
@pytest.mark.parametrize('n', [1, 2, 3], ids=['a', 'b', 'c'])
def test_bad_table(n):
    '''Tries n.

    | Case | n | Time |
    |---|---|---|
    | a | 1 | 1 s |
    | a | 1 | 1 s |
    | b | 2 |
    | z | 9 | 1 s |
    '''
"""


def doc_check(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "hardware_tests"]
        + ["-p", "no:cacheprovider", "--gte-doc-check"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=clean_env(),
    )


def test_doc_check_finds_problems(repo):
    """Runs the docstring check (--gte-doc-check) on dummy tests with bad docstrings: it
    names each first paragraph that refers to an issue or a plan's question, and each
    fault in a parametrized test's case table (missing, no Case column, a Result or Time
    column, a case missing or repeated, a wrong-width row, a row for no case).

    The phrases it looks for are "#" with an issue number and "open" "question"
    together."""
    (repo / "hardware_tests/test_bad.py").write_text(BAD_DOCS)
    r = doc_check(repo)
    out = r.stdout + r.stderr
    assert r.returncode != 0, out
    test = "hardware_tests/test_bad.py::"
    for problem in [
        "test_issue: the first paragraph refers to #68",
        "test_question: the first paragraph refers to Open Question",
        "test_no_table: no table of cases",
        "test_not_case: the table's first column is Id, not Case",
        "test_bad_table: the table has a Time column, which the report adds",
        "test_bad_table: case a has 2 rows",
        "test_bad_table: row b has 2 cells, not 3",
        "test_bad_table: no row for case c",
        "test_bad_table: row z is not a case",
    ]:
        assert test + problem in out, out
    assert "9 docstring problems" in out, out


def test_doc_check_passes(repo):
    """Runs the docstring check on good dummy tests, one mentioning the colour #080808:
    it passes, not taking the colour for an issue number."""
    (repo / "hardware_tests/test_colour.py").write_text(
        "def test_colour():\n    '''The background is #080808, the title #e1970c.'''\n"
    )
    r = doc_check(repo)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.test_app  # Core's checkout as the repo under test
def test_every_test_documented():
    """Runs the docstring check on the real suite: every test's first paragraph stands
    alone, and every parametrized test has a table of exactly its cases."""
    r = doc_check(REPO)
    assert r.returncode == 0, r.stdout + r.stderr


def python_files() -> list[str]:
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "*.py"],
        capture_output=True,
        text=True,
        env=clean_env(),
    ).stdout.split()
    # Vendored third-party code (TinyUSB) is not ours to reformat.
    ours = [f for f in tracked if "tinyusb" not in f]
    return ours + [".githooks/pre-commit"]


def test_python_style():
    """Checks all of the repo's Python: it is black-formatted, passes flake8 (lines up
    to 88) and pyright, and pyrightconfig.json names no missing paths."""
    files = python_files()
    venv_bin = Path(sys.executable).parent
    black = subprocess.run(
        [str(venv_bin / "black"), "--check", "--quiet", *files],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert black.returncode == 0, f"not black-formatted:\n{black.stderr}"
    flake8 = subprocess.run(
        [str(venv_bin / "flake8"), *files], cwd=REPO, capture_output=True, text=True
    )
    assert flake8.returncode == 0, f"flake8:\n{flake8.stdout}"
    # pyright imports from the venv running this test, not pyrightconfig.json's: an
    # Instrument repo's venv is at its own root, not in core/.
    pyright = subprocess.run(
        [str(venv_bin / "pyright"), "--pythonpath", sys.executable],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert pyright.returncode == 0, f"pyright (standard):\n{pyright.stdout}"
    # A stale "include" entry is only a message, not a failure, to pyright.
    output = pyright.stdout + pyright.stderr
    assert (
        "does not exist" not in output
    ), f"pyrightconfig.json includes a missing path:\n{output}"


# Third-party C++ kept as delivered: the FreeRTOS config copy (its name is fixed
# by the library) and vendored TinyUSB.
THIRD_PARTY_CPP = (
    "include/STM32FreeRTOSConfig.h",
    "include/lv_conf.h",  # LVGL 9.6.0's template, with our settings
    "lib/services/src/gte/icon_font_12.c",  # made by scripts/icon_font.py
    "tinyusb",
    "bringup/",
)


def cpp_files() -> list[str]:
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "*.cc", "*.cpp", "*.h", "*.c"],
        capture_output=True,
        text=True,
        env=clean_env(),
    ).stdout.split()
    return [f for f in tracked if not any(p in f for p in THIRD_PARTY_CPP)]


SCPI_BLOCK = re.compile(r"/\*\*\s*@scpi\b.*?\*/", re.S)
CPPLINT_LINE = re.compile(r"^(.+?):(\d+):\s")


def scpi_block_lines(path: str) -> set[int]:
    """Line numbers inside /** @scpi ... */ blocks, which are exempt from linting:
    the SCPI manual generator reads them as written (user decision, issue #43)."""
    text = (REPO / path).read_text()
    lines: set[int] = set()
    for m in SCPI_BLOCK.finditer(text):
        first = text.count("\n", 0, m.start()) + 1
        last = text.count("\n", 0, m.end()) + 1
        lines.update(range(first, last + 1))
    return lines


# The Icon Window's glyphs (issue #71): Font Awesome 5 Free code points
ICON_GLYPHS = {
    "circle": 0xF111,
    "desktop": 0xF108,
    "network-wired": 0xF6FF,
    "satellite": 0xF7BF,
    "sd-card": 0xF7C2,
    "usb": 0xF287,
    "thermometer-full": 0xF2C7,
    "exclamation-triangle": 0xF071,
}


def test_icon_font_committed():
    """Reads the committed icon font and its script: it holds exactly the eight Font
    Awesome 5 icons, at 12 px and 4 bpp, made by the pinned lv_font_conv from the Font
    Awesome file of the LVGL version in gte.ini, and the UI Service draws each of
    them.

    The icon font is from issue #71."""
    font = (REPO / "lib/services/src/gte/icon_font_12.c").read_text()
    start = re.search(r"\.range_start = (\d+)", font)
    offsets = re.search(r"unicode_list_0\[\] = \{([^}]*)\}", font)
    assert start and offsets, "no character map"
    points = {
        int(start.group(1)) + int(o, 16)
        for o in offsets.group(1).replace(",", " ").split()
    }
    assert points == set(ICON_GLYPHS.values()), sorted(hex(p) for p in points)
    assert "* Size: 12 px" in font and "* Bpp: 4" in font
    lvgl = re.search(r"lvgl/lvgl @ (\S+)", (REPO / "gte.ini").read_text())
    assert lvgl and f"from LVGL v{lvgl.group(1)} " in font
    script = (REPO / "scripts/icon_font.py").read_text()
    conv = re.search(r'LV_FONT_CONV = "(lv_font_conv@\d+\.\d+\.\d+)"', script)
    assert conv and f"converted by {conv.group(1)}." in font
    ui = (REPO / "lib/services/src/gte/ui_service.cc").read_text()
    for name, point in ICON_GLYPHS.items():
        utf8 = "".join(f"\\x{b:02X}" for b in chr(point).encode())
        assert f'"{utf8}"' in ui, f"{name} not drawn"


def test_cpp_style():
    """Checks our C++: it passes clang-format (Google style) and cpplint, except inside
    @scpi documentation blocks."""
    files = cpp_files()
    assert "lib/services/src/gte/gte.cc" in files
    venv_bin = Path(sys.executable).parent
    lint = subprocess.run(
        [
            str(venv_bin / "cpplint"),
            "--quiet",
            # No per-file copyright headers: the project is MIT (LICENSE)
            "--filter=-legal/copyright",
            *files,
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    exempt = {f: scpi_block_lines(f) for f in files}
    findings = []
    for line in lint.stderr.splitlines():
        m = CPPLINT_LINE.match(line)
        if not m or int(m.group(2)) not in exempt.get(m.group(1), set()):
            if not line.startswith(("Done processing", "Total errors")):
                findings.append(line)
    assert not findings, "cpplint:\n" + "\n".join(findings)
    fmt = subprocess.run(
        [str(venv_bin / "clang-format"), "--dry-run", "-Werror", *files],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert fmt.returncode == 0, f"clang-format (Google):\n{fmt.stderr[:3000]}"


def test_build_ignores_outer_git(monkeypatch):
    """Starts a build with GIT_INDEX_FILE and GIT_DIR set, as the pre-commit hook has
    them: PlatformIO is run without them, so a library it clones can't break the commit.

    Found in issue #50, where the Vrekrer SCPI parser was cloned into the commit's
    index."""
    import gte_fixtures

    seen = {}

    def fake_run(cmd, **kw):
        seen["env"] = kw.get("env")
        raise RuntimeError("stop")  # don't build: only the environment matters

    monkeypatch.setenv("GIT_INDEX_FILE", "/nonexistent/index")
    monkeypatch.setenv("GIT_DIR", "/nonexistent/git")
    monkeypatch.setattr(gte_fixtures.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        gte_fixtures.build(gte_fixtures.TEST_ENV)
    env = seen["env"]
    assert env is not None, "build() passes PlatformIO the inherited environment"
    assert not [k for k in env if k.startswith("GIT_")], sorted(env)
    assert env.get("PATH") == os.environ["PATH"]


# ---------------------------------------------------------------------- network

FAKE_NMCLI = """#!/bin/sh
# A stand-in for nmcli (issue #79): `con down` says it worked, the profile's state is
# whatever $STATE says, as polkit left it, and `con show` fails if $SHOW_EXIT is set.
case "$*" in
  *"con down"*) echo "down: $*"; exit 0 ;;
  *GENERAL.STATE*)
    [ -n "$SHOW_EXIT" ] && { echo "show failed" >&2; exit "$SHOW_EXIT"; }
    [ -n "$STATE" ] && echo "$STATE"; exit 0 ;;
esac
exit 1
"""


@pytest.fixture
def nmcli_env(tmp_path, monkeypatch):
    """nmcli on PATH replaced by FAKE_NMCLI; setenv STATE and SHOW_EXIT to steer it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    nmcli = bin_dir / "nmcli"
    nmcli.write_text(FAKE_NMCLI)
    nmcli.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("STATE", raising=False)
    monkeypatch.delenv("SHOW_EXIT", raising=False)
    return monkeypatch


def test_take_down_refused(nmcli_env):
    """Takes the bench network profile down with a fake nmcli that reports success but
    leaves it up: take_down() fails at once, naming the host network and showing nmcli's
    output, rather than letting a test fail later on a DHCP timeout.

    nmcli can return 0 when polkit refused it (issue #79)."""
    nmcli_env.setenv("STATE", "activated")
    with pytest.raises(pytest.fail.Exception) as failed:
        take_down("bench-profile")
    message = str(failed.value)
    assert "host network" in message and "bench-profile" in message, message
    assert "not down" in message, message
    assert "down: " in message, f"nmcli's output is shown: {message}"


def test_take_down_unknown_state(nmcli_env):
    """Takes the bench network profile down with a fake nmcli that can't say the
    profile's state: take_down() fails, showing nmcli's error, rather than taking it as
    down."""
    nmcli_env.setenv("SHOW_EXIT", "10")
    with pytest.raises(pytest.fail.Exception) as failed:
        take_down("bench-profile")
    message = str(failed.value)
    assert "host network" in message and "bench-profile" in message, message
    assert "show failed" in message, f"nmcli's error is shown: {message}"


def test_take_down(nmcli_env):
    """Takes the bench network profile down with a fake nmcli that really takes it down:
    take_down() returns and the test goes on."""
    take_down("bench-profile")


# ------------------------------------------------------------ Instrument repos (#100)

# Stands in for every test: each passes without running, so a whole run takes seconds
PASS_ALL = """
import pytest
from _pytest.reports import TestReport


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    hook = item.ihook
    hook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    for when in ("setup", "call", "teardown"):
        report = TestReport(item.nodeid, item.location, {}, "passed", None, when, [], 0)
        hook.pytest_runtest_logreport(report=report)
    hook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True
"""


@pytest.fixture
def instrument(tmp_path) -> Path:
    """A throwaway Instrument repo with its own hardware_tests/ (instrument_repo.py),
    the pre-commit hook enabled from core/, and a stand-in for running each test."""
    inst = instrument_repo.make(tmp_path, with_tests=True)
    git(inst, "config", "core.hooksPath", "core/.githooks")
    (tmp_path / "plugins").mkdir()
    (tmp_path / "plugins/pass_all.py").write_text(PASS_ALL)
    (tmp_path / "plugins/print_marks.py").write_text(PRINT_MARKS)
    return inst


def pass_all_env(inst: Path, **extra) -> dict:
    plugins = inst.parent / "plugins"
    return hook_env(PYTHONPATH=str(plugins), PYTEST_ADDOPTS="-p pass_all", **extra)


def core_tests(*args: str) -> set[tuple[str, str]]:
    """This checkout's test functions, collected: (file, function)."""
    return {
        (Path(path).name, re.sub(r"\[.*", "", name.split("::")[-1]))
        for path, name in (n.split("::", 1) for n in core_nodes(*args))
    }


def core_nodes(*args: str) -> list[str]:
    """This checkout's tests, collected: their node ids, each case its own."""
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "hardware_tests", "--collect-only", "-q"]
        + ["-p", "no:cacheprovider", *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=120,
    )
    found = [line for line in r.stdout.splitlines() if "::" in line]
    assert found, r.stdout + r.stderr
    return found


def report_functions(page: str, core: bool) -> set[tuple[str, str]]:
    """The report's test functions, (file, function): Core's (under core/), or the
    Instrument's own (the report leaves out their hardware_tests/)."""
    head, *body = report_table(page, "tests").findall("tr")
    found = set()
    for tr in body:
        test = tr.find("td")
        assert test is not None
        file = test.findtext("span", "")
        if file.startswith("core/hardware_tests/") == core:
            found.add((Path(file).name, test.findtext("code", "")))
    return found


@pytest.mark.test_app  # Core's checkout as the repo under test
def test_instrument_repo_hook(instrument):
    """Commits a change in a throwaway Instrument repo, its hook run from core/: its
    report, committed in its own hardware_tests/, has its own test and every Core test
    not marked test_app, and names core/'s commit.

    Each test passes without running (a stand-in plugin), so no board is needed."""
    with open(instrument / "hardware_tests/test_example.py", "a") as f:
        f.write("# changed\n")
    git(instrument, "add", ".")
    r = commit(
        instrument, "change", pass_all_env(instrument, GTE_HOOK_HARDWARE="present")
    )
    assert r.returncode == 0, r.stderr
    assert "hardware_tests/REPORT.html" in committed_files(instrument), r.stdout
    page = (instrument / REPORT).read_text()
    assert report_functions(page, core=False) == {
        ("test_example.py", "test_example_name")
    }
    unmarked = core_tests("-m", "not test_app")
    assert report_functions(page, core=True) == unmarked
    summary = report_summary(page)
    head = git(instrument / "core", "rev-parse", "--short=12", "HEAD").stdout.strip()
    assert summary["GTE Core commit"] == head
    left_out = len(core_nodes("-m", "test_app"))
    ran = len(core_nodes("-m", "not test_app")) + 1
    assert summary["Result"] == f"{ran} passed", summary
    assert summary["Core tests left out"].startswith(f"{left_out}:"), summary


def test_instrument_repo_chunks(instrument):
    """In a throwaway Instrument repo, runs every chunk, then joins them: the results
    and the joined report are in its own hardware_tests/, its own test is in chunk
    instrument1, and its hook commits the joined report without running anything."""
    with open(instrument / "hardware_tests/test_example.py", "a") as f:
        f.write("# changed\n")
    git(instrument, "add", ".")
    env = pass_all_env(instrument)
    base = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider"]
    base += ["core/hardware_tests", "hardware_tests"]

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*base, *args],
            cwd=instrument,
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
        )

    names = set()
    for line in run(
        "--collect-only", "-q", "-s", "-p", "print_marks"
    ).stdout.splitlines():
        if line.startswith("CHUNK "):
            names.update(line.split()[1:])
    assert "instrument1" in names
    for name in sorted(names):
        r = run(f"--gte-chunk={name}")
        assert r.returncode == 0, r.stdout[-3000:] + r.stderr
    saved_chunks = {
        p.name.split("-")[0]
        for p in (instrument / "hardware_tests/logs/chunks").glob("*.json")
    }
    assert saved_chunks == names
    r = run("--gte-merge")
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr
    assert "instrument1" in report_chunks((instrument / REPORT).read_text())
    r = commit(instrument, "joined", hook_env(GTE_HOOK_HARDWARE="absent"))
    assert r.returncode == 0, r.stderr
    assert "using the joined report" in r.stdout + r.stderr, r.stderr
    assert "hardware_tests/REPORT.html" in committed_files(instrument)


class _Port:
    """Stands in for the SCPI port: takes whatever is written."""

    def write(self, data: bytes):
        pass

    def flush(self):
        pass


@pytest.fixture
def no_board(monkeypatch) -> gte_fixtures.Scpi:
    """A Scpi on no port, and OpenOCD that does nothing."""
    monkeypatch.setattr(gte_fixtures, "openocd", lambda *a, **k: "")
    monkeypatch.setattr(lcd, "openocd", lambda *a, **k: "")
    s = gte_fixtures.Scpi.__new__(gte_fixtures.Scpi)
    setattr(s, "port", _Port())  # a stand-in, not a serial.Serial
    return s


TEST_APP_USES = {
    "test-command": lambda s: s.write('TEST:WARN 1,"x"'),
    "later-command": lambda s: s.write("*CLS;:TEST:UPT?"),
    "app-service": lambda s: s.write('SYST:GTE:PAR? "APPLICATION_TEST","count"'),
    "aux-service": lambda s: s.write('SYST:GTE:STAT:CAT? "TEST_AUX"'),
    "scenario": lambda s: gte_fixtures.reset_with(gte_fixtures.SCENARIOS["no_aux"]),
    "config-action": lambda s: gte_fixtures.reset_with(config_action="blank"),
    "env": lambda s: gte_fixtures.under_test(gte_fixtures.TEST_V2_ENV),
    "shadow": lambda s: lcd.snapshot("guard"),
    "swd-word": lambda s: lcd.write_word(gte_fixtures.RESTART_BLOCK_ADDR, 0),
}


@pytest.mark.parametrize("use", TEST_APP_USES, ids=list(TEST_APP_USES))
def test_test_app_guard(no_board, use):
    """Uses one of the test Application's features from a test that isn't marked
    test_app: the test fails, naming what it used.

    | Case | Uses |
    |---|---|
    | test-command | the SCPI command TEST:WARN |
    | later-command | a TEST command after another in one line |
    | app-service | APPLICATION_TEST's Config Parameter |
    | aux-service | TEST_AUX's Status Values |
    | scenario | the no_aux boot scenario |
    | config-action | the blank config action |
    | env | the debug_config_v2 env |
    | shadow | the shadow framebuffer |
    | swd-word | the restart-block SWD word |
    """
    with pytest.raises(pytest.fail.Exception, match="isn't marked test_app"):
        TEST_APP_USES[use](no_board)


CORE_USES = {
    "core-command": lambda s: s.write('SYST:GTE:PAR? "CORE","logLevel"'),
    "test-in-text": lambda s: s.write('SYST:GTE:PAR "WEB","name","A TEST: x"'),
    "fresh": lambda s: gte_fixtures.reset_with(
        gte_fixtures.SCENARIOS["normal"], config_action="fresh"
    ),
    "env": lambda s: gte_fixtures.under_test(gte_fixtures.TEST_ENV),
}


@pytest.mark.parametrize("use", CORE_USES, ids=list(CORE_USES))
def test_core_uses_pass_guard(no_board, use):
    """Uses what Core has in any firmware from a test that isn't marked test_app: the
    test goes on.

    | Case | Uses |
    |---|---|
    | core-command | a CORE Config Parameter over SCPI |
    | test-in-text | "TEST:" inside a quoted value |
    | fresh | the fresh config action and the normal scenario |
    | env | the real-EEPROM test Application, which an Instrument's release stands for |
    """
    CORE_USES[use](no_board)


@pytest.mark.test_app
def test_test_app_guard_lets_marked_through(no_board):
    """Uses the test Application's features from a test marked test_app: the test goes
    on. (Not the shadow framebuffer, which would need the board.)"""
    for name, use in TEST_APP_USES.items():
        if name != "shadow":
            use(no_board)


def test_test_app_fixture_needs_mark(tmp_path):
    """Collects a suite with a test that asks for run_scenario, the test Application's
    boot scenarios, without the test_app mark: the run stops, naming the test; with the
    mark, it collects."""
    (tmp_path / "conftest.py").write_text(
        f"import sys\nsys.path.insert(0, {str(HERE)!r})\n"
        "pytest_plugins = ['gte_fixtures']\n"
    )
    test = "def test_boot(run_scenario):\n    pass\n"
    (tmp_path / "test_dummy.py").write_text(test)
    args = [
        sys.executable,
        "-m",
        "pytest",
        "--collect-only",
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    r = subprocess.run(
        args, cwd=tmp_path, capture_output=True, text=True, env=clean_env()
    )
    assert r.returncode == pytest.ExitCode.USAGE_ERROR, r.stdout + r.stderr
    assert "test_dummy.py::test_boot: asks for run_scenario" in r.stderr, r.stderr
    (tmp_path / "test_dummy.py").write_text(
        "import pytest\n@pytest.mark.test_app\n" + test
    )
    r = subprocess.run(
        args, cwd=tmp_path, capture_output=True, text=True, env=clean_env()
    )
    assert r.returncode == 0, r.stdout + r.stderr
