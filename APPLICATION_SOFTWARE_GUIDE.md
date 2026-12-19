# GTE Application Software Guide

For anyone building Instrument Firmware on GTE Core: how to write the Instrument's
Application Service, and what Core does for it. Terms are as in
[GLOSSARY.md](GLOSSARY.md).

> **Skeleton.** Most sections below are still to be written (issue #87). Each one says
> what it will cover.

## Contents

1. [Overview](#overview)
2. [Starting an Application](#starting-an-application)
3. [Boards](#boards)
4. [Config Parameters](#config-parameters)
5. [Status Values](#status-values)
6. [Application pages and Soft Keys](#application-pages-and-soft-keys)
7. [SCPI](#scpi)
8. [Web](#web)
9. [Pending Operations](#pending-operations)
10. [Time](#time)
11. [Logging](#logging)
12. [Warnings and Fatal Errors](#warnings-and-fatal-errors)
13. [Testing on hardware](#testing-on-hardware)
14. [Releasing](#releasing)

## Overview

_To write:_ what GTE Core is and what an Instrument adds; the Services Core runs; where
the Application Service fits; the rules every Service follows (Tick period, priority,
watchdog check-ins, never blocking).

## Starting an Application

_To write:_ subclassing `ApplicationService`
([application_service.h](lib/application_services/src/gte/application_service.h)):
`instrument_name()`, the startup order, and a minimal working example.
`instrument_name()` must return `GTE_INSTRUMENT`, set with
`'-D GTE_INSTRUMENT="<name>"'` in the env's build_flags: an Update image carries it,
and GTE refuses an image for another Instrument. The Instrument's version is never
written by hand: `instrument_version()` is Core's and returns `GTE_INSTRUMENT_VERSION`,
which Core's `scripts/instrument_version.py` takes from the Instrument repo's git. Every
env lists that script after `${gte.extra_scripts}`; [gte.ini](gte.ini) shows an
Instrument's `platformio.ini`. A build without it, or without `GTE_INSTRUMENT`, stops
with an error.

## Boards

_To write:_ IO Board models and Instrument Boards; `AcceptedIoBoards()` and
`AcceptedInstrumentBoards()`; Board Identity; registering an Instrument Board's Sensors.

## Config Parameters

_To write:_ declaring them, types and limits, Apply Modes, Secret Config Parameters,
defaults, and how they reach the LCD, the web page and SCPI (`SYST:GTE:PAR`).

### Colour Parameters

To let the user recolour a channel, trace or display, keep an `lv_color_t` in your
config struct and declare it as a Colour Parameter. Give it a Channel Colour as its
default:

```cpp
struct Config {
  lv_color_t primary = gte::ChannelColour(1);
};
list->Colour("primaryColour", "Primary clock colour", &config_.primary);
```

It is stored as RGB. The default is the Channel Colour as it was when the firmware was
built, so a saved colour doesn't change if a later firmware changes the Channel
Colours. On the web page it is a colour picker with the eight Channel Colours as
presets, named Colour 1 to Colour 8. On the LCD the user picks one of those eight,
drawn as a swatch; a custom colour can only be set from the web page or SCPI, and
shows on the LCD as "Custom", kept unless the user steps to a Channel Colour. SCPI
reads and writes it as a quoted `"#RRGGBB"` (either case in, upper case out), and
anything else gives -224. Home Assistant shows it as a read-only sensor whose state
is the `#RRGGBB` text.

## Status Values

_To write:_ declaring them, updating them, and where they show: LCD, web,
`SYST:GTE:STAT?`, Prometheus `/metrics` and Home Assistant.

## Application pages and Soft Keys

_To write:_ registering Application pages, keeping clear of the Icon Window, the Soft
Key Legend, and Remote operation (Soft Keys other than Local are refused).

### Channel Colours

Colour each of the Instrument's channels, traces or series with its Channel Colour, so
that every GTE Instrument looks alike and an Application's web page matches its LCD
page:

| Channel | Colour | |
|---|---|---|
| 1 | M0WUT orange | `#e1970c` |
| 2 | light blue | `#03a9f4` |
| 3 | light green | `#8bc34a` |
| 4 | pink | `#e91e63` |
| 5 | yellow | `#ffeb3b` |
| 6 | purple | `#9c27b0` |
| 7 | mint | `#1de9b6` |
| 8 | indigo | `#3f51b5` |

- On the LCD: `gte::ChannelColour(n)` in
  [display_service.h](lib/services/src/gte/display_service.h).
- On the web: `GTE.channelColour(n)` from `/gte.js`, or the CSS variable
  `var(--gte-channel-n)`, which `/gte.js` sets on the page.

Any Channel may be used, in any order. Orange is also the UI's accent colour, so an
Application whose page uses orange for other things can start at Channel 2. Numbers
outside 1 to 8 wrap round: 9 is Channel 1 again, and 0 is Channel 8. The background is
`#080808` (`gte::ColourBackground()`).

## SCPI

_To write:_ registering commands through [scpi.h](lib/services/src/gte/scpi.h), errors,
the one session shared by USB and TCP, and Remote operation.

### The `APPLication` root

**All of an Application's own SCPI commands sit under `APPLication:`** (short form
`APPL`), the keyword GTE Core already uses for the Application in
`SYSTem:GTE:APPLication:…`. For example, `APPL:GNSS:FIX?` or `APPL:FETC1:FREQ?`, never
`GNSS:FIX?`. Core never uses that root, so an Application's commands can't collide with
Core's, now or later. Document each command with a `/** @scpi */` block above its
registration: the
[SCPI manual generator](https://github.com/M0WUT/p0004-sw-003_scpi-manual-generator)
builds the Instrument's manual from them and fails on any command outside this root.

### SCPI over TCP (port 5025)

GTE has two SCPI sockets on TCP port 5025, and its Ethernet chip (W5500) has no listen
backlog (issue #86):

- A client that closes its connection and connects again at once is accepted, as long
  as it sends something on each connection (a command, then reading the reply).
- A client that opens and closes connections **without sending anything**, faster than
  about once every 2 ms, may be refused (TCP RST, `ConnectionRefusedError`). Such a
  client should retry.

## Web

_To write:_ registering endpoints under `/api/app/` through
[web.h](lib/services/src/gte/web.h), sessions and passwords, and the limit of three
connections at once.

## Pending Operations

_To write:_ beginning and ending a Pending Operation, how `*OPC?`, `*OPC` and `*WAI`
wait for them, and writing a Teardown.

## Time

Core keeps UTC in `gte::time()` ([time_helper.h](lib/helpers/src/gte/time_helper.h)).
Everything Core shows or records (log lines and files, Data files, Warnings, Status
Values, FAT file times) is in the **Primary clock**'s time, set by CORE's
`primaryUtcOffset` (hours, −12 to +14 in quarter hours) or, with `primaryAutoBst` on,
GMT or BST by UK rules. Text timestamps carry their offset:
`2027-07-01T14:00:00.000+01:00`.

**Time sources.** NTP is Core's. An Application with a GNSS Receiver outranks it:

- `time().SetTime(epoch_ms, TimeSource::kGnss)` sets the clock. Call it whenever the
  receiver has the time; with PPS, call it on the edge with the whole second (it is
  safe from an interrupt). GNSS stays in charge, and NTP is ignored, while it has set
  the time within the last 10 s. While Application Logging is on, corrections are
  held (`SetTimeResult::kHeld`) and applied when it stops.
- `time().SourceLost(TimeSource::kGnss)` on losing the fix ends GNSS's charge at once;
  either way, NTP then syncs straight away.
- `time().InCharge()` says which source is in charge. CORE's `timeSource` Status Value
  and the Icon Window's clock slot (NTP, or the satellite for GNSS) show the source
  the clock is current from.

**Showing times.** `time().Format()` and `time().FormatMs()` give Primary clock
timestamps; `time().PrimaryTime(epoch_ms)` the date and time of day;
`time().OffsetMinutes(epoch_ms)` and `time().PrimaryAutoBst()` the offset and whether it
is Auto-BST's. A secondary clock of the Application's own can follow UK rules with
`TimeHelper::UkOffsetMinutes(epoch_ms)` and be written with `TimeHelper::FormatAt()`.

## Logging

_To write:_ log levels per Service, the Debug log, and Application Logging.

## Warnings and Fatal Errors

_To write:_ Error Codes (ranges per Service), raising and clearing Warnings, and raising
a Fatal Error.

## Testing on hardware

An Instrument repo is tested as Core is: every commit runs Core's hardware tests against
the Instrument's own firmware, plus the Instrument's own tests, and commits the result
as `hardware_tests/REPORT.html` (issue #100). The rigs, the chunks and the report work
as in Core's [README](README.md#testing); this section is what differs.

### Environments

An Instrument's `platformio.ini` has two kinds of env ([gte.ini](gte.ini) shows one):

- **`release`**: what ships, with every debug hook off. As many tests as possible run on
  it, Core's and the Instrument's own: Core's fixtures build and flash it.
- **`debug_<description>`**: only for a test that can't run without it, and as close to
  `release` as it can be: `extends = env:release`, then the one difference. For
  example, `debug_config_in_ram`, with `-D DEBUG_EEPROM` added to `release`'s
  build_flags, keeps the config in RAM. Don't name one `debug_eeprom` or `debug_ram`:
  Core's fixtures take those names to mean the firmware under test, `release`.

An Instrument for more than one LCD Board has one release env for each, `release_<name>`, and the tests run on `release`.

Core's own envs are all `debug_`, as none of them is a real Instrument, but for `release`, which is its test Application under the name the release script builds.

### Setting up

The Instrument repo has Core as its `core/` git submodule, and its own
`hardware_tests/`:

```text
hardware_tests/
  conftest.py         loads Core's test plugins (below)
  requirements.txt    -r ../core/hardware_tests/requirements.txt
  test_<instrument>_*.py
```

`hardware_tests/conftest.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core/hardware_tests"))
from gte_project import PLUGINS  # noqa: E402

pytest_plugins = PLUGINS
```

Add `hardware_tests/.venv/`, `hardware_tests/logs/`, `__pycache__/` and `.pio/` to
`.gitignore`. Once per clone, give it its own venv and turn on Core's pre-commit hook:

```sh
python3 -m venv hardware_tests/.venv
hardware_tests/.venv/bin/pip install -r hardware_tests/requirements.txt
git config core.hooksPath core/.githooks
```

The hook finds Core from its own path and the Instrument as the repo whose `core/`
submodule that is ([hardware_tests/gte_project.py](hardware_tests/gte_project.py)). Every
commit runs the suite, docs-only ones too, unless `GTE_SKIP_TESTS=1` is set.

### What runs

`pytest core/hardware_tests hardware_tests`, from the Instrument repo's root, runs:

- **Core's tests** on the `release` env, but for those marked `test_app`. Those need
  what only Core's test Instrument has (its `TEST` commands and Services, boot
  scenarios, the damaging config actions, another `debug_` env, the shadow
  framebuffer), so they are left out. The report gives how many in its "Core tests left
  out" row, and which Core commit was tested in "GTE Core commit".
- **The Instrument's own tests.**

Every reset starts the firmware as Core's tests expect, whatever the Instrument: Core
reads the words pytest writes over SWD. Each test can start from defaults (the "fresh"
config action: an empty config table, no last-reset record), and the Buzzer stays
silent unless a test is marked `sound`. As the bench has no internet, every build starts
with NTP off there (the offline word, issue #103); `release` ships with it on.

If one of Core's tests fails on an Instrument only because it depends on the test
Instrument (its name, its pages, its own defaults) or on Core's own checkout being the
repo under test, that is a fault in Core, to fix there. Make the test read what it needs
from the firmware under test, so it runs on every Instrument. If it can't, mark it
`test_app` and, in the same change, write its **Instrument version**: a test of the same
behaviour that runs on an Instrument's `release` firmware. It goes in Core, or in the
Instrument's own tests if it needs facts only that Instrument has. Tests of Core's own
checkout (its hook, its release script) need none. If `release` can't show the behaviour
at all, the user decides whether to leave it out. Issue #105 lists the tests still without
an Instrument version.

### Writing an Instrument's own tests

- Name the files `test_<instrument>_*.py`: no test file may have the same name as
  one of Core's.
- Use Core's fixtures from [hardware_tests/gte_fixtures.py](hardware_tests/gte_fixtures.py):
  `scpi` (a SCPI session on the `release` firmware, with a fresh config), `scpi_board`,
  `booted`, `uart`, and `web` from `web_common.py`. Import their helpers from
  `gte_fixtures`.
- Give each test one chunk mark, `instrument1`, `instrument2`, …, starting a new
  number when a chunk passes 45 minutes ([hardware_tests/gte_chunks.py](hardware_tests/gte_chunks.py)).
  A whole chunked run passes both folders: `pytest core/hardware_tests hardware_tests
  --gte-chunk=instrument1`.
- A test that needs a `debug_` env names it: `scpi_board(env="debug_config_in_ram")`.
- Each test's docstring is the report's "What it checks": follow the rules at the top
  of [hardware_tests/gte_report.py](hardware_tests/gte_report.py).

## Releasing

A Release is always a GitHub Release made by Core's release script, never just a pushed
tag. Tag a commit made through the pre-commit hook `vMAJOR.MINOR.PATCH`, push it and the
tag, and run `python3 core/scripts/release.py` from the Instrument repo's root. It
checks the tag, the tree and the hardware report, builds `release` (and each
`release_<name>`), and asks before publishing. Core's [README](README.md#releasing)
has the details.
