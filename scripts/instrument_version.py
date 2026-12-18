"""PlatformIO pre-script: writes <build dir>/generated/instrument_version.h, which
generated/version.h includes (issue #99).

GTE_INSTRUMENT_VERSION is the Instrument's version: from the git of the repo being
built (the Instrument repo, or Core's for its test Application) by
scripts/gte_version.py's scheme, or the env's custom_gte_instrument_version if it has
one (the tests' Update images). GTE_INSTRUMENT_VERSION_BCD is its tag's major.minor as
the USB bcdDevice. Every env lists this after ${gte.extra_scripts} (gte.ini).
"""

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # SCons provides Import() when PlatformIO runs this script

    def Import(*names: str) -> None: ...


Import("env")
env: Any = globals()["env"]  # put there by Import("env")

repo = Path(env["PROJECT_DIR"]).resolve()
core = (repo / env.GetProjectConfig().get("core", "dir")).resolve()
sys.path.insert(0, str(core / "scripts"))
from gte_version import bcd, latest_tag, version  # noqa: E402

forced = env.GetProjectOption("custom_gte_instrument_version", "")
v = forced or version(repo)
out_dir = Path(env.subst("$BUILD_DIR")) / "generated"
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / "instrument_version.h").write_text(
    "#pragma once\n"
    f'#define GTE_INSTRUMENT_VERSION "{v}"\n'
    f"#define GTE_INSTRUMENT_VERSION_BCD 0x{bcd(forced or latest_tag(repo)):04X}\n",
    encoding="utf-8",
)
