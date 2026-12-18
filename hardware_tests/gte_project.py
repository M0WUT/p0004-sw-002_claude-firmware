"""Where Core is, and which repo is under test (issue #100).

Core's hardware tests run in Core's own repo, on its test Instrument, and in every
Instrument repo, which has Core as its core/ git submodule and adds its own tests:

    CORE      Core's checkout: its tests, ram_layout.h, the test Application
    PROJECT   the repo under test: what is built and flashed, and where REPORT.html,
              the logs and the chunk results go. CORE itself, or the Instrument repo
              whose core/ submodule CORE is.

In an Instrument repo, the firmware under test is its "release" env, and Core's tests
marked test_app (they need the test Application's extra features) are left out.

No pytest here: the pre-commit hook imports this module without it.
"""

import os
import subprocess
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
# The pytest plugins every run loads, Core's and an Instrument's (conftest.py)
PLUGINS = ["gte_fixtures", "gte_report", "gte_chunks", "rigs"]
RELEASE_ENV = "release"  # an Instrument's env under test


def git(root: Path, *args: str) -> str:
    """git in root, without the outer git's GIT_* variables: under an Instrument's
    pre-commit hook they point at the Instrument's index, which isn't core/'s."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, env=env)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


def _project() -> Path:
    outer = git(CORE, "rev-parse", "--show-superproject-working-tree")
    return Path(outer).resolve() if outer else CORE


PROJECT = _project()
INSTRUMENT = PROJECT != CORE
TESTS = PROJECT / "hardware_tests"  # the report, the logs and the chunk results
CORE_TESTS = CORE / "hardware_tests"


def test_dirs() -> list[Path]:
    """What a whole run collects: Core's tests, then an Instrument's own."""
    return [CORE_TESTS, TESTS] if INSTRUMENT else [CORE_TESTS]


def core_commit() -> str:
    """The report's "GTE Core commit": in an Instrument repo, core/'s HEAD, and
    "(modified)" if core/ has changes of its own."""
    if not INSTRUMENT:
        return "this repo"
    head = git(CORE, "rev-parse", "--short=12", "HEAD") or "unknown"
    dirty = git(CORE, "status", "--porcelain", "--untracked-files=normal")
    return f"{head} (modified)" if dirty else head
