"""Building an Instrument's firmware (issue #99): an Instrument repo has Core as its
core/ git submodule and builds it with its own Application, and the image carries the
Instrument's version, from the Instrument repo's git, apart from Core's own.

Runs on this PC only: each test builds in a throwaway Instrument repo whose core/ is
a copy of this checkout, as it stands (staged and unstaged changes included), tagged
v0.9.0 in its own git.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import PIO, REPO, TEST_ENV
from update_common import read_info

pytestmark = pytest.mark.core1

CORE_TAG = "v0.9.0"
INSTRUMENT_TAG = "v3.2.1"
INSTRUMENT = "GTE Example"
ENV = "p0004-pcb-001_v1"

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


def clean_env() -> dict:
    """This environment without the outer git's GIT_* variables (as conftest.build)."""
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


@pytest.fixture(scope="module")
def instrument(tmp_path_factory) -> Path:
    """A throwaway Instrument repo, tagged v3.2.1, with Core (tagged v0.9.0) as its
    core/ submodule."""
    top = tmp_path_factory.mktemp("instrument_build")
    core = top / "core-origin"
    files = git(REPO, "ls-files", "-co", "--exclude-standard", "-z").split("\0")
    for name in filter(None, files):
        src = REPO / name
        if src.is_file():
            (core / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, core / name)
    new_repo(core, CORE_TAG)

    inst = top / "instrument"
    (inst / "src").mkdir(parents=True)
    (inst / "platformio.ini").write_text(PLATFORMIO_INI)
    (inst / "src/app.cc").write_text(APP_CC)
    (inst / ".gitignore").write_text(".pio/\n")
    git(inst, "init", "-q", "-b", "main")
    git(inst, "submodule", "add", "-q", str(core), "core")
    new_repo(inst, INSTRUMENT_TAG)
    # The libraries this checkout already fetched, so the build needs no internet
    fetched = REPO / ".pio/libdeps" / TEST_ENV
    if fetched.is_dir():
        for env in (ENV, "no-version", "no-name"):
            shutil.copytree(fetched, inst / ".pio/libdeps" / env, symlinks=True)
    return inst


def build(inst: Path, env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(PIO), "run", "-d", str(inst), "-e", env],
        capture_output=True,
        text=True,
        timeout=900,
        env=clean_env(),
    )


def test_instrument_repo_build(instrument):
    """Builds a throwaway Instrument repo, tagged v3.2.1, whose core/ submodule is this
    Core tagged v0.9.0: its image's details name the Instrument and v3.2.1, and the
    build's GTE Core version is v0.9.0, each from its own repo.

    The Instrument's platformio.ini is the one gte.ini describes, and its Application
    the smallest there can be."""
    r = build(instrument, ENV)
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
    out = instrument / ".pio/build" / ENV
    info = read_info((out / "firmware.bin").read_bytes())
    assert (info.instrument, info.version) == (INSTRUMENT, INSTRUMENT_TAG)
    version_h = (out / "generated/version.h").read_text()
    core = re.search(r'#define GTE_CORE_VERSION "([^"]+)"', version_h)
    assert core and core.group(1) == CORE_TAG


@pytest.mark.parametrize(
    "env, message",
    [
        ("no-version", "GTE_INSTRUMENT_VERSION is not set"),
        ("no-name", "GTE_INSTRUMENT is not set"),
    ],
    ids=["no-version", "no-name"],
)
def test_build_needs_instrument(instrument, env, message):
    """Builds the throwaway Instrument repo's firmware without what is below: the build
    fails, with an error that names what is missing.

    | Case | Left out |
    |---|---|
    | no-version | scripts/instrument_version.py, which gives GTE_INSTRUMENT_VERSION |
    | no-name | GTE_INSTRUMENT in build_flags |
    """
    r = build(instrument, env)
    assert r.returncode != 0
    assert message in r.stdout + r.stderr, (r.stdout + r.stderr)[-4000:]
