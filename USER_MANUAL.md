# GTE User Manual

For people using a GTE unit: setting it up, using it from its front panel, web page,
SCPI and Home Assistant, and keeping its firmware up to date. Terms are as in
[GLOSSARY.md](GLOSSARY.md). Writing an Instrument's firmware is covered in
[APPLICATION_SOFTWARE_GUIDE.md](APPLICATION_SOFTWARE_GUIDE.md).

> **Skeleton.** Each section below says what it will cover.

## Contents

1. [Installing an update by hand](#installing-an-update-by-hand)

## Installing an update by hand

To be written with [#96](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/96).
For when GTE can't install an Update from GitHub by itself (for example when the
certificate check fails): downloading the Release on a PC from its GitHub page, then
putting its `.bin` file in the root folder of a USB stick or SD card: GTE offers it on
the LCD (or `SYSTem:UPDate:INSTall` installs it) and runs it on Trial, rolling back with
Warning 109 if it fails ([#94](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/94)).
