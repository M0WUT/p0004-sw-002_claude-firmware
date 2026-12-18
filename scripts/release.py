#!/usr/bin/env python3
"""Build and publish a Release of the repo in the current directory (issue #95).

Run from the root of an Instrument repo, or of Core itself:

    python3 core/scripts/release.py      (an Instrument repo)
    python3 scripts/release.py           (Core: a Release of its test Application)

Releasing is always a GitHub Release made by this script, never just a pushed tag. It
refuses, before building anything, unless:
- HEAD is exactly on a version tag (vMAJOR.MINOR.PATCH) that origin has on HEAD too;
- the working tree is clean;
- hardware_tests/REPORT.html is the pre-commit hook's report of exactly HEAD's code,
  and the tests were run. Failed tests are listed, and need the version typed to go on;
- the tag has no GitHub Release yet.
It then builds each env named release or release_<name> in platformio.ini, one per
LCD Board, and checks each image's details: the tag's version, one Instrument for all,
the env's LCD Board, the right length and CRC-32, and no more than one flash bank.

Each LCD Board gets three files, named <instrument>_<version>_<lcd board> in lower case
with spaces as "-": the .bin (an Update image, also for STLINK and DFU), a .json
description and a .sha256 checksum (sha256sum -c). They are published, once "publish" is
typed, as a full GitHub Release of the tag (gh release create).

Test override (hardware_tests/test_release.py): GTE_RELEASE_PIO, the pio to build with.
"""

import configparser
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "hardware_tests"))
import gte_report  # noqa: E402
from update_common import ImageInfo, crc, read_info  # noqa: E402

MAGIC = b"GTE-IMG\0"
SUFFIXES = (".bin", ".json", ".sha256")  # the files published for each LCD Board
REPORT = f"hardware_tests/{gte_report.REPORT_NAME}"  # the hook's report, in the repo
VERSION_TAG = re.compile(r"v\d+\.\d+\.\d+")
RELEASE_ENV = re.compile(r"release(_\w+)?")
MAX_SIZE = 1024 * 1024  # one flash bank
PIO = Path.home() / ".platformio/penv/bin/pio"


class Refused(Exception):
    """A reason not to release."""


def git(repo: Path, *args: str, check: bool = True) -> str:
    """git in repo, without an outer git's GIT_* variables."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, env=env
    )
    if check and r.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def version_tag(repo: Path) -> str:
    """HEAD's version tag, which origin must have on HEAD too."""
    tags = [
        t
        for t in git(repo, "tag", "--points-at", "HEAD").split()
        if VERSION_TAG.fullmatch(t)
    ]
    if len(tags) != 1:
        found = f"it has {', '.join(tags)}" if tags else "HEAD has none"
        raise Refused(
            f"HEAD is not on a version tag: it needs exactly one vMAJOR.MINOR.PATCH tag"
            f" ({found})"
        )
    tag = tags[0]
    head = git(repo, "rev-parse", "HEAD")
    remote = git(repo, "ls-remote", "--tags", "origin", f"refs/tags/{tag}*")
    refs = {ref: sha for sha, ref in (ln.split("\t") for ln in remote.splitlines())}
    pushed = refs.get(f"refs/tags/{tag}^{{}}") or refs.get(f"refs/tags/{tag}")
    if pushed != head:
        raise Refused(f"{tag} is not pushed: origin doesn't have it on HEAD")
    return tag


def check_clean(repo: Path) -> None:
    if git(repo, "status", "--porcelain", "--untracked-files=normal"):
        raise Refused("the working tree is not clean: commit or remove every change")


def core_dir(repo: Path) -> Path:
    """Where the repo's Core is: platformio.ini's [core] dir, "." in Core itself."""
    return (repo / read_ini(repo).get("core", "dir", fallback=".")).resolve()


def check_report(repo: Path, core: Path, is_core: bool) -> dict[str, str]:
    """The summary rows of the hook's report of exactly HEAD's code."""
    path = repo / REPORT
    if not path.exists():
        raise Refused(f"there is no hardware report ({REPORT})")
    rows = gte_report.summary_rows(path.read_text())
    state = gte_report.commit_state(repo)
    if is_core:
        core_commit = "this repo"
    else:  # an Instrument's report also says which Core was tested
        core_commit = git(core, "rev-parse", "--short=12", "HEAD")
    expected = {
        "Parent commit": state["parent"],
        "Staged changes": state["staged"],
        "Unstaged changes in working tree": state["unstaged"],
        "GTE Core commit": core_commit,
    }
    wrong = [
        f"{k}: {rows.get(k, 'missing')}, not {v}"
        for k, v in expected.items()
        if rows.get(k) != v
    ]
    if wrong:
        raise Refused(
            "the hardware report is not of this code; commit through the pre-commit"
            " hook, or join a full run's chunks, then tag again\n  "
            + "\n  ".join(wrong)
        )
    if rows.get("Result", "").startswith("not run"):
        raise Refused(f"the hardware tests were not run ({rows['Result']})")
    return rows


def failed_tests(repo: Path) -> list[str]:
    """The report's tests that failed or errored, as file::name."""
    page = (repo / REPORT).read_text()
    table = ET.fromstring(page).find(".//table[@id='tests']")
    failed = []
    for tr in [] if table is None else table.findall("tr")[1:]:
        cells = tr.findall("td")
        classes = set(cells[2].get("class", "").split())
        if classes & {"failed", "error"}:
            failed.append(
                f"{cells[0].findtext('span', '')}::{cells[0].findtext('code')}"
            )
    return failed


def gh(repo: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True)
    except FileNotFoundError as e:
        raise Refused("gh, GitHub's command-line tool, isn't installed") from e


def check_no_release(repo: Path, tag: str) -> None:
    r = gh(repo, "release", "view", tag, "--json", "tagName,isDraft")
    if r.returncode == 0:
        if json.loads(r.stdout).get("isDraft"):
            raise Refused(
                f"{tag} has a draft Release on GitHub, perhaps from a publish that"
                " failed partway: delete it there, then run this again"
            )
        raise Refused(f"{tag} already has a Release on GitHub")
    if "not found" not in r.stderr:
        raise Refused(f"gh release view {tag} failed: {r.stderr.strip()}")


def repo_url(repo: Path) -> str:
    """The GitHub repo gh publishes to."""
    r = gh(repo, "repo", "view", "--json", "url", "-q", ".url")
    if r.returncode != 0 or not r.stdout.strip():
        raise Refused(f"gh repo view failed: {r.stderr.strip()}")
    return r.stdout.strip()


def read_ini(repo: Path) -> configparser.ConfigParser:
    """platformio.ini and its extra_configs, uninterpreted."""
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.read(repo / "platformio.ini")
    extra = ini.get("platformio", "extra_configs", fallback="")
    ini.read([repo / p for p in extra.split()])
    return ini


def option(ini: configparser.ConfigParser, section: str, name: str) -> str | None:
    """An env's option, following extends as PlatformIO does."""
    if ini.has_option(section, name):
        return ini.get(section, name)
    for parent in ini.get(section, "extends", fallback="").replace(",", " ").split():
        if ini.has_section(parent) and (found := option(ini, parent, name)):
            return found
    return None


def release_envs(repo: Path, core: Path) -> dict[str, str]:
    """Each env to release, and the LCD Board its board's variant names."""
    ini = read_ini(repo)
    envs = {}
    for section in ini.sections():
        env = section.removeprefix("env:")
        if not (section.startswith("env:") and RELEASE_ENV.fullmatch(env)):
            continue
        board = option(ini, section, "board")
        if not board:
            raise Refused(f"env {env} has no board")
        try:
            build = json.loads((core / f"boards/{board}.json").read_text())["build"]
            header = (
                core / "variants" / build["variant"] / build["arduino"]["variant_h"]
            )
            m = re.search(r'#define GTE_LCD_BOARD "([^"]+)"', header.read_text())
        except (OSError, KeyError, ValueError) as e:
            raise Refused(f"can't find board {board}'s LCD Board: {e}") from e
        if not m:
            raise Refused(f"{header} doesn't define GTE_LCD_BOARD")
        envs[env] = m.group(1)
    if not envs:
        raise Refused("platformio.ini has no env named release or release_<name>")
    boards = list(envs.values())
    if len(set(boards)) != len(boards):
        raise Refused(f"two release envs are for the same LCD Board: {envs}")
    return envs


def confirm(prompt: str, answer: str) -> bool:
    """Whether exactly answer is typed."""
    try:
        return input(prompt).strip() == answer
    except EOFError:
        print()
        return False


@dataclass
class Image:
    env: str
    data: bytes
    info: ImageInfo
    core_version: str


def build(repo: Path, env: str) -> Image:
    pio = os.environ.get("GTE_RELEASE_PIO") or str(PIO)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    print(f"Building {env}...", flush=True)
    r = subprocess.run(
        [pio, "run", "-d", str(repo), "-e", env],
        capture_output=True,
        text=True,
        env=clean,
    )
    if r.returncode != 0:
        raise Refused(f"the build of {env} failed:\n{(r.stdout + r.stderr)[-4000:]}")
    out = repo / ".pio/build" / env
    data = (out / "firmware.bin").read_bytes()
    m = re.search(
        r'#define GTE_CORE_VERSION "([^"]+)"', (out / "generated/version.h").read_text()
    )
    return Image(env, data, read_info(data), m.group(1) if m else "unknown")


def check_image(image: Image, tag: str, lcd_board: str) -> None:
    info, env = image.info, image.env
    if info.magic != MAGIC:
        raise Refused(f"{env}: the image has no image details")
    if info.version != tag:
        raise Refused(f"{env}: the image's version is {info.version}, not {tag}")
    if info.lcd_board != lcd_board:
        raise Refused(
            f"{env}: the image's LCD Board is {info.lcd_board}, not {lcd_board}"
        )
    if len(image.data) > MAX_SIZE:
        raise Refused(
            f"{env}: the image is {len(image.data)} B, over one flash bank"
            f" ({MAX_SIZE} B)"
        )
    if info.length != len(image.data) or crc(image.data) != info.crc:
        raise Refused(f"{env}: the image's length or CRC-32 doesn't match its contents")


def slug(text: str) -> str:
    return text.lower().replace(" ", "-")


def write_files(image: Image, out: Path) -> list[Path]:
    """The image's .bin, .json and .sha256."""
    info = image.info
    name = f"{slug(info.instrument)}_{info.version}_{slug(info.lcd_board)}"
    sha256 = hashlib.sha256(image.data).hexdigest()
    bin_file, json_file, sha_file = (out / f"{name}{x}" for x in SUFFIXES)
    bin_file.write_bytes(image.data)
    description = {
        "version": info.version,
        "lcd_board": info.lcd_board,
        "instrument": info.instrument,
        "core_version": image.core_version,
        "size": len(image.data),
        "crc32": f"{info.crc:08X}",
        "sha256": sha256,
        "io_expander_version": None,  # none is pinned yet (issue #98)
    }
    json_file.write_text(json.dumps(description, indent=2) + "\n")
    sha_file.write_text(f"{sha256}  {bin_file.name}\n")
    return [bin_file, json_file, sha_file]


def notes(
    url: str, tag: str, is_core: bool, images: list[Image], result: str, failed: list
) -> str:
    """The Release's notes: what it is, and its hardware tests' result."""
    lines = []
    if is_core:
        lines += [
            "This is a release of GTE Core's test Application, for testing only: it is"
            " not the firmware of any real Instrument.",
            "",
        ]
    lines += [
        f"- Instrument: {images[0].info.instrument}",
        f"- GTE Core version: {images[0].core_version}",
        "- LCD Boards: " + ", ".join(i.info.lcd_board for i in images),
        f"- Hardware tests: {result} ({url}/blob/{tag}/{REPORT})",
    ]
    if failed:
        lines += ["", "These hardware tests failed:", *[f"- `{t}`" for t in failed]]
    return "\n".join(lines) + "\n"


def main() -> int:
    repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    tag = version_tag(repo)
    check_clean(repo)
    core = core_dir(repo)
    is_core = core == repo.resolve()  # Core itself: a Release of its test Application
    rows = check_report(repo, core, is_core)
    check_no_release(repo, tag)
    url = repo_url(repo)
    envs = release_envs(repo, core)

    failed = failed_tests(repo)
    if failed:
        print(f"The hardware report of {tag} has failed tests:")
        print("\n".join(f"  {t}" for t in failed))
        if not confirm(f"Type {tag} to release it anyway: ", tag):
            raise Refused("the failed tests were not accepted")

    images = [build(repo, env) for env in envs]
    for image in images:
        check_image(image, tag, envs[image.env])
    instruments = sorted({i.info.instrument for i in images})
    if len(instruments) > 1:
        raise Refused(f"the images name more than one Instrument: {instruments}")

    with tempfile.TemporaryDirectory(prefix="gte-release-") as tmp:
        out = Path(tmp)
        files = [f for image in images for f in write_files(image, out)]
        text = notes(url, tag, is_core, images, rows["Result"], failed)
        (out / "notes.md").write_text(text)
        print(f"\nRelease {tag}, to be published on GitHub with these files:")
        print("\n".join(f"  {f.name} ({f.stat().st_size} B)" for f in files))
        print(f"\nRelease notes:\n{text}")
        prompt = f"Type publish to publish {tag} publicly on GitHub, at once: "
        if not confirm(prompt, "publish"):
            raise Refused("publishing was not confirmed")
        r = gh(
            repo,
            "release",
            "create",
            tag,
            "--verify-tag",
            "--title",
            tag,
            "--notes-file",
            str(out / "notes.md"),
            *map(str, files),
        )
    if r.returncode != 0:
        raise Refused(f"gh release create failed: {r.stderr.strip()}")
    print(f"Published {tag}: {r.stdout.strip()}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Refused as e:
        print(f"release.py: not released: {e}", file=sys.stderr)
        sys.exit(1)
