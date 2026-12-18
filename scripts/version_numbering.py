"""PlatformIO pre-script: writes <build dir>/generated/version.h.

GTE_CORE_VERSION is Core's own version, from the git of Core's folder (gte.ini's
${core.dir}), by scripts/gte_version.py's scheme. The Instrument's version comes from
scripts/instrument_version.py, which every env lists after this script (issue #99):
version.h includes what it writes, and stops the build if it's missing, as it does
without GTE_INSTRUMENT. Also records the build time and the environment name.
The files live in the build directory, so building never dirties the working tree.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # SCons provides Import() when PlatformIO runs this script

    def Import(*names: str) -> None: ...


Import("env")
env: Any = globals()["env"]  # put there by Import("env")

repo = Path(env["PROJECT_DIR"]).resolve()
core = (repo / env.GetProjectConfig().get("core", "dir")).resolve()
sys.path.insert(0, str(core / "scripts"))
from gte_version import version  # noqa: E402

out_dir = Path(env.subst("$BUILD_DIR")) / "generated"
out_dir.mkdir(parents=True, exist_ok=True)
# Written afresh by instrument_version.py, so a build without it never uses an old one
(out_dir / "instrument_version.h").unlink(missing_ok=True)
stamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
(out_dir / "version.h").write_text(
    "#pragma once\n"
    "#ifndef GTE_INSTRUMENT\n"
    '#error "GTE_INSTRUMENT is not set: add \'-D GTE_INSTRUMENT=\\"<name>\\"\' to the'
    " env's build_flags (gte.ini)\"\n"
    "#endif\n"
    '#if !__has_include("generated/instrument_version.h")\n'
    '#error "GTE_INSTRUMENT_VERSION is not set: list'
    ' pre:<core>/scripts/instrument_version.py after ${gte.extra_scripts} (gte.ini)"\n'
    "#endif\n"
    '#include "generated/instrument_version.h"\n'
    f'#define GTE_CORE_VERSION "{version(core)}"\n'
    f'#define BUILD_TIMESTAMP "{stamp}"\n'
    f'#define GTE_ENV_NAME "{env["PIOENV"]}"\n',
    encoding="utf-8",
)
# Included as "generated/version.h" (Google style: includes name their directory).
env.Append(CPPPATH=[str(out_dir.parent)])
