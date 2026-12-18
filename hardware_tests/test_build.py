"""Building an Instrument's firmware (issue #99): an Instrument repo has Core as its
core/ git submodule and builds it with its own Application, and the image carries the
Instrument's version, from the Instrument repo's git, apart from Core's own.

Runs on this PC only: each test builds in a throwaway Instrument repo whose core/ is
a copy of this checkout, as it stands (staged and unstaged changes included), tagged
v0.9.0 in its own git.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

import instrument_repo
from gte_fixtures import PIO, TEST_ENV
from gte_project import INSTRUMENT as INSTRUMENT_REPO
from gte_project import PROJECT
from instrument_repo import CORE_TAG, ENV, INSTRUMENT, INSTRUMENT_TAG, clean_env
from update_common import read_info

pytestmark = pytest.mark.core1


@pytest.fixture(scope="module")
def instrument(tmp_path_factory) -> Path:
    """A throwaway Instrument repo, tagged v3.2.1, with Core (tagged v0.9.0) as its
    core/ submodule."""
    inst = instrument_repo.make(tmp_path_factory.mktemp("instrument_build"))
    # The libraries this checkout already fetched, so the build needs no internet
    fetched = PROJECT / ".pio/libdeps" / (ENV if INSTRUMENT_REPO else TEST_ENV)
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
