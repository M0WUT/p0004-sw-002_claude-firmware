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
import rigs
from conftest import HERE, REPO, watchdog_misses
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
    for name in ("gte_report.py", "gte_chunks.py", "rigs.py"):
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


def test_report_contents(repo):
    """REPORT.md and report.xml record exactly what was tested, and every test's result
    and time, with what it checks from its docstring."""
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
    md = (out / "REPORT.md").read_text()
    assert "| Result | 1 passed, 1 failed, 1 skipped, 1 xfailed |" in md
    assert f"| Parent commit | {parent} |" in md
    assert "| Staged changes | sha256:" in md
    assert "| Unstaged changes in working tree | yes |" in md
    assert "| Firmware version | TESTVER |" in md
    assert "| Board serial (STM32 UID) | TESTSERIAL |" in md
    assert "| IO Board | not fitted |" in md
    assert "| Instrument Board | not fitted |" in md
    assert "| Test | What it checks | Result | Time |" in md
    for name, checks, result in [
        ("test_pass", r"Keeps &lt;a> &#124; \*b\* and c\_d.", "passed"),
        ("test_fail", "", "failed"),
        ("test_skip", "", "skipped"),
        ("test_xfail", "", "xfailed"),
    ]:
        row = f"| `hardware_tests/test_dummy.py::{name}` | {checks} | {result} | "
        assert row in md
    assert "Not in the report" not in md
    cases = ET.parse(out / "report.xml").getroot().iter("testcase")
    assert sorted(c.get("name", "") for c in cases) == [
        "test_fail",
        "test_pass",
        "test_skip",
        "test_xfail",
    ]


def test_hook_never_blocks(repo):
    """A failing test never blocks the commit, and the report is part of that same
    commit."""
    touch_test_file(repo)
    r = commit(repo, "change a test", hook_env(GTE_HOOK_HARDWARE="present"))
    assert r.returncode == 0, r.stderr
    assert git(repo, "log", "-1", "--format=%s").stdout.strip() == "change a test"
    files = committed_files(repo)
    assert "hardware_tests/REPORT.md" in files
    assert "hardware_tests/report.xml" in files
    assert "1 failed" in (repo / "hardware_tests/REPORT.md").read_text()


def test_hook_skips_docs_only(repo):
    """A commit that stages only docs runs nothing and leaves the report alone."""
    touch_test_file(repo)
    commit(repo, "first", hook_env(GTE_HOOK_HARDWARE="present"))
    before = (repo / "hardware_tests/REPORT.md").read_text()
    (repo / "docs/notes.md").write_text("docs only\n")
    git(repo, "add", "docs/notes.md")
    r = commit(repo, "docs", hook_env(GTE_HOOK_HARDWARE="present"))
    assert r.returncode == 0, r.stderr
    assert committed_files(repo) == ["docs/notes.md"]
    assert (repo / "hardware_tests/REPORT.md").read_text() == before


def test_hook_no_hardware(repo):
    """With no STLINK-V3 the commit still goes through and the report says why nothing
    ran."""
    touch_test_file(repo)
    r = commit(repo, "no board", hook_env(GTE_HOOK_HARDWARE="absent"))
    assert r.returncode == 0, r.stderr
    assert (
        "| Result | not run: no hardware attached |"
        in (repo / "hardware_tests/REPORT.md").read_text()
    )
    assert "hardware_tests/REPORT.md" in committed_files(repo)


def test_hook_skip_env(repo):
    """GTE_SKIP_TESTS=1 skips the suite on purpose, and the report says so."""
    touch_test_file(repo)
    r = commit(repo, "skip", hook_env(GTE_HOOK_HARDWARE="present", GTE_SKIP_TESTS="1"))
    assert r.returncode == 0, r.stderr
    assert (
        "| Result | not run: skipped by GTE_SKIP_TESTS |"
        in (repo / "hardware_tests/REPORT.md").read_text()
    )
    assert "hardware_tests/REPORT.md" in committed_files(repo)


def test_hook_pytest_missing(repo, tmp_path):
    """When pytest can't start (say a worktree with no hardware_tests/.venv), the report
    says the suite didn't run, never an earlier run's result."""
    touch_test_file(repo)
    commit(repo, "first", hook_env(GTE_HOOK_HARDWARE="present"))
    no_pytest = tmp_path / "python"
    no_pytest.write_text("#!/bin/sh\necho 'No module named pytest' >&2\nexit 1\n")
    no_pytest.chmod(0o755)
    touch_test_file(repo)
    env = clean_env(GTE_HOOK_PYTHON=str(no_pytest), GTE_HOOK_HARDWARE="present")
    r = commit(repo, "no pytest", env)
    assert r.returncode == 0, r.stderr
    report = (repo / "hardware_tests/REPORT.md").read_text()
    assert "| Result | not run: pytest did not start (exit 1) |" in report, report
    assert "passed" not in r.stdout, r.stdout
    assert "hardware_tests/REPORT.md" in committed_files(repo)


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
BOOT = "GTE boot env=p0004-pcb-001_v1-test version=1"


def test_watchdog_miss_split():
    """A test's watchdog misses are its own only from its first boot on: what the UART
    printed before that, and what that first boot reports from the record, happened
    before the test started (issue #60)."""
    assert watchdog_misses(f"{MISS}\n{BOOT}\n{LAST}\nok\n") == ([], [MISS, LAST])
    assert watchdog_misses(f"{BOOT}\n{MISS}\n{BOOT}\n{LAST}\n") == ([MISS, LAST], [])
    assert watchdog_misses(f"stale\n{BOOT}\nok\n") == ([], [])
    assert watchdog_misses(f"{MISS}\n") == ([MISS], [])


def test_rigs_found(sysfs):
    """A rig is a hub with everything below it, on both halves of a USB 3 hub; devices
    elsewhere, and the same port numbers on another controller, are not part of it."""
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
    """Two STLINKs or two Ethernet adapters on one hub are refused, not guessed at."""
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
    """A run with hardware tests holds its rig by itself, and lets go after."""
    r = rig_suite("-k", "marked")
    assert r.returncode == 0 and "RIG AAA" in r.stdout, r.stdout + r.stderr
    assert not rig_suite.lock.exists()


def test_rig_only_for_hardware(rig_suite):
    """Tests that don't need the board take no rig, nor does listing tests. Code that
    touches the board takes one even in a test that isn't marked."""
    with claimed(rig_suite.lock):
        r = rig_suite("-k", "plain", GTE_BENCH_WAIT_S="0")
        assert r.returncode == 0, r.stdout + r.stderr
        assert rig_suite("--collect-only", GTE_BENCH_WAIT_S="0").returncode == 0
    r = rig_suite("-k", "guarded")
    assert r.returncode == 0, r.stdout + r.stderr


def test_rig_busy(rig_suite):
    """While someone else has the only rig, nothing runs: the run ends after the wait,
    failing, and says who has it."""
    with claimed(rig_suite.lock):
        for which in ("marked", "guarded"):
            r = rig_suite("-k", which, GTE_BENCH_WAIT_S="1")
            assert r.returncode == rigs.BUSY_EXIT
            assert "passed" not in r.stdout
            assert "all rigs are busy" in r.stdout + r.stderr
            assert "sleep 300" in r.stdout + r.stderr


def test_rig_waits(rig_suite):
    """It starts as soon as a rig is free."""
    with claimed(rig_suite.lock):
        threading.Timer(3, rig_suite.lock.unlink, kwargs={"missing_ok": True}).start()
        start = time.time()
        r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="30")
    assert r.returncode == 0, r.stdout + r.stderr
    assert time.time() - start > 2.5


def test_rig_wait_fits():
    """The wait outlasts a whole chunk, and a full wait and then a chunk at its limit
    stay under the 2 h a background command may run."""
    assert gte_chunks.LIMIT_MIN < rigs.WAIT_S / 60 < 120 - gte_chunks.LIMIT_MIN


def test_rig_killed(rig_suite):
    """A run that is killed leaves its rig free."""
    p = rig_suite.holding(30)
    p.kill()
    p.wait()
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="5")
    assert r.returncode == 0, r.stdout + r.stderr


def test_rig_random(rig_suite, sysfs):
    """With several rigs free, which one a run gets is random, and a busy one is never
    taken."""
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
    """Under "rigs.py run", it uses the rig it was given: no waiting for itself."""
    tool = (sys.executable, str(HERE / "rigs.py"), "run", "--")
    r = rig_suite("-k", "marked", prefix=tool, GTE_BENCH_WAIT_S="1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_rig_tool(rig_suite):
    """rigs.py run gives its command the rig's STLINK, and gives up like pytest."""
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
    """A suite claim holds the rig from claim to release: its runs use it, one after
    another, and nobody else gets it in between, even with no run going."""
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
    """A second run of the same suite waits for the first to end, and a run of the
    suite that is killed leaves the rig to the suite, not to anyone else."""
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
    """A suite claim with no run under it lapses, and its token then fails, saying
    why, rather than taking another rig."""
    token = claim_suite(rig_suite)
    time.sleep(1.5)
    r = rig_suite("-k", "marked", GTE_BENCH_WAIT_S="1", GTE_RIG_LAPSE_S="1")
    assert r.returncode == 0, r.stdout + r.stderr
    r = rig_suite("-k", "marked", GTE_RIG_CLAIM=token, GTE_BENCH_WAIT_S="1")
    assert r.returncode != 0 and "no rig has that claim" in r.stdout + r.stderr


def test_suite_lapse_after_killed_run(rig_suite):
    """A run under a suite claim keeps the claim fresh while it runs, so if it is
    killed, the claim lapses only the lapse time after that, not after its start."""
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
    """Release needs the suite's token, and refuses while one of its runs is going."""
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
    """While other runs hold every rig, the hook's pytest waits, then the report says
    "not run: bench busy"; the commit still goes through."""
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
    report = (tests / "REPORT.md").read_text()
    assert "| Result | not run: bench busy |" in report, report + r.stdout + r.stderr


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
def test_b(n): assert n == 1 or os.environ.get('PASS_B')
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
    return (repo / "hardware_tests/REPORT.md").read_text()


def refused(repo: Path, why: str, *args: str):
    """The merge is refused, saying why, and writes no report."""
    r = chunk(repo, "--gte-merge", *args)
    assert r.returncode != 0 and why in r.stdout + r.stderr, r.stdout + r.stderr
    assert not (repo / "hardware_tests/REPORT.md").exists()


def saved(repo: Path, name: str) -> Path:
    (path,) = (repo / "hardware_tests/logs/chunks").glob(f"{name}-*.json")
    return path


PRINT_MARKS = """
def pytest_collection_finish(session):
    import gte_chunks
    for i in session.items:
        print('CHUNK', *gte_chunks.chunk_marks(i))
"""


def test_chunks_cover_everything(tmp_path):
    """Every test of the real suite is in exactly one chunk, and a name's chunks are
    numbered from 1 without gaps."""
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
    """A test with no chunk mark, two, or an unknown one stops the collection."""
    path = chunk_repo / "hardware_tests/test_more.py"
    path.write_text(f"import pytest\n{marks}\ndef test_more(): pass\n")
    r = chunk(chunk_repo)
    assert r.returncode != 0 and "exactly one chunk mark" in r.stdout + r.stderr


def test_chunk_runs_its_own(chunk_repo):
    """A chunk runs its tests only, and says where it saved its result."""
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
    """Nothing narrower than a whole chunk, or a whole suite to join, is accepted."""
    r = chunk(chunk_repo, *args)
    assert r.returncode == pytest.ExitCode.USAGE_ERROR, r.stdout + r.stderr
    assert not list((chunk_repo / "hardware_tests").glob("logs/chunks/*.json"))


def test_chunk_needs_staged(chunk_repo):
    """With unstaged or untracked changes a chunk and a merge are refused, as the hash
    wouldn't say what was tested."""
    (chunk_repo / "new.txt").write_text("untracked")
    for option in (["--gte-chunk", "web1"], ["--gte-merge"]):
        r = chunk(chunk_repo, *option)
        assert r.returncode != 0 and "unstaged" in r.stdout + r.stderr


def test_merge(chunk_repo):
    """The joined report and XML hold every test once, in the suite's order, with the
    right counts, the chunks' rigs and Boards, and each test's description."""
    run_chunks(chunk_repo, ["web2", "core1"])
    run_chunks(chunk_repo, ["web1"], BOARD="BOARD2")
    md = joined(chunk_repo)
    assert "| Result | 4 passed, 1 failed, 1 skipped |" in md
    assert "| Joined from | 3 chunks, on 1 rig(s) |" in md
    assert "| Unstaged changes in working tree | no |" in md
    assert "| Firmware version | TESTVER |" in md
    assert "| Board serial (STM32 UID) | BOARD1, BOARD2 |" in md
    assert re.search(r"\| web1 \| none \| BOARD2 \|.* 1 passed \| none \|", md)
    assert "test_core.py::test_a` | Checks a. | passed |" in md
    order = ["test_a", "test_b[1]", "test_b[2]", "test_skip", "test_c", "test_d"]
    assert re.findall(r"`hardware_tests/\S+::(\S+)`", md) == order
    xml = chunk_repo / "hardware_tests/report.xml"
    (suite,) = ET.parse(xml).getroot().iter("testsuite")
    got = [suite.get(k) for k in ("tests", "failures", "errors", "skipped")]
    assert got == ["6", "1", "0", "1"]
    assert len(list(suite.iter("testcase"))) == 6


def test_merge_refuses_missing(chunk_repo):
    """Refused with no results, with a chunk missing, and with one cut short."""
    refused(chunk_repo, "core1 has not been run")
    run_chunks(chunk_repo, ["core1", "web1"])
    refused(chunk_repo, "web2 has not been run")
    assert chunk(chunk_repo, "--gte-chunk", "web2", EXIT="1").returncode == 9
    refused(chunk_repo, "web2 has no complete run: cut short")


def test_merge_refuses_other_code(chunk_repo):
    """Refused for a chunk run on other staged changes, or on another parent commit."""
    run_chunks(chunk_repo)
    (chunk_repo / "docs/notes.md").write_text("changed\n")
    git(chunk_repo, "add", ".")
    refused(chunk_repo, "web2 was run on other code")
    git(chunk_repo, "config", "core.hooksPath", "none")
    assert commit(chunk_repo, "parent", clean_env()).returncode == 0
    refused(chunk_repo, "core1 was run on other code")


def test_merge_refuses_changed_while_running(chunk_repo):
    """A chunk during which the code changed doesn't count."""
    run_chunks(chunk_repo, ["core1", "web1"])
    chunk(chunk_repo, "--gte-chunk", "web2", TOUCH="1")
    record = json.loads(saved(chunk_repo, "web2").read_text())
    assert record["status"] == gte_chunks.CODE_CHANGED
    git(chunk_repo, "checkout", "--", "hardware_tests/test_web.py")
    refused(chunk_repo, "web2 has no complete run")


def test_merge_refuses_firmware(chunk_repo):
    """Refused if the chunks ran different firmware versions."""
    run_chunks(chunk_repo, ["core1", "web1"])
    run_chunks(chunk_repo, ["web2"], FW="OTHER")
    refused(chunk_repo, "different firmware versions")


def test_merge_refuses_options(chunk_repo):
    """Refused if only some chunks ran with --manual."""
    run_chunks(chunk_repo, ["core1", "web1"])
    assert chunk(chunk_repo, "--gte-chunk", "web2", "--manual").returncode == 0
    refused(chunk_repo, "different options")


def test_merge_refuses_wrong_tests(chunk_repo):
    """Refused if a test is in no chunk's results, or in two, or isn't in the suite."""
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
    """Refused, saying which to split, if a chunk took longer than the limit."""
    run_chunks(chunk_repo)
    path = saved(chunk_repo, "web1")
    record = json.loads(path.read_text())
    record["duration"] = gte_chunks.LIMIT_MIN * 60 + 1
    path.write_text(json.dumps(record))
    refused(chunk_repo, "web1 took 58 min")


def test_merge_latest_attempt(chunk_repo):
    """A chunk run again counts as it was the last time, and the report lists what came
    before."""
    run_chunks(chunk_repo)
    run_chunks(chunk_repo, ["core1"], PASS_B="1")
    assert chunk(chunk_repo, "--gte-chunk", "web2", EXIT="1").returncode == 9
    md = joined(chunk_repo)
    assert "| Result | 5 passed, 1 skipped |" in md
    before = "complete: 2 passed, 1 failed, 1 skipped |"
    assert f"| 3 passed, 1 skipped | {before}" in md
    assert "| 1 passed | cut short: - |" in md


def test_merge_other_directory(chunk_repo, tmp_path):
    """Results made in another checkout are joined with --gte-results."""
    run_chunks(chunk_repo)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for p in (chunk_repo / "hardware_tests/logs/chunks").glob("web1-*"):
        shutil.move(p, elsewhere)
    refused(chunk_repo, "web1 has not been run")
    assert "4 passed" in joined(chunk_repo, f"--gte-results={elsewhere}")


def test_hook_uses_joined_report(chunk_repo):
    """The hook commits a joined report of exactly what is staged, whatever its results
    and even with no hardware or GTE_SKIP_TESTS, and runs nothing."""
    run_chunks(chunk_repo)
    md = joined(chunk_repo)
    env = hook_env(GTE_HOOK_HARDWARE="absent", GTE_SKIP_TESTS="1")
    r = commit(chunk_repo, "joined", env)
    assert r.returncode == 0, r.stderr
    assert {"hardware_tests/REPORT.md", "hardware_tests/report.xml"} <= set(
        committed_files(chunk_repo)
    )
    assert (chunk_repo / "hardware_tests/REPORT.md").read_text() == md


@pytest.mark.parametrize("why", ["staged", "unstaged", "parent", "not joined"])
def test_hook_refuses_other_report(chunk_repo, why):
    """A report of other changes or another parent, with unstaged changes about, or
    that isn't a joined one: the hook runs the suite, as if there were none."""
    run_chunks(chunk_repo)
    md = joined(chunk_repo)
    report = chunk_repo / "hardware_tests/REPORT.md"
    if why in ("staged", "unstaged"):
        (chunk_repo / "docs/notes.md").write_text("more\n")
    if why == "staged":
        git(chunk_repo, "add", "docs")
    if why == "parent":
        report.write_text(re.sub(r"(Parent commit \| )\w+", r"\g<1>0000000", md))
    if why == "not joined":
        report.write_text(re.sub(r"\| Joined from .*\n", "", md))
    r = commit(chunk_repo, "other", hook_env(GTE_HOOK_HARDWARE="present"))
    assert r.returncode == 0, r.stderr
    assert "running the hardware test suite" in r.stdout + r.stderr
    md = report.read_text()
    assert "Joined from" not in md and "4 passed, 1 failed, 1 skipped" in md


def test_openocd_and_ports_guarded():
    """The real suite loads rigs.py, and everything that reaches the board (OpenOCD, the
    UART and SCPI ports) takes a rig, and the first two use that rig's STLINK."""
    text = (HERE / "conftest.py").read_text()
    assert re.search(r"pytest_plugins = .*\"rigs\"", text)
    for where in ("def openocd(", "class UartCapture", "class Scpi"):
        body = text[text.index(where) :][:1500]  # noqa: E203
        assert "take_rig()" in body, where
    assert "adapter serial {rig.stlink}" in text and "take_rig().vcp" in text


def test_spikes_not_collected():
    """The suite never collects the bring-up spikes."""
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
    """Every test has a docstring, which the report shows as what it checks."""
    missing = [
        f"{path.name}::{node.name}"
        for path in sorted(HERE.glob("test_*.py"))
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.FunctionDef)
        and node.name.startswith("test_")
        and not ast.get_docstring(node)
    ]
    assert not missing, f"no docstring: {missing}"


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
    """All of the repo's Python is black-formatted, passes flake8 (max line 88) and
    pyright, and pyrightconfig.json names no missing paths."""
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
    pyright = subprocess.run(
        [str(venv_bin / "pyright")], cwd=REPO, capture_output=True, text=True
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
    "sd-card": 0xF7C2,
    "usb": 0xF287,
    "thermometer-full": 0xF2C7,
    "exclamation-triangle": 0xF071,
}


def test_icon_font_committed():
    """The committed icon font (issue #71) holds exactly the seven Font Awesome 5
    glyphs, at 12 px and 4 bpp, made by the pinned lv_font_conv from the Font
    Awesome file of the LVGL version platformio.ini uses; the UI Service draws each
    of them."""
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
    lvgl = re.search(r"lvgl/lvgl @ (\S+)", (REPO / "platformio.ini").read_text())
    assert lvgl and f"from LVGL v{lvgl.group(1)} " in font
    script = (REPO / "scripts/icon_font.py").read_text()
    conv = re.search(r'LV_FONT_CONV = "(lv_font_conv@\d+\.\d+\.\d+)"', script)
    assert conv and f"converted by {conv.group(1)}." in font
    ui = (REPO / "lib/services/src/gte/ui_service.cc").read_text()
    for name, point in ICON_GLYPHS.items():
        utf8 = "".join(f"\\x{b:02X}" for b in chr(point).encode())
        assert f'"{utf8}"' in ui, f"{name} not drawn"


def test_cpp_style():
    """Our C++ follows Google style: clang-format (Google) and a clean cpplint.
    Anything inside an @scpi documentation block is exempt."""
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
    """Builds run PlatformIO without the outer git's GIT_* variables. Under the
    pre-commit hook, git sets GIT_INDEX_FILE (and in a worktree GIT_DIR); a build
    that installs a git-pinned library (the Vrekrer SCPI parser) would otherwise clone
    into the commit's own index and break the commit (issue #50)."""
    import conftest

    seen = {}

    def fake_run(cmd, **kw):
        seen["env"] = kw.get("env")
        raise RuntimeError("stop")  # don't build: only the environment matters

    monkeypatch.setenv("GIT_INDEX_FILE", "/nonexistent/index")
    monkeypatch.setenv("GIT_DIR", "/nonexistent/git")
    monkeypatch.setattr(conftest.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        conftest.build(conftest.ENV)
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
    """nmcli can return 0 although polkit refused it and the profile stayed up; the
    tests then fail later on a DHCP lease timeout, like a firmware fault (issue #79).
    take_down() checks, and fails at once naming the host network."""
    nmcli_env.setenv("STATE", "activated")
    with pytest.raises(pytest.fail.Exception) as failed:
        take_down("bench-profile")
    message = str(failed.value)
    assert "host network" in message and "bench-profile" in message, message
    assert "not down" in message, message
    assert "down: " in message, f"nmcli's output is shown: {message}"


def test_take_down_unknown_state(nmcli_env):
    """If nmcli can't say what state the profile is in, that isn't taken as down."""
    nmcli_env.setenv("SHOW_EXIT", "10")
    with pytest.raises(pytest.fail.Exception) as failed:
        take_down("bench-profile")
    message = str(failed.value)
    assert "host network" in message and "bench-profile" in message, message
    assert "show failed" in message, f"nmcli's error is shown: {message}"


def test_take_down(nmcli_env):
    """Once the profile is really down, take_down() lets the test go on."""
    take_down("bench-profile")
