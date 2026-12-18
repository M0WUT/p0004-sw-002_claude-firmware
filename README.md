# P0004-SW-002 - Claude Firmware
Experimental writing of the firmware using Claude Code

## Planning and issues

Work is planned with a wayfinder map in GitHub Issues: [#1 GTE Core firmware](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/1). See [docs/issue-tracker.md](docs/issue-tracker.md) for how tickets, blocking and the frontier work. Domain terms are in [GLOSSARY.md](GLOSSARY.md).

## Building

PlatformIO. There is no firmware without an Application: an Instrument's repo has Core as its `core/` git submodule and builds Core with its own Application. An Instrument's environments are `release`, which ships and is tested, and `debug_<description>` for the tests that need a debug build ([gte.ini](gte.ini)). Core's shared settings, and how an Instrument's `platformio.ini` uses them, are in [gte.ini](gte.ini). The board definition is in [boards/](boards/) and [variants/](variants/) (STM32H743VIT6, 25 MHz HSE, 480 MHz core).

This repo's own environments build the test Instrument, whose Application is [hardware_tests/apps/test](hardware_tests/apps/test). It is for testing and never shipped, so every environment is `debug_<description>`, but for `release`, which is `debug_eeprom` under the name the [release script](#releasing) builds. `debug_ram` keeps the config in RAM:

```sh
pio run -e debug_ram -t upload
```

Every firmware carries two versions, each from its own repo's git (the tag, else `<tag>_dev<hash>`, else `<hash>`, plus `_dirty`): `GTE_INSTRUMENT_VERSION`, the Instrument's, which Updates compare and `*IDN?`, Home Assistant and the startup screen show; and `GTE_CORE_VERSION`, Core's own. In this repo the test Application's Instrument version comes from Core's git.

## Testing

All testing is pytest, against the real firmware on a real LCD Board connected through an STLINK-V3 ([hardware_tests/](hardware_tests/)). Set the PC up once from [docs/machine-setup.md](docs/machine-setup.md): packages, groups, udev and polkit rules, the bench network and Docker. Then, once per clone:

```sh
python3 -m venv hardware_tests/.venv
hardware_tests/.venv/bin/pip install -r hardware_tests/requirements.txt
git config core.hooksPath .githooks
```

**Every commit runs the suite** through [.githooks/pre-commit](.githooks/pre-commit) and commits the results as [hardware_tests/REPORT.html](hardware_tests/REPORT.html) (plus `report.xml`), a page to open in a browser. The report says what each test checks, taken from the first paragraph of its docstring (every test must have one); a parametrized test's docstring also holds a table of its cases, which the report shows with each case's result (see [hardware_tests/gte_report.py](hardware_tests/gte_report.py)). A failing test never blocks a commit: **read the report before pushing**. The hook uses a joined report of exactly the staged changes if there is one (see Chunks), runs for every change, docs-only ones too, records "not run" when no STLINK-V3 is attached, and can be skipped with `GTE_SKIP_TESTS=1 git commit ...`. The latest report is also published with the SCPI manual.

Run the suite by hand with `hardware_tests/.venv/bin/pytest hardware_tests -v`. It is **silent**: every reset switches the UI Service's five Buzzer parameters OFF before anything sounds. `--gte-sound` leaves them as configured, and tests that check sounds are marked `sound` so they always do. Bring-up spikes live in [bringup/](bringup/) and are never part of the suite.

The same suite runs in every Instrument repo, on the Instrument's own `release` firmware, with the Instrument's own tests added ([APPLICATION_SOFTWARE_GUIDE.md](APPLICATION_SOFTWARE_GUIDE.md#testing-on-hardware)). A test that needs what only the test Instrument has (its `TEST` commands and Services, boot scenarios, the damaging config actions, another `debug_` env, the shadow framebuffer), or Core's own checkout as the repo under test, is marked `test_app`, and an Instrument's run leaves it out. Each of those features goes through `uses_test_app()` in [hardware_tests/gte_fixtures.py](hardware_tests/gte_fixtures.py), which fails a test without the mark, here too, so a missing mark shows at the next run of this repo.

The Home Assistant tests that use a real Home Assistant need Docker ([docs/machine-setup.md](docs/machine-setup.md)). The session fixture `home_assistant_server` ([hardware_tests/ha_server.py](hardware_tests/ha_server.py)) starts Home Assistant and Mosquitto from [hardware_tests/ha/compose.yaml](hardware_tests/ha/compose.yaml) once per run. Mosquitto listens on the rig's bench address, port 1883. Without Docker those tests are skipped.

To watch a GTE's Status Values in Grafana, see [docs/monitoring.md](docs/monitoring.md): the firmware serves them at `GET /metrics`, and [monitoring/](monitoring/) runs Prometheus and Grafana in Docker.

A test may assume nothing about the state it finds the board, its media or the network in, except that its fixtures put the right firmware on the board. It sets up what it needs, and needn't put anything back, except that a test that erases a medium puts back its `GTE-TEST-MEDIA` file (a person's permission to erase it). A *firmware* fault that needs a particular sequence gets a test that performs that sequence.

### Rigs

A rig is one USB hub and everything below it: an STLINK-V3, the LCD Board's USB device port, and the Ethernet adapter that leads to that LCD Board. A run that needs a board takes a free rig at random, waiting up to 1 h for one (`GTE_BENCH_WAIT_S`); nobody chooses the rig ([hardware_tests/rigs.py](hardware_tests/rigs.py)). Two rigs' runs can share a checkout. A rig is held by its claim file (`/tmp/gte-rig-<STLINK>.claim`) and nothing else; a run's claim lapses as soon as its process has gone, however it ended, and `hardware_tests/.venv/bin/python hardware_tests/rigs.py list` says who holds each rig. Anything else that touches a board takes a rig with `hardware_tests/.venv/bin/python hardware_tests/rigs.py run -- <command>`, which gives the command the rig's STLINK serial number as `GTE_STLINK`. (`pio run -t upload` takes no serial number, so with more than one rig use OpenOCD with `-c "adapter serial $GTE_STLINK"`.)

### Chunks

The whole suite takes longer than a background command may run (2 h), so every test has exactly one chunk mark, such as `pytest.mark.web1`: the Service it most exercises, `basic` for what everything rests on, or `integration` for what is about several Services at once ([hardware_tests/gte_chunks.py](hardware_tests/gte_chunks.py)).

1. Stage the changes. Don't touch the checkout again until every chunk is done: a chunk is refused with unstaged changes, and doesn't count if the code changes while it runs.
2. Run the style checks first: `hardware_tests/.venv/bin/pytest hardware_tests/test_harness.py::test_cpp_style hardware_tests/test_harness.py::test_python_style`. They take seconds and need no rig, so a formatting slip is caught before hours of chunks, and fixing it then doesn't throw any results away.
3. Claim a rig for the whole run: `hardware_tests/.venv/bin/python hardware_tests/rigs.py claim` takes a free one (waiting as a run does) and prints `GTE_RIG_CLAIM=<token>`. Until it is released, only runs with that token use the rig, one at a time, and nobody else gets it, even between chunks. A claim with no run under it lapses after 2 h.
4. Run each chunk with the token: `GTE_RIG_CLAIM=<token> hardware_tests/.venv/bin/pytest hardware_tests --gte-chunk web1`. Its result is saved in `hardware_tests/logs/chunks`.
5. Release the rig after the last chunk: `hardware_tests/.venv/bin/python hardware_tests/rigs.py release <token>`.
6. Join them: `hardware_tests/.venv/bin/pytest hardware_tests --gte-merge`. It refuses unless every chunk's latest complete result is of the same code, firmware version and options, and together they hold every test exactly once. Boards may differ. `--gte-results=DIR` adds results from another checkout.
7. Commit: the hook uses the joined `REPORT.html` and `report.xml` if they are of exactly what is staged.

An agent runs each chunk itself, as a background command (Claude Code's `run_in_background`, which may run 2 h), at most two at once (one running, one waiting under the same token), starting the next as each finishes. Not in subagents: a subagent can't wait that long, and ending its turn kills its background commands. The agent claims the rig, releases it after the last chunk, joins and commits. It opens a PR, unless the user says before the tests start that it may go to `main`.

A plain `hardware_tests/.venv/bin/pytest hardware_tests -v` still runs every test in one go, taking a rig by itself, with no chunks and no claim.

**A new test** goes in the last chunk for its mark (`storage2`) if that stays within 45 min, and otherwise starts the next (`storage3`). Take the times of untouched tests from the last commit's `report.xml`, and of the rest from your own runs. A chunk that grows past 58 min has to be split: the join refuses it.

From the SCPI build on, tests drive the firmware over SCPI on the LCD Board's USB device port, so the bench also needs a USB cable from the IO Board connector (D+/D-/GND) to this PC.

### Fuzz tests

The fuzz tests send the board random, damaged and wrong input on everything it reads from USB and Ethernet, and load it in ways a careless or hostile client might. Real commands with one thing wrong must give the right error and change nothing; after anything else, the board must still be running and answering, without an error logged or memory lost ([hardware_tests/fuzz_common.py](hardware_tests/fuzz_common.py)).

- [hardware_tests/test_fuzz_usb.py](hardware_tests/test_fuzz_usb.py): SCPI over USB, control requests, mass storage commands, reads and writes, damaged filesystems, bus resets and the port opened and closed with every setting.
- [hardware_tests/test_fuzz_scpi.py](hardware_tests/test_fuzz_scpi.py): every SCPI command Core registers, in every spelling, with every kind of wrong argument, over USB and TCP, and the DIAGnostic commands unlocked.
- [hardware_tests/test_fuzz_ethernet.py](hardware_tests/test_fuzz_ethernet.py): SCPI over TCP, the web server, datagrams, NTP and MQTT replies.
- [hardware_tests/test_fuzz_http.py](hardware_tests/test_fuzz_http.py): the web server's limits, every route with every method, slow senders, unread replies and connection floods.
- [hardware_tests/test_fuzz_stress.py](hardware_tests/test_fuzz_stress.py): replies left unread on USB and TCP, the SCPI session fought over, and everything at once.

Not fuzzed: DHCP and DNS replies (dnsmasq holds their ports on this PC), malformed Ethernet, IP and TCP frames (the W5500 handles those in its own hardware, and sending them needs CAP_NET_RAW), and the USB host port (it needs a device that can pretend to be a hostile USB stick).

They are part of the suite, with the same input every time. By hand, `--gte-fuzz-seed=N` gives other input, `--gte-fuzz-cases=N` more or less of it, `--gte-fuzz-cases=A-B` only those cases, to repeat a failure (with the seed and case number it shows), and `--gte-fuzz-scale=K` K times as many cases in every test. For a long run:

```sh
hardware_tests/.venv/bin/pytest hardware_tests -k fuzz --gte-fuzz-seed=2 --gte-fuzz-scale=10
```

No IO Board or Instrument Board exists yet, so tests that need one are expected to fail (xfail). Once the bench has them, `--require-io-board` and `--require-instrument-board` make those tests count.

The storage tests need a microSD card and a USB stick fitted. They only add and remove their own files (`T-*`), except that the firmware itself writes a boot folder (`GTE/NNNN`) at every start and deletes the oldest when there's too little room, and except the Format tests and a few others, which **erase** a medium if its root holds a file named `GTE-TEST-MEDIA` and skip if it doesn't. Every storage and logging test also Formats such a medium back to its whole size first if a test that was cut short left it as a small (8 MB) filesystem. Raw access to the two drives, and mounting them with no desktop session, needs the udev and polkit rules in [docs/machine-setup.md](docs/machine-setup.md).

The network tests also need an isolated Ethernet link to the LCD Board, through the adapter on the rig's hub, with this PC as its DHCP server. Each rig's adapter has a NetworkManager profile and a dnsmasq service of its own ([docs/machine-setup.md](docs/machine-setup.md)). The tests bring the profile up if it's down, and skip if there's no adapter or profile. Two tests take the profile down for a while, so DHCP goes unanswered. Every build starts with NTP off on the bench, which has no internet: pytest writes an offline word over SWD, as it does the silent word, and Core switches `useNtp` off as soon as the Network Service has loaded its config (issue #103). A test may switch it on again.

The web page tests drive this PC's Firefox, headless (Selenium, with the geckodriver that Firefox's snap includes). They skip if either is missing.

## Releasing

A Release is always a GitHub Release made by [scripts/release.py](scripts/release.py), never just a pushed tag: GTEs look for Releases, not tags. Commit through the pre-commit hook, tag the commit `vMAJOR.MINOR.PATCH`, push the commit and the tag, then, from the repo's root:

```sh
python3 scripts/release.py          # in an Instrument repo: python3 core/scripts/release.py
```

It refuses unless HEAD is exactly on that pushed tag, the tree is clean, `hardware_tests/REPORT.html` is the report of exactly that commit's code with the tests run, origin is a GitHub repo and the tag has no Release there yet (`gh` always works on origin's repo, never its own default), and the envs named `release` or `release_<name>` are each for another LCD Board and all set the same `GTE_INSTRUMENT`. Failed tests are listed, and releasing anyway needs the version typed. It then builds those envs, checks each image's details against the tag, the env's `GTE_INSTRUMENT` and its board's LCD Board, shows the files and the notes, and publishes once `publish` is typed: the Release is public at once. Each LCD Board gets `<instrument>_<version>_<lcd board>.bin` (an Update image, also for STLINK and DFU), a `.json` description (versions, LCD Board, size, CRC-32, SHA-256) and a `.sha256` file for `sha256sum -c`. It needs `gh`, logged in.

Core's own Releases are of its test Application, for testing only, and their notes say so first. A new Core reaches users only through an Instrument's Release.

## Web pages

Core's pages are in [web/](web/), gzipped into the firmware by [scripts/web_files.py](scripts/web_files.py). An Instrument's own page is a folder named by `custom_web_dir` in its PlatformIO environment (the test Application's is `hardware_tests/apps/test/web`), with `index.html` served at `/`. The settings pages at `/config` need a password, which the first visitor sets; clear a forgotten one over SCPI with `SYST:GTE:PAR "WEB","password",""`.

## Code style

Enforced by `hardware_tests/test_harness.py` on every commit (see Testing):

- **Python:** formatted with [black](https://black.readthedocs.io/), clean [flake8](https://flake8.pycqa.org/) (defaults, `max-line-length = 88`, see `.flake8`), and clean [pyright](https://github.com/microsoft/pyright) in `standard` mode, as Pylance's "Standard" type checking (`pyrightconfig.json`).
- **C++:** the [Google C++ Style Guide](https://google.github.io/styleguide/cppguide.html): formatted with clang-format (`.clang-format`, Google style) and a clean [cpplint](https://github.com/cpplint/cpplint) run. Third-party code (STM32duino's generic variant files, the FreeRTOS config copy, vendored TinyUSB in `lib/tinyusb`, and the SCPI parser, STM32SD and FatFs fetched by PlatformIO, and uPlot in `web/lib`) is left as delivered, except for what `lib/tinyusb/README.md` lists.
- **Exception:** anything inside a `/** @scpi ... */` block is exempt from linting, because the SCPI manual generator reads it as written.

The tools are pinned in `hardware_tests/requirements.txt`.

## SCPI manual

**[SCPI command manual (PDF)](https://m0wut.github.io/p0004-sw-002_claude-firmware/scpi-manual.pdf)** ([HTML](https://m0wut.github.io/p0004-sw-002_claude-firmware/)) · [latest hardware test report](https://m0wut.github.io/p0004-sw-002_claude-firmware/report.html)

It's generated from the `/** @scpi ... */` comments next to each command's registration (Core's are in `lib/services/src/gte/scpi_core_commands.cc`) by [p0004-sw-003_scpi-manual-generator](https://github.com/M0WUT/p0004-sw-003_scpi-manual-generator) on every push to `main` (see [.github/workflows/scpi-manual.yml](.github/workflows/scpi-manual.yml)). The comment format is described in that repo's README.
