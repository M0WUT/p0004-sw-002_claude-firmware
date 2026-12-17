"""PROTOTYPE (issue #93). PlatformIO pre-script: fetches the mbedTLS release archive
once, checks it, and tells PlatformIO how to build it."""

import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:

    def Import(*names: str) -> None: ...


Import("env")
env: Any = globals()["env"]

T = "tf-psa-crypto"
NAME = "mbedtls-4.1.2"
URL = f"https://github.com/Mbed-TLS/mbedtls/releases/download/{NAME}/{NAME}.tar.bz2"
SHA256 = "392215e5e4846df04e2f4c4516079303bd73edde837d8f3e68fb4d4d7ddf0126"

ext = Path(env["PROJECT_DIR"]) / ".pio/ext"
home = ext / NAME
if not (home / "library.json").is_file():
    archive = urllib.request.urlopen(URL, timeout=60).read()
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise SystemExit(f"mbedtls_lib.py: {URL} isn't the expected file")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(ext, filter="data")
includes = ["include", "library"] + [
    f"{T}/{d}"
    for d in (
        "include",
        "core",
        "dispatch",
        "utilities",
        "extras",
        "platform",
        "drivers/builtin/include",
        "drivers/builtin/src",
    )
]
sources = ["library"] + [
    f"{T}/{d}"
    for d in (
        "core",
        "utilities",
        "extras",
        "platform",
        "drivers/builtin/src",
    )
]
(home / "library.json").write_text(
    json.dumps(
        {
            "name": "mbedtls",
            "version": "4.1.2",
            "build": {
                "srcDir": ".",
                "includeDir": "include",
                "srcFilter": ["-<*>"] + [f"+<{d}/*.c>" for d in sources],
                "flags": [f"-I {d}" for d in includes],
            },
        },
        indent=2,
    )
)
# The application includes mbedTLS's public headers too.
env.Append(
    CPPPATH=[
        str(home / d)
        for d in ("include", f"{T}/include", f"{T}/drivers/builtin/include")
    ]
)
