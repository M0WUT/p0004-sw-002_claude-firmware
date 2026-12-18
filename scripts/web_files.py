"""PlatformIO pre-script: gzips static web files into headers (issue #49).

Core's pages, web/ in Core's folder (gte.ini's ${core.dir}), become
<build dir>/generated/web_core_files.h. An Instrument's own files, in the folder
named by its environment's custom_web_dir, become generated/web_app_files.h, which
its Application Service includes:

    #include "generated/web_app_files.h"
    gte::WebFileList WebFiles() override { return gte::AppWebFiles(); }

A file is served at its own path: web/lib/uplot.js at /lib/uplot.js. "name.html" is
served at /name, and "index.html" at /. Licence files (*.LICENSE) aren't served.
"""

import gzip
import hashlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # SCons provides Import() when PlatformIO runs this script

    def Import(*names: str) -> None: ...


Import("env")
env: Any = globals()["env"]  # put there by Import("env")

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json",
}


def served_at(name: str) -> str:
    if name == "index.html":
        return "/"
    return "/" + name.removesuffix(".html")


def header(folder: Path | None, table: str) -> str:
    out = ["#pragma once", '#include "gte/web.h"', "namespace gte {", "namespace {"]
    rows = []
    for path in sorted(folder.rglob("*")) if folder else []:
        assert folder
        if not path.is_file() or path.suffix == ".LICENSE":
            continue
        if path.suffix not in TYPES:
            raise SystemExit(f"web_files.py: no content type for {path}")
        data = path.read_bytes()
        packed = gzip.compress(data, 9, mtime=0)
        etag = hashlib.sha256(data).hexdigest()[:16]
        name = path.relative_to(folder).as_posix()
        symbol = f"{table}Data{len(rows)}"
        values = ",".join(str(b) for b in packed)
        out.append(f"constexpr uint8_t {symbol}[] = {{{values}}};")
        rows.append(
            f'    {{"{served_at(name)}", "{TYPES[path.suffix]}", {symbol}, '
            f'sizeof({symbol}), "\\"{etag}\\""}},'
        )
    if rows:
        out += [f"constexpr WebFile {table}[] = {{", *rows, "};"]
    out.append("}  // namespace")
    if table == "kWebAppFiles":
        body = f"return {{{table}, {len(rows)}}};" if rows else "return {};"
        out.append(f"inline WebFileList AppWebFiles() {{ {body} }}")
    out.append("}  // namespace gte")
    return "\n".join(out) + "\n"


def write(path: Path, text: str):
    """Only if it changed, so what includes it isn't compiled for nothing."""
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


repo = Path(env["PROJECT_DIR"]).resolve()
core = (repo / env.GetProjectConfig().get("core", "dir")).resolve()  # gte.ini
out_dir = Path(env.subst("$BUILD_DIR")) / "generated"
out_dir.mkdir(parents=True, exist_ok=True)
write(out_dir / "web_core_files.h", header(core / "web", "kWebCoreFiles"))
app = env.GetProjectOption("custom_web_dir", "")
write(out_dir / "web_app_files.h", header(repo / app if app else None, "kWebAppFiles"))
