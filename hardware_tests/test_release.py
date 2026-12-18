"""The release script, scripts/release.py (issue #95).

Each test makes a throwaway repo with a bare repo as its origin, the real pre-commit
hook and report plugin, and a dummy suite, so the report at each commit is the hook's
own. A fake gh on PATH records what would be published, and a fake pio
(GTE_RELEASE_PIO) writes a stamped image in place of a build, except in the one test
that really builds. No board is needed.
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import gte_report
import instrument_repo
from gte_fixtures import HERE, PIO, REPO
from update_common import read_info

pytestmark = pytest.mark.basic1

SCRIPT = REPO / "scripts/release.py"
TAG = "v1.2.3"
REPORT = "hardware_tests/REPORT.html"
# origin's URL: git reaches it as the local bare repo (url.<path>.insteadOf)
GITHUB = "https://github.com/owner/repo"
GH_REPO = ["-R", "github.com/owner/repo"]  # what every gh call is given

# Two LCD Boards of the throwaway repo's own, and the names their variants give
BOARDS = {"lcd_a": "LCD A v1", "lcd_b": "LCD B v2"}
# The envs released (release, release_*), and one that isn't
PLATFORMIO_INI = """\
[platformio]
boards_dir = boards

[core]
dir = .

[base]
build_flags = -D X '-D GTE_INSTRUMENT="GTE Test"'

[env:release]
board = lcd_a
build_flags = ${base.build_flags}

[env:release_b]
extends = env:release
board = lcd_b

[env:debug_ram]
extends = env:release
"""

CONFTEST = "pytest_plugins = ['gte_report']\n"
PASSING = '''\
def test_one():
    """Passes."""
'''
FAILING = '''\
import pytest
@pytest.fixture
def broken():
    raise RuntimeError("broken")
def test_one():
    """Passes."""
def test_bad():
    """Fails."""
    assert False
def test_broken(broken):
    """Errors."""
'''

# The LCD Board each env's board is for
ENV_BOARDS = {"release": BOARDS["lcd_a"], "release_b": BOARDS["lcd_b"]}

# Stands in for pio run: writes .pio/build/<env>/firmware.bin, an image whose details
# are those below, with FAKE_IMAGES's changes for its env, and generated/version.h.
FAKE_PIO = f"""\
import json, os, struct, sys
from pathlib import Path
sys.path.insert(0, {str(HERE)!r})
from update_common import INFO_FORMAT, INFO_OFFSET, crc, with_info
args = sys.argv[1:]
repo, env = Path(args[args.index("-d") + 1]), args[args.index("-e") + 1]
with open(os.environ["FAKE_PIO_LOG"], "a") as f:
    f.write(env + "\\n")
board = {ENV_BOARDS!r}.get(env, {BOARDS["lcd_a"]!r})
info = dict(lcd_board=board, instrument="GTE Test", version={TAG!r}, size=4096)
info.update(json.loads(os.environ.get("FAKE_IMAGES", "{{}}")).get(env, {{}}))
data = bytearray(bytes(range(256)) * (info["size"] // 256 + 1))[: info["size"]]
struct.pack_into(INFO_FORMAT, data, INFO_OFFSET, b"GTE-IMG\\0", 1, 0, 0, b"", b"", b"")
image = with_info(bytes(data), lcd_board=info["lcd_board"],
                  instrument=info["instrument"], version=info["version"])
if info.get("bad_crc"):
    image = image[:-1] + bytes([image[-1] ^ 0xFF])
out = repo / ".pio/build" / env
(out / "generated").mkdir(parents=True, exist_ok=True)
(out / "firmware.bin").write_bytes(image)
(out / "generated/version.h").write_text('#define GTE_CORE_VERSION "v0.9.9"\\n')
"""

# Stands in for gh: logs each call; "release view" finds a release only if
# FAKE_GH_EXISTS is set (to "draft" for a draft); "release create" copies its files to
# FAKE_GH_OUT.
FAKE_GH = """\
import json, os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
call = {"args": args}
if args[:2] == ["release", "view"]:
    exists = os.environ.get("FAKE_GH_EXISTS")
    if not exists:
        print("release not found", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"tagName": args[2], "isDraft": exists == "draft"}))
elif args[:2] == ["release", "create"]:
    out = Path(os.environ["FAKE_GH_OUT"])
    out.mkdir(exist_ok=True)
    notes = args[args.index("--notes-file") + 1]
    call["notes"] = Path(notes).read_text()
    for a in args[2:]:
        if Path(a).is_file() and a != notes:
            shutil.copy(a, out)
with open(os.environ["FAKE_GH_LOG"], "a") as f:
    f.write(json.dumps(call) + "\\n")
"""


def clean_env(**extra) -> dict:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("GIT_", "PYTEST", "GTE_"))
    }
    env.update(
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@t",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@t",
        GTE_HOOK_PYTHON=sys.executable,
        GTE_HOOK_HARDWARE="present",
    )
    env.update(extra)
    return env


def git(repo: Path, *args: str, env: dict | None = None) -> str:
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env or clean_env(),
    )
    assert r.returncode == 0, f"git {' '.join(args)}: {r.stderr}"
    return r.stdout.strip()


def executable(path: Path, source: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{source}")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class Repo:
    """A throwaway repo to release, its origin, and the fakes' logs."""

    def __init__(self, top: Path):
        self.top = top
        self.path = top / "repo"
        self.origin = top / "origin.git"
        self.bin = top / "bin"
        self.out = top / "published"
        self.pio_log = top / "pio.log"
        self.gh_log = top / "gh.log"

    def init_git(self) -> None:
        """A new git repo, with a bare repo as origin, reached as GITHUB."""
        git(self.top, "init", "-q", "--bare", str(self.origin))
        git(self.path, "init", "-q", "-b", "main")
        git(self.path, "remote", "add", "origin", GITHUB)
        self.set_origin(GITHUB)

    def set_origin(self, url: str) -> None:
        """Make origin url, which git reaches as the local bare repo."""
        git(self.path, "remote", "set-url", "origin", url)
        git(self.path, "config", f"url.{self.origin}.insteadOf", url)

    def commit(self, msg: str, **env) -> None:
        """Commit everything, through the pre-commit hook."""
        git(self.path, "add", "-A")
        git(self.path, "commit", "-qm", msg, env=clean_env(**env))

    def tag_and_push(self, tag: str = TAG) -> None:
        git(self.path, "tag", tag)
        git(self.path, "push", "-q", "origin", "main", tag)

    def run(self, answers: str = "publish\n", **env) -> subprocess.CompletedProcess:
        """Runs the release script in the repo, typing answers."""
        e = clean_env(
            **{
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "GTE_RELEASE_PIO": str(self.bin / "pio"),
                "FAKE_PIO_LOG": str(self.pio_log),
                "FAKE_GH_LOG": str(self.gh_log),
                "FAKE_GH_OUT": str(self.out),
                **env,
            }
        )
        return subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=self.path,
            input=answers,
            capture_output=True,
            text=True,
            env=e,
            timeout=600,
        )

    def built(self) -> list[str]:
        return self.pio_log.read_text().split() if self.pio_log.exists() else []

    def gh_calls(self) -> list[dict]:
        if not self.gh_log.exists():
            return []
        return [json.loads(line) for line in self.gh_log.read_text().splitlines()]

    def created(self) -> list[dict]:
        """The gh release create calls."""
        return [c for c in self.gh_calls() if c["args"][:2] == ["release", "create"]]


def make_repo(top: Path, tests: str = PASSING) -> Repo:
    """A repo whose HEAD is tagged v1.2.3 and pushed, with the hook's report of it."""
    r = Repo(top)
    p = r.path
    (p / "hardware_tests").mkdir(parents=True)
    (p / ".githooks").mkdir()
    for name in ("gte_project.py", "gte_report.py", "gte_chunks.py", "rigs.py"):
        shutil.copy(HERE / name, p / "hardware_tests")
    shutil.copy(REPO / ".githooks/pre-commit", p / ".githooks")
    (p / "hardware_tests/conftest.py").write_text(CONFTEST)
    (p / "hardware_tests/test_dummy.py").write_text(tests)
    (p / "platformio.ini").write_text(PLATFORMIO_INI)
    for board, name in BOARDS.items():
        (p / "boards").mkdir(exist_ok=True)
        (p / f"boards/{board}.json").write_text(
            json.dumps(
                {"build": {"variant": board, "arduino": {"variant_h": f"v_{board}.h"}}}
            )
        )
        (p / f"variants/{board}").mkdir(parents=True)
        (p / f"variants/{board}/v_{board}.h").write_text(
            f'#define GTE_LCD_BOARD "{name}"\n'
        )
    (p / "docs").mkdir()
    (p / "docs/notes.md").write_text("notes\n")
    (p / ".gitignore").write_text(".pio/\n__pycache__/\nhardware_tests/logs/\n")
    r.init_git()
    git(p, "config", "core.hooksPath", ".githooks")
    r.commit("first")
    (p / "docs/notes.md").write_text("release notes\n")
    r.commit("ready to release")
    r.tag_and_push()
    r.bin.mkdir()
    executable(r.bin / "pio", FAKE_PIO)
    executable(r.bin / "gh", FAKE_GH)
    return r


@pytest.fixture
def repo(tmp_path) -> Repo:
    return make_repo(tmp_path)


def refused(r: Repo, result: subprocess.CompletedProcess, reason: str) -> None:
    """The script stopped, saying why, before building or publishing anything."""
    out = result.stdout + result.stderr
    assert result.returncode != 0, out
    assert reason in out, out
    assert r.built() == []
    assert r.created() == []


@pytest.mark.parametrize(
    "tag", [None, "v1.2", "v1.2.3-rc1", "foo"], ids=["none", "short", "rc", "foo"]
)
def test_refuses_untagged_head(tmp_path, tag):
    """Runs the release script on a commit without a version tag: it refuses, saying
    HEAD isn't on a vMAJOR.MINOR.PATCH tag, and builds and publishes nothing.

    | Case | HEAD's tag |
    |---|---|
    | none | no tag |
    | short | v1.2 |
    | rc | v1.2.3-rc1 |
    | foo | foo |
    """
    r = make_repo(tmp_path)
    git(r.path, "tag", "-d", TAG)
    if tag:
        r.tag_and_push(tag)
    refused(r, r.run(), "not on a version tag")


def test_refuses_head_past_tag(repo):
    """Runs the release script one commit after the v1.2.3 tag: it refuses, saying
    HEAD isn't on a version tag, and builds and publishes nothing."""
    (repo.path / "docs/notes.md").write_text("after the tag\n")
    repo.commit("after the tag")
    refused(repo, repo.run(), "not on a version tag")


@pytest.mark.parametrize("where", ["local", "moved"])
def test_refuses_unpushed_tag(repo, where):
    """Runs the release script on a version tag that origin doesn't have, or has on
    another commit: it refuses, saying the tag isn't pushed, and publishes nothing.

    | Case | The tag on origin |
    |---|---|
    | local | missing |
    | moved | on HEAD's parent |
    """
    git(repo.path, "push", "-q", "origin", f":refs/tags/{TAG}")
    if where == "moved":
        git(repo.path, "tag", "-f", TAG, "HEAD^")
        git(repo.path, "push", "-q", "origin", TAG)
        git(repo.path, "tag", "-f", TAG, "HEAD")
    refused(repo, repo.run(), "not pushed")


@pytest.mark.parametrize("change", ["staged", "unstaged", "untracked"])
def test_refuses_dirty_tree(repo, change):
    """Runs the release script on a tagged commit with changes in the working tree: it
    refuses, saying the tree isn't clean, and publishes nothing.

    | Case | The change |
    |---|---|
    | staged | an edit, staged |
    | unstaged | an edit, not staged |
    | untracked | a new file, not added |
    """
    if change == "untracked":
        (repo.path / "docs/new.md").write_text("new\n")
    else:
        (repo.path / "docs/notes.md").write_text("edited\n")
        if change == "staged":
            git(repo.path, "add", "docs/notes.md")
    refused(repo, repo.run(), "not clean")


def retag(r: Repo) -> None:
    """Moves the tag to HEAD, on origin too."""
    git(r.path, "tag", "-f", TAG)
    git(r.path, "push", "-qf", "origin", "main", TAG)


def commit_unhooked(r: Repo, msg: str, *args: str) -> None:
    """Commits everything without the pre-commit hook, so the report stays as it was."""
    git(r.path, "add", "-A")
    git(r.path, "commit", "-q", "--no-verify", *args, "-m", msg)


@pytest.mark.parametrize("case", ["parent", "staged", "unstaged", "missing"])
def test_refuses_report_of_other_code(repo, case):
    """Runs the release script on a tagged commit whose hardware report isn't of
    exactly that commit's code: it refuses, saying so, and publishes nothing.

    | Case | The report |
    |---|---|
    | parent | of the commit before, committed again unchanged |
    | staged | of the same parent, but the commit was changed after the hook ran |
    | unstaged | made with an unstaged change in the working tree |
    | missing | removed |
    """
    notes = repo.path / "docs/notes.md"
    if case == "parent":
        notes.write_text("no hook\n")
        commit_unhooked(repo, "no hook")
    elif case == "staged":
        notes.write_text("amended\n")
        commit_unhooked(repo, "ready to release", "--amend")
    elif case == "unstaged":
        notes.write_text("staged\n")
        git(repo.path, "add", "docs/notes.md")
        (repo.path / "docs/other.md").write_text("left out\n")
        git(repo.path, "commit", "-qm", "with an unstaged change", env=clean_env())
        (repo.path / "docs/other.md").unlink()
    else:
        (repo.path / REPORT).unlink()
        commit_unhooked(repo, "no report")
    retag(repo)
    reason = "no hardware report" if case == "missing" else "not of this code"
    refused(repo, repo.run(), reason)


def test_refuses_tests_not_run(repo):
    """Runs the release script on a tagged commit made with GTE_SKIP_TESTS=1, whose
    report says "not run": it refuses, saying the tests weren't run, and publishes
    nothing."""
    (repo.path / "docs/notes.md").write_text("skipped\n")
    repo.commit("skipped", GTE_SKIP_TESTS="1")
    retag(repo)
    refused(repo, repo.run(), "tests were not run")


@pytest.mark.parametrize(
    "exists, reason",
    [("1", "already has a Release"), ("draft", "has a draft Release")],
    ids=["published", "draft"],
)
def test_refuses_existing_release(repo, exists, reason):
    """Runs the release script on a tag that already has a GitHub Release: it refuses,
    saying so, and builds and publishes nothing.

    | Case | The Release on GitHub |
    |---|---|
    | published | published |
    | draft | a draft, as a publish that failed partway leaves it |
    """
    refused(repo, repo.run(FAKE_GH_EXISTS=exists), reason)


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"release": {"version": "v9.9.9"}}, "v9.9.9, not v1.2.3"),
        ({"release_b": {"instrument": "Other"}}, "Instrument is Other, not GTE Test"),
        ({"release": {"lcd_board": "LCD B v2"}}, "LCD B v2, not LCD A v1"),
        ({"release": {"bad_crc": True}}, "CRC-32"),
        ({"release": {"size": 1024 * 1024 + 256}}, "over one flash bank"),
    ],
    ids=["version", "instrument", "lcd-board", "crc", "size"],
)
def test_refuses_wrong_image_details(repo, change, reason):
    """Runs the release script where a built image's details are wrong: it refuses,
    saying what is wrong, and publishes nothing.

    | Case | The image built |
    |---|---|
    | version | release's says v9.9.9, not the tag |
    | instrument | release_b's names Other, not its GTE_INSTRUMENT, GTE Test |
    | lcd-board | release's names its LCD Board as LCD B v2, not its board's LCD A v1 |
    | crc | release's last byte changed after its CRC-32 was stamped |
    | size | release's is 1 MB and 256 B, over one flash bank |
    """
    r = repo.run(FAKE_IMAGES=json.dumps(change))
    out = r.stdout + r.stderr
    assert r.returncode != 0, out
    assert reason in out, out
    assert repo.created() == []


def test_failed_tests_listed_and_need_typing(tmp_path):
    """Releases a tag whose report has a failed and an errored test: it names both and
    asks for the version to be typed. "v1.2" stops it before building; "v1.2.3" goes
    on to publish."""
    r = make_repo(tmp_path, FAILING)
    first = r.run("v1.2\npublish\n")
    out = first.stdout + first.stderr
    assert first.returncode != 0, out
    assert "test_bad" in out and "test_broken" in out, out
    assert "test_one" not in out, out
    assert "Type v1.2.3" in out, out
    assert r.built() == [] and r.created() == []
    second = r.run("v1.2.3\npublish\n")
    assert second.returncode == 0, second.stdout + second.stderr
    assert len(r.created()) == 1


def test_passing_report_needs_no_failure_confirmation(repo):
    """Runs the release script on a tag whose tests all passed, typing only "publish":
    it publishes without asking about failed tests."""
    r = repo.run("publish\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "failed" not in r.stdout, r.stdout
    assert len(repo.created()) == 1


@pytest.mark.parametrize(
    "answer", ["yes\n", "Publish\n", ""], ids=["yes", "capital", "none"]
)
def test_publish_needs_confirmation(repo, answer):
    """Runs the release script and answers its last question, whether to publish the
    Release publicly, with anything but "publish": nothing is published.

    | Case | Typed |
    |---|---|
    | yes | yes |
    | capital | Publish |
    | none | nothing (end of input) |
    """
    r = repo.run(answer)
    assert r.returncode != 0, r.stdout + r.stderr
    assert "publicly" in r.stdout, r.stdout
    assert repo.built() == ["release", "release_b"]
    assert repo.created() == []


BIN_A = "gte-test_v1.2.3_lcd-a-v1"
BIN_B = "gte-test_v1.2.3_lcd-b-v2"


def test_publishes_per_lcd_board(repo):
    """Releases a repo with release envs for two LCD Boards and a debug env: only the
    release envs are built, and one full GitHub Release gets each LCD Board's .bin,
    .json and .sha256.

    The files are named by Instrument, version and LCD Board."""
    r = repo.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert repo.built() == ["release", "release_b"]
    (create,) = repo.created()
    args = create["args"]
    assert args[:4] == ["release", "create", TAG, "--verify-tag"]
    assert "--prerelease" not in args and "--draft" not in args
    names = {
        f"{b}{ext}" for b in (BIN_A, BIN_B) for ext in (".bin", ".json", ".sha256")
    }
    assert {Path(a).name for a in args if Path(a).suffix} >= names
    assert {p.name for p in repo.out.iterdir()} == names
    image = (repo.out / f"{BIN_B}.bin").read_bytes()
    assert read_info(image).lcd_board == "LCD B v2"


def test_description_file(repo):
    """Releases the repo and reads LCD Board LCD A v1's .json: it gives the version,
    LCD Board, Instrument, GTE Core version, size, CRC-32 and SHA-256 of its .bin, and
    no IO Expander version yet."""
    assert repo.run().returncode == 0
    image = (repo.out / f"{BIN_A}.bin").read_bytes()
    assert json.loads((repo.out / f"{BIN_A}.json").read_text()) == {
        "version": TAG,
        "lcd_board": "LCD A v1",
        "instrument": "GTE Test",
        "core_version": "v0.9.9",
        "size": 4096,
        "crc32": f"{read_info(image).crc:08X}",
        "sha256": hashlib.sha256(image).hexdigest(),
        "io_expander_version": None,
    }


def test_checksum_file(repo):
    """Releases the repo and checks each .bin against its .sha256 with sha256sum -c:
    both pass."""
    assert repo.run().returncode == 0
    for name in (BIN_A, BIN_B):
        r = subprocess.run(
            ["sha256sum", "-c", f"{name}.sha256"],
            cwd=repo.out,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0 and f"{name}.bin: OK" in r.stdout, r.stdout + r.stderr


def test_release_notes(tmp_path):
    """Releases Core's test Application with a failed test: the notes say first that it
    is a release of the test Application, link REPORT.html at the tag and name the
    failed tests."""
    r = make_repo(tmp_path, FAILING)
    assert r.run("v1.2.3\npublish\n").returncode == 0
    (create,) = r.created()
    notes = create["notes"]
    assert notes.splitlines()[0].startswith("This is a release of GTE Core's test")
    report = f"{GITHUB}/blob/{TAG}/hardware_tests/REPORT.html"
    assert report in notes
    assert "test_bad" in notes and "test_broken" in notes
    assert "test_one" not in notes


@pytest.mark.test_app  # Core's checkout as the repo under test
def test_real_build(tmp_path):
    """Releases a copy of this Core, tagged v1.0.0, building its release env for real:
    the published .bin's details say v1.0.0, the GTE Test Instrument and LCD Board
    P0004-PCB-001 v1.

    The copy is this checkout as it stands, with a report written for its tagged
    commit (the real suite isn't run). Takes about a minute."""
    r = Repo(tmp_path)
    p = r.path
    instrument_repo.copy_core(p)
    # The libraries this checkout already fetched, so the build needs no internet
    fetched = REPO / ".pio/libdeps/debug_eeprom"
    if fetched.is_dir():
        shutil.copytree(fetched, p / ".pio/libdeps/release", symlinks=True)
    r.init_git()
    git(p, "add", "-A")
    git(p, "commit", "-qm", "first")
    (p / "docs/notes.md").write_text("released\n")
    git(p, "add", "-A")
    (p / REPORT).write_text(gte_report.page(gte_report._header(p, "1 passed", 1.0)))
    git(p, "add", REPORT)
    git(p, "commit", "-qm", "release")
    r.tag_and_push("v1.0.0")
    r.bin.mkdir()
    executable(r.bin / "gh", FAKE_GH)
    result = r.run(GTE_RELEASE_PIO=str(PIO))
    assert result.returncode == 0, (result.stdout + result.stderr)[-4000:]
    (image,) = r.out.glob("*.bin")
    assert image.name == "gte-test_v1.0.0_p0004-pcb-001-v1.bin"
    info = read_info(image.read_bytes())
    assert (info.version, info.instrument, info.lcd_board) == (
        "v1.0.0",
        "GTE Test",
        "P0004-PCB-001 v1",
    )


RELEASE_B = "[env:release_b]\n"


@pytest.mark.parametrize(
    "old, new, reason",
    [
        (
            RELEASE_B,
            RELEASE_B + """build_flags = -D X '-D GTE_INSTRUMENT="Other"'\n""",
            "more than one Instrument",
        ),
        (RELEASE_B, RELEASE_B + "build_flags = -D X\n", "don't set GTE_INSTRUMENT"),
        ("board = lcd_b", "board = lcd_a", "same LCD Board"),
    ],
    ids=["two-instruments", "no-instrument", "same-board"],
)
def test_refuses_release_env_settings(repo, old, new, reason):
    """Runs the release script where release_b's settings in platformio.ini don't fit
    release's: it refuses, saying why, and builds and publishes nothing.

    | Case | release_b |
    |---|---|
    | two-instruments | its GTE_INSTRUMENT is Other, release's GTE Test |
    | no-instrument | its build_flags don't set GTE_INSTRUMENT |
    | same-board | its board is release's, lcd_a |
    """
    ini = repo.path / "platformio.ini"
    ini.write_text(ini.read_text().replace(old, new))
    repo.commit("release_b changed")
    retag(repo)
    refused(repo, repo.run(), reason)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/owner/repo.git",
        "git@github.com:owner/repo.git",
        "ssh://git@github.com/owner/repo",
    ],
    ids=["https", "scp", "ssh"],
)
def test_publishes_to_origin(repo, url):
    """Releases a repo whose origin is on GitHub, written each way git allows: every gh
    call names origin's repo, github.com/owner/repo, rather than gh's own default.

    | Case | origin's URL |
    |---|---|
    | https | https://github.com/owner/repo.git |
    | scp | git@github.com:owner/repo.git |
    | ssh | ssh://git@github.com/owner/repo |
    """
    repo.set_origin(url)
    r = repo.run()
    assert r.returncode == 0, r.stdout + r.stderr
    calls = repo.gh_calls()
    assert calls and all(c["args"][-2:] == GH_REPO for c in calls), calls


def test_refuses_origin_not_on_github(repo):
    """Runs the release script in a repo whose origin is a folder, not a GitHub repo:
    it refuses, saying so, and builds and publishes nothing."""
    git(repo.path, "remote", "set-url", "origin", str(repo.origin))
    refused(repo, repo.run(), "origin is not a GitHub repo")
