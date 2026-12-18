"""A throwaway Instrument repo (issues #99, #100): Core as its core/ submodule, a copy
of this checkout as it stands (staged and unstaged changes included) in a git of its
own, and the smallest Application there can be. test_build.py builds it;
test_harness.py runs its pre-commit hook and its chunks.
"""

import os
import shutil
import subprocess
from pathlib import Path

from gte_project import CORE, RELEASE_ENV

CORE_TAG = "v0.9.0"
INSTRUMENT_TAG = "v3.2.1"
INSTRUMENT = "GTE Example"
ENV = RELEASE_ENV

# An Instrument repo's platformio.ini, as gte.ini describes it. The last two envs are
# broken on purpose: one without the Instrument's version, one without its name.
PLATFORMIO_INI = f"""\
[platformio]
boards_dir = core/boards
lib_dir = core/lib
extra_configs = core/gte.ini
default_envs = {ENV}

[core]
dir = core

[env:{ENV}]
extends = gte
board = p0004_pcb_001_v1
build_src_filter = +<*> +<../core/src/>
build_flags = ${{gte.build_flags}} '-D GTE_INSTRUMENT="{INSTRUMENT}"'
extra_scripts =
  ${{gte.extra_scripts}}
  pre:core/scripts/instrument_version.py

[env:no-version]
extends = env:{ENV}
extra_scripts = ${{gte.extra_scripts}}

[env:no-name]
extends = env:{ENV}
build_flags = ${{gte.build_flags}}
"""

# The smallest Application an Instrument can have.
APP_CC = """\
#include "gte/application_service.h"
#include "gte/gte.h"

namespace {

class ExampleApp : public gte::ApplicationService {
 public:
  ExampleApp() : ApplicationService(gte::ServiceId::kApplicationExample) {}
  const char *DisplayName() const override { return "Example"; }
  const char *instrument_name() const override { return GTE_INSTRUMENT; }

 protected:
  void Initialise() override {}
};

ExampleApp g_app;

}  // namespace

gte::ApplicationService *GteApplication() { return &g_app; }
"""

# An Instrument's hardware_tests/conftest.py, as APPLICATION_SOFTWARE_GUIDE.md gives it
CONFTEST = """\
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core/hardware_tests"))
from gte_project import PLUGINS  # noqa: E402

pytest_plugins = PLUGINS
"""

# One test of the Instrument's own
TESTS = '''\
import pytest

pytestmark = pytest.mark.instrument1


def test_example_name(scpi):
    """Asks the Instrument for its name: *IDN? gives "GTE Example"."""
    assert scpi.query("*IDN?").split(",")[1] == "GTE Example"
'''


def clean_env() -> dict:
    """This environment without the outer git's GIT_* variables."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "protocol.file.allow=always", *args],
        check=True,
        capture_output=True,
        text=True,
        env={
            **clean_env(),
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    ).stdout


def new_repo(path: Path, tag: str):
    """Commit everything in path as a new repo's first commit, tagged."""
    git(path, "init", "-q", "-b", "main")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "first")
    git(path, "tag", tag)


def copy_core(dest: Path):
    """Copy this checkout's files to dest, as they stand: staged and unstaged changes
    included, ignored files left out."""
    files = git(CORE, "ls-files", "-co", "--exclude-standard", "-z").split("\0")
    for name in filter(None, files):
        src = CORE / name
        if src.is_file():
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / name)


def make(top: Path, with_tests: bool = False) -> Path:
    """The Instrument repo, in top/instrument; with_tests adds its hardware_tests/
    (conftest.py and one test)."""
    core = top / "core-origin"
    copy_core(core)
    new_repo(core, CORE_TAG)

    inst = top / "instrument"
    (inst / "src").mkdir(parents=True)
    (inst / "platformio.ini").write_text(PLATFORMIO_INI)
    (inst / "src/app.cc").write_text(APP_CC)
    (inst / ".gitignore").write_text(".pio/\n__pycache__/\nhardware_tests/logs/\n")
    if with_tests:
        (inst / "hardware_tests").mkdir()
        (inst / "hardware_tests/conftest.py").write_text(CONFTEST)
        (inst / "hardware_tests/test_example.py").write_text(TESTS)
    git(inst, "init", "-q", "-b", "main")
    git(inst, "submodule", "add", "-q", str(core), "core")
    new_repo(inst, INSTRUMENT_TAG)
    return inst
