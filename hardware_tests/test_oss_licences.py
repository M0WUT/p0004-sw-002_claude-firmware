"""OSS Licences Service (issue #55): every Instrument reports the open source
components linked into its firmware, each with its licence and a link to the
authoritative licence text, plus the firmware version and where its source is.

Rows are read over SCPI: ids, labels (which hold the versions) and values. Expected
versions come from the pinned packages on this PC, not from the firmware, and the
expected licences from the packages' own licence files (read when writing this
test), so a wrong row in the firmware fails here.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from gte_fixtures import MINIMAL_ENV, PROJECT, REPO, TEST_RAM_ENV, build_cached

pytestmark = [pytest.mark.hardware, pytest.mark.oss_licences1]

SERVICE = "OSS_LICENCES"
PACKAGES = Path.home() / ".platformio/packages"
FRAMEWORK = PACKAGES / "framework-arduinoststm32"
SOURCE_URL = "https://github.com/M0WUT/p0004-sw-002_claude-firmware"


def spdx(expr: str, page: str = "") -> str:
    """A licence value: the SPDX expression and a link to its spdx.org page."""
    page = page or expr
    return f"{expr} (https://spdx.org/licenses/{page}.html)"


MIT = spdx("MIT")
LGPL = spdx("LGPL-2.1-or-later")
BSD3 = spdx("BSD-3-Clause")
APACHE = spdx("Apache-2.0")
OFL = spdx("OFL-1.1")
NEWLIB = (
    "LicenseRef-newlib (https://sourceware.org/git/"
    "?p=newlib-cygwin.git;a=blob_plain;f=COPYING.NEWLIB)"
)
GCC = (
    "GPL-3.0-or-later WITH GCC-exception-3.1 "
    "(https://spdx.org/licenses/GPL-3.0-or-later.html "
    "https://spdx.org/licenses/GCC-exception-3.1.html)"
)
NADLER_HEAP = (
    "LicenseRef-Nadler-heap (https://github.com/stm32duino/STM32FreeRTOS/"
    "blob/10.3.2/portable/MemMang/heap_useNewlib_ST.c)"
)
FATFS = "LicenseRef-FatFs (https://github.com/stm32duino/FatFs/blob/4.0.4/src/ff.c)"
# SPDX ids used in the list (each checked on spdx.org when writing this test).
# Anything else must be a LicenseRef- with its own link.
KNOWN_SPDX = {
    "MIT",
    "LGPL-2.1-or-later",
    "BSD-3-Clause",
    "Apache-2.0",
    "GPL-3.0-or-later",
    "GCC-exception-3.1",
    "OFL-1.1",
}


def read(path: Path) -> str:
    return path.read_text(errors="replace")


def define(path: Path, name: str) -> int:
    m = re.search(rf"#define\s+{name}\s+\(?\s*(0x[0-9A-Fa-f]+|\d+)U?\s*\)?", read(path))
    assert m, f"{name} not found in {path}"
    return int(m.group(1), 0)


def core_version() -> str:
    h = FRAMEWORK / "libraries/SrcWrapper/inc/stm32_def.h"
    parts = (define(h, f"STM32_CORE_VERSION_{p}") for p in ("MAJOR", "MINOR", "PATCH"))
    return ".".join(str(p) for p in parts)


def hal_version() -> str:
    md = read(FRAMEWORK / "system/Drivers/STM32YYxx_HAL_Driver_version.md")
    m = re.search(r"STM32H7: (\d+\.\d+\.\d+)", md)
    assert m, "STM32H7 HAL version not listed"
    return m.group(1)


def cmsis_device_version() -> str:
    h = FRAMEWORK / "system/Drivers/CMSIS/Device/ST/STM32H7xx/Include/stm32h7xx.h"
    parts = (
        define(h, f"__STM32H7xx_CMSIS_DEVICE_VERSION_{p}")
        for p in ("MAIN", "SUB1", "SUB2")
    )
    return ".".join(str(p) for p in parts)


def cmsis_core_version() -> str:
    h = PACKAGES / "framework-cmsis/CMSIS/Core/Include/cmsis_version.h"
    return (
        f"{define(h, '__CM_CMSIS_VERSION_MAIN')}.{define(h, '__CM_CMSIS_VERSION_SUB')}"
    )


def freertos_version() -> str:
    task_h = next(
        (PROJECT / ".pio/libdeps").glob(
            "*/STM32duino FreeRTOS/src/FreeRTOS/Source/include/task.h"
        )
    )
    m = re.search(r'tskKERNEL_VERSION_NUMBER\s+"V([\d.]+)"', read(task_h))
    assert m, "FreeRTOS kernel version not found"
    return m.group(1)


def lvgl_version() -> str:
    h = next((PROJECT / ".pio/libdeps").glob("*/lvgl/include/lvgl/lv_version.h"))
    parts = [str(define(h, f"LVGL_VERSION_{p}")) for p in ("MAJOR", "MINOR", "PATCH")]
    return ".".join(parts)


def tinyusb_version() -> str:
    return json.loads(read(REPO / "lib/tinyusb/library.json"))["version"]


def vrekrer_version() -> str:
    props = next(
        (PROJECT / ".pio/libdeps").glob("*/Vrekrer SCPI parser/library.properties")
    )
    m = re.search(r"^version=(\S+)$", read(props), re.M)
    assert m, "Vrekrer version not found"
    return m.group(1)


def stm32sd_version() -> str:
    props = next(
        (PROJECT / ".pio/libdeps").glob("*/STM32duino STM32SD/library.properties")
    )
    m = re.search(r"^version=(\S+)$", read(props), re.M)
    assert m, "STM32SD version not found"
    return m.group(1)


def fatfs_dir() -> Path:
    return next((PROJECT / ".pio/libdeps").glob("*/FatFS"))


def fatfs_revision() -> str:
    m = re.search(
        r"FatFs - Generic FAT Filesystem Module\s+(R[\d.]+\w?)",
        read(fatfs_dir() / "src/ff.c"),
    )
    assert m, "FatFs revision not found"
    return m.group(1)


def fatfs_version() -> str:
    return json.loads(read(fatfs_dir() / "library.json"))["version"]


def newlib_version() -> str:
    h = PACKAGES / "toolchain-gccarmnoneeabi/arm-none-eabi/include/_newlib_version.h"
    m = re.search(r'_NEWLIB_VERSION "([\d.]+)"', read(h))
    assert m, "newlib version not found"
    return m.group(1)


def gcc_version() -> str:
    gcc = PACKAGES / "toolchain-gccarmnoneeabi/bin/arm-none-eabi-gcc"
    out = subprocess.run([str(gcc), "-dumpfullversion"], capture_output=True, text=True)
    return out.stdout.strip()


def uplot_version() -> str:
    m = re.match(r"/\*!.*uPlot \(v([\d.]+)\)", read(REPO / "web/lib/uplot.js"))
    assert m
    return m.group(1)


def expected_rows(version: str) -> dict[str, tuple[str, str]]:
    """Core's rows, in order: id -> (label, value)."""
    core = core_version()
    return {
        "firmware": (f"GTE Core firmware {version}", MIT),
        "source": ("Source code", SOURCE_URL),
        "arduinoCore": (f"STM32duino Arduino core {core}", LGPL),
        "wire": (f"STM32duino Wire library (core {core})", LGPL),
        "genericVariant": (f"STM32duino generic H743V variant (core {core})", BSD3),
        "stm32h7Hal": (f"STM32H7 HAL driver {hal_version()}", BSD3),
        "cmsisDevice": (f"ST CMSIS STM32H7 device {cmsis_device_version()}", APACHE),
        "cmsisCore": (f"Arm CMSIS-Core {cmsis_core_version()}", APACHE),
        "freertos": (f"FreeRTOS kernel {freertos_version()}", MIT),
        "freertosHeap": ("FreeRTOS newlib heap wrapper (Dave Nadler)", NADLER_HEAP),
        "lvgl": (f"LVGL {lvgl_version()}", MIT),
        "lvglTlsf": ("TLSF allocator in LVGL (Matthew Conte)", BSD3),
        "lvglPrintf": ("printf in LVGL (Marco Paland)", MIT),
        "montserrat": ("Montserrat font, in LVGL's fonts", OFL),
        "fontAwesome": (
            "Font Awesome 5 Free font, in LVGL's and GTE's icon fonts",
            OFL,
        ),
        "tinyusb": (f"TinyUSB {tinyusb_version()}", MIT),
        "vrekrerScpi": (f"Vrekrer SCPI parser {vrekrer_version()} (d5354a0)", MIT),
        "stm32sd": (f"STM32duino STM32SD {stm32sd_version()} (card driver)", BSD3),
        "fatfs": (f"FatFs {fatfs_revision()} (ChaN)", FATFS),
        "fatfsGlue": (
            f"STM32duino FatFs {fatfs_version()} (ST's disk layer)",
            BSD3,
        ),
        "uplot": (f"uPlot {uplot_version()}", MIT),
        "newlib": (f"newlib-nano {newlib_version()}", NEWLIB),
        "gccRuntime": (f"GCC runtime and libstdc++ {gcc_version()}", GCC),
    }


# What each part of a build becomes in the list. A build folder that isn't here (a
# new library, say) fails test_every_linked_component_listed until it's added here
# and given a row in the firmware.
BUILD_PARTS = {
    "FrameworkArduino": {"arduinoCore"},
    "SrcWrapper": {"arduinoCore", "stm32h7Hal", "cmsisDevice"},
    "FrameworkArduinoVariant": {"genericVariant"},
    "Wire": {"wire"},
    # the kernel, and the newlib malloc wrapper heap.c pulls in
    "STM32duino FreeRTOS": {"freertos", "freertosHeap"},
    # LVGL, the allocator and printf it builds in, and the fonts' glyphs (#50)
    "lvgl": {"lvgl", "lvglTlsf", "lvglPrintf", "montserrat", "fontAwesome"},
    "tinyusb": {"tinyusb"},
    "Vrekrer SCPI parser": {"vrekrerScpi"},
    "STM32duino STM32SD": {"stm32sd"},
    "FatFS": {"fatfs", "fatfsGlue"},
    # Ours (MIT, the firmware row)
    "src": {"firmware"},
    "drivers": {"firmware"},
    "helpers": {"firmware"},
    "services": {"firmware"},
    "hardware_tests": {"firmware"},
}
# Always there: uPlot (served to browsers), CMSIS-Core headers, the C library and the
# compiler runtime; and the source row.
ALWAYS = {"uplot", "cmsisCore", "newlib", "gccRuntime", "source"}
NOT_CODE = {"generated"}  # build-time outputs, not libraries


def built_parts(env: str) -> set[str]:
    """The framework parts and libraries PlatformIO compiled for env."""
    bdir = PROJECT / ".pio/build" / env
    parts = set()
    for d in bdir.iterdir():
        if not d.is_dir():
            continue
        if re.fullmatch(r"lib[0-9a-f]{3}", d.name):
            parts |= {lib.name for lib in d.iterdir() if lib.is_dir()}
        else:
            parts.add(d.name)
    return parts - NOT_CODE


def quoted(reply: str) -> list[str]:
    return re.findall(r'"([^"]*)"', reply)


def oss_rows(s) -> dict[str, tuple[str, str]]:
    """OSS_LICENCES rows over SCPI: id -> (label, value), in order."""
    ids = quoted(s.query(f'SYST:GTE:STAT:CAT? "{SERVICE}"'))
    labels = quoted(s.query("SYST:GTE:OSS:STAT:LAB?"))
    assert len(ids) == len(labels) == len(set(ids)), (ids, labels)
    values = [quoted(s.status(SERVICE, i)) for i in ids]
    assert all(len(v) == 1 for v in values), values
    return {i: (label, v[0]) for i, label, v in zip(ids, labels, values)}


@pytest.mark.parametrize(
    "env",
    [pytest.param(MINIMAL_ENV, marks=pytest.mark.test_app), TEST_RAM_ENV],
    ids=["minimal", "test-app"],
)
def test_service_registered(scpi_board, env):
    """Boots each firmware below and lists its Services over SCPI (SYST:GTE:CAT?):
    OSS_LICENCES is one of them.

    | Case | Firmware | Build environment |
    |---|---|---|
    | minimal | a minimal Application, no test hooks | debug_minimal |
    | test-app | the test Application | debug_ram |
    """
    assert SERVICE in quoted(scpi_board(env=env).query("SYST:GTE:CAT?"))


def test_firmware_and_source(scpi):
    """Reads the OSS Licences list over SCPI: the first row is GTE Core's own version,
    as built, under MIT, and the second is the link to its source code on GitHub."""
    fw = build_cached(TEST_RAM_ENV)
    rows = oss_rows(scpi)
    assert list(rows)[:2] == ["firmware", "source"]
    assert rows["firmware"] == (f"GTE Core firmware {fw.core_version}", MIT)
    assert rows["source"] == ("Source code", SOURCE_URL)


def test_core_rows(scpi):
    """Reads the OSS Licences list over SCPI and compares it with the packages pinned on
    this PC: every Core row is there, in order, naming the version actually linked and
    the right licence with its link."""
    fw = build_cached(TEST_RAM_ENV)
    rows = oss_rows(scpi)
    expected = expected_rows(fw.core_version)
    assert list(rows)[: len(expected)] == list(expected)
    for i, row in expected.items():
        assert rows[i] == row, f"row {i}"


@pytest.mark.test_app
def test_every_linked_component_listed(scpi):
    """Builds a minimal Application and the test Application, and compares what
    PlatformIO compiled with the OSS Licences list read over SCPI: every compiled
    library has a row, and every row is something compiled or always present (like the
    C library)."""
    parts = {}
    for env in (MINIMAL_ENV, TEST_RAM_ENV):
        build_cached(env)
        parts[env] = built_parts(env)
        unknown = parts[env] - set(BUILD_PARTS)
        assert not unknown, f"built for {env} but not acknowledged: {sorted(unknown)}"
    wanted = set().union(*(BUILD_PARTS[p] for p in parts[TEST_RAM_ENV])) | ALWAYS
    rows = oss_rows(scpi)
    core_rows = set(rows) - {"testLibrary"}  # the Application's own row
    assert core_rows == wanted


@pytest.mark.test_app
def test_licence_values(scpi):
    """Reads every licence in the OSS Licences list over SCPI: each is an SPDX licence
    linking to its spdx.org page, or a LicenseRef- with its own link, and matches the
    licence the package states itself.

    Every value except the source URL is "<licence> (<links>)". Also checks that the
    GPL-3.0 part of STM32SD is never built (#47)."""
    for env in (MINIMAL_ENV, TEST_RAM_ENV):
        build_cached(env)
    rows = oss_rows(scpi)
    for i, (_, value) in rows.items():
        if i == "source":
            continue
        m = re.fullmatch(r"(.+?) \((https://\S+(?: https://\S+)*)\)", value)
        assert m, f"{i}: {value!r} is not '<licence> (<links>)'"
        ids = [t for t in m.group(1).split() if t not in ("WITH", "AND", "OR")]
        links = m.group(2).split()
        if ids[0].startswith("LicenseRef-"):
            assert len(ids) == 1 and len(links) == 1, f"{i}: {value!r}"
            continue
        assert set(ids) <= KNOWN_SPDX, f"{i}: unknown SPDX id in {ids}"
        assert links == [f"https://spdx.org/licenses/{x}.html" for x in ids], i

    # What the packages declare themselves
    cmsis = json.loads(read(PACKAGES / "framework-cmsis/package.json"))["license"]
    assert rows["cmsisCore"][1].startswith(cmsis + " ")
    licence_md = read(FRAMEWORK / "License.md")
    assert re.search(r"\[LGPLv2\.1\].*\n\n\* `cores/arduino/", licence_md)
    assert rows["arduinoCore"][1] == LGPL
    wire = read(FRAMEWORK / "libraries/Wire/src/Wire.cpp")
    assert "version 2.1 of the License, or (at your option) any later" in wire
    assert rows["wire"][1] == LGPL
    task_h = next(
        (PROJECT / ".pio/libdeps").glob(
            "*/STM32duino FreeRTOS/src/FreeRTOS/Source/include/task.h"
        )
    )
    assert "Permission is hereby granted, free of charge" in read(task_h)  # MIT
    assert rows["freertos"][1] == MIT
    lvgl = next((PROJECT / ".pio/libdeps").glob("*/lvgl"))
    assert json.loads(read(lvgl / "library.json"))["license"] == "MIT"
    assert rows["lvgl"][1] == MIT
    # STM32SD's SD class is GPL-3.0, so it must never be built (#47)
    stm32sd = next((PROJECT / ".pio/libdeps").glob("*/STM32duino STM32SD"))
    assert "GNU General Public License" in read(stm32sd / "src/SD.cpp")
    for part in ("bsp_sd.c", "Sd2Card.cpp", "SdFatFs.cpp"):
        assert "Neither the name of STMicroelectronics" in read(stm32sd / "src" / part)
    built = [
        p.name.partition(".")[0]
        for env in (MINIMAL_ENV, TEST_RAM_ENV)
        for p in (PROJECT / ".pio/build" / env).glob("lib*/STM32duino STM32SD/*.o")
    ]
    assert set(built) == {"bsp_sd", "Sd2Card", "SdFatFs"}
    assert "FatFs module is an open source software" in read(fatfs_dir() / "src/ff.c")
    assert "MIT License" in read(REPO / "web/lib/uplot.LICENSE")
    copyrights = read(lvgl / "COPYRIGHTS.md")
    assert re.search(r"\*\*TLSF.*\n.*\n.*\n- License: BSD-3-Clause", copyrights)
    assert re.search(r"\*\*Printf.*\n.*\n.*\n- License: MIT", copyrights)


@pytest.mark.test_app
def test_application_acknowledgements(scpi):
    """With the test Application running, reads the OSS Licences list over SCPI: the
    Application's own row ("GTE test library 1.0", MIT) comes after all of Core's rows.

    The Application adds its row through Acknowledge()."""
    rows = oss_rows(scpi)
    ids = list(rows)
    assert ids[-1] == "testLibrary"
    assert ids.index("testLibrary") > ids.index("gccRuntime")
    assert rows["testLibrary"] == ("GTE test library 1.0", MIT)
