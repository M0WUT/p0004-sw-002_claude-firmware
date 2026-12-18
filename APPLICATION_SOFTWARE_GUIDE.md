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

_To write:_ how an Application's tests run in `hardware_tests/`, with a rig, and what the
test docstrings must say.
