# GTE Firmware

Firmware for Generic Test Equipment: a common platform of boards and software from which multiple M0WUT test instruments are built.

## Hardware

**GTE**:
Generic Test Equipment, the shared platform (boards, enclosure and core firmware) that every Instrument is built on.
_Avoid_: testkit, generic board

**Instrument**:
One concrete GTE product: an LCD Board, an IO Board model and an Instrument Board, together with that Instrument's firmware.
_Avoid_: device, unit, test equipment

**LCD Board**:
The front-panel board (P0004-PCB-001) with the main MCU, TFT, buttons, buzzer, Ethernet, SD card, USB and the user IO connectors.
_Avoid_: main board, generic board, MCU board

**IO Board**:
The board that the LCD Board connects to and draws power from (P0004-PCB-002 is the first IO Board model). It handles power-source muxing and has the Source LEDs, the fans and the IO Expander.
_Avoid_: baseboard, power board

**IO Board model**:
One of a small number of IO Board designs, identified by a model number in its Board Identity. Models differ in what is fitted (power sources, fans), but share one IO Expander register map and one set of IO Expander versions.
_Avoid_: IO Board revision, IO Board type

**IO Expander**:
The microcontroller on an IO Board (an STM32F030 on P0004-PCB-002) that presents that board's fixed functions (power-source status, Source LEDs, fans) to the LCD Board over I2C. Every IO Board model has one, all with the same register map, so a given version behaves the same on any of them. It offers no general-purpose IO: an Instrument that needs IO has it on its Instrument Board.
_Avoid_: coprocessor, slave MCU, GPIO expander

**Valid source**:
A power source on the IO Board that is present and able to power GTE.
_Avoid_: available source, present source

**Selected source**:
A Valid source that the IO Board is currently drawing power from.
_Avoid_: active source, current source

**Source LED**:
The RGB LED for one power source on the IO Board, showing that source's input state. The IO Expander drives it by itself, so it works even when the LCD Board is unpowered; the Power Service can take it over.
_Avoid_: power LED, status LED

**Board Identity**:
The write-protected record on an IO Board or Instrument Board, written in factory test, that states its type, revision and serial number.
_Avoid_: board ID, board info, ID EEPROM

**Instrument Board**:
The instrument-specific hardware fitted in the GTE enclosure's custom space. Each Instrument has its own design.
_Avoid_: daughterboard, custom hardware, add-on board

**Connected PC**:
The computer plugged into the LCD Board's USB device port.
_Avoid_: host, USB host, computer

**USB stick**:
A mass-storage device plugged into the LCD Board's USB-A port.
_Avoid_: flash drive, thumb drive, USB drive, pen drive

**Volume**:
A storage medium the firmware can log to: the SD card or the USB stick. Each Volume appears to the Connected PC as one drive.
_Avoid_: disk, drive, LUN, partition

**Application Logging**:
The state, set by the Application Service, in which the Instrument is collecting data as part of a measurement and recording it to its Volumes. While it is on, the clock is not corrected, so the timestamps on collected data stay consistent.
_Avoid_: Logging (on its own), recording, capture, data logging

**Debug log**:
The files of log messages a Service would print on the debug UART (every Service's in one file, the Application Service's also in a file of its own), written to each Volume enabled for them that GTE owns. Separate from the data collected during Application Logging.
_Avoid_: event log, system log, Logging

**Log level**:
A Service's threshold for its own log messages (debug, info, warning, error, critical). Messages below it are neither printed on the debug UART nor saved to the log files.
_Avoid_: verbosity, debug level

**PC Access**:
The per-Volume setting that hands the Volume to the Connected PC. While it is off (the default after every power-up), only the firmware uses the Volume and the Connected PC sees no medium; while it is on, the Connected PC owns the Volume and the firmware does not write to it.
_Avoid_: passthrough mode, USB mode, Locked, unlocked

**Format**:
Making an empty filesystem on a Volume, erasing everything on it. Offered only while GTE owns the Volume, and always confirmed.
_Avoid_: erase, wipe, initialise

**Soft Key**:
One of the four buttons below the LCD, whose meaning on the current screen is shown by the Soft Key Legend.
_Avoid_: hard key, arrow key, up/down/left/right button

**Soft Key Legend**:
The on-screen labels over the bottom of the page showing what each Soft Key does. It is always visible, except on Application pages in local operation, where it hides after 5 s without a press; the first press after that only shows it again. In remote operation it shows only Local.
_Avoid_: button bar, hint bar, menu bar

**Remote operation**:
The state while a SCPI session is open and has not sent `SYST:LOC`: every Soft Key but Local is refused, on every page. A new session or `SYST:REM` starts it; `SYST:LOC` or the session's end stops it. The opposite is local operation.
_Avoid_: remote mode, locked, lockout

**Local**:
Soft Key 4 in remote operation, held 3 s: it closes the SCPI session and returns the Instrument to local operation. A USB port open at that moment is ignored until DTR goes low then high.
_Avoid_: Go to Local, unlock

**Factory Reset**:
Returning every Service to its default Config Parameters by rebuilding the config storage from scratch.
_Avoid_: wipe, format, reset to defaults (that is one Service only)

**Buzzer**:
The passive sound output on the LCD Board, sounding one 600 Hz tone. The UI Service owns it, with one Config Parameter for each use: key presses, the startup Morse, Warnings, Fatal Errors and remote operation.
_Avoid_: speaker

## Firmware

**GTE Core**:
The firmware common to every Instrument, versioned on its own and included by each Instrument's firmware.
_Avoid_: generic firmware, base firmware, framework

**Instrument Firmware**:
The firmware for one Instrument: GTE Core plus that Instrument's Application Service, any other Services it adds, and its Instrument Board definitions. Its version is the Instrument's, from the Instrument's repo; GTE Core's own version is shown beside it. There is no firmware without an Application.
_Avoid_: application, project

**Release**:
A published version of one Instrument's **Instrument Firmware**, offered to GTEs from that Instrument's GitHub repo. It names the one IO Expander version it was tested with. Core's own Releases are of its test Application, for testing only.
_Avoid_: build, package, OTA image

**Update**:
Replacing the **Instrument Firmware** a GTE is running with another **Release**, and bringing the **IO Expander** to the version that Release names.
_Avoid_: upgrade, OTA, flashing (that is over an STLINK, or the ROM's USB DFU bootloader on LCD Board v2, and has no Trial)

**Trial**:
The first 60 s of an **Update**'s new firmware, in which it must show that it is healthy before it is kept. No config is saved until it passes.
_Avoid_: probation, test boot, confirmation period

**Rollback**:
GTE returning by itself to the firmware it ran before, because the new one failed its **Trial**. Flashing an older **Release** is not a Rollback.
_Avoid_: downgrade, revert, recovery

**Protocol version**:
The number of the IO Expander register map, and the first number of every IO Expander version. Any change to the map raises it, additions included, and GTE works only with an **IO Expander** that has exactly the one it expects.
_Avoid_: register map version, interface version

**Service**:
A firmware module responsible for exactly one element of the system. A Service may or may not own hardware, and has Config Parameters and Status Values.
_Avoid_: module, task, driver

**Application Service**:
The one Service per Instrument that handles that Instrument's own behaviour, including registering the sensors on its Instrument Board.
_Avoid_: Instrument Service, custom service, instrument-specific service

**Application page**:
One of the Application's own LCD screens, showing whatever the Instrument needs (a voltage reading, say). An Application registers any number, including none; they come first in the page carousel, before one page per Service and the Warnings page. Not the Application Service's page, which lists its Config Parameters and Status Values like any other Service's.
_Avoid_: Home screen, Application screen

**Channel Colour**:
One of GTE Core's eight default colours for an Application's channels, traces or series, the same on the LCD and the web pages: Channel 1 is M0WUT orange, then light blue, light green, pink, yellow, purple, mint and indigo. An Application may use any of them, in any order (one that uses orange as its accent can start at Channel 2); numbers outside 1 to 8 wrap round (9 is Channel 1, 0 is Channel 8).
_Avoid_: palette, trace colour, series colour

**Icon Window**:
The 170 × 20 px rectangle at the top right of every page in the carousel, where Core draws its status icons in fixed slots (remote operation, Application Logging, the Connected PC, Ethernet, the **Time source**, each Volume, the Warning temperature, Warnings). Application pages keep clear of it by convention, since it is drawn over them. It is not a full-width bar, and it has no clock.
_Avoid_: status bar, indicator, notification area

**Helper**:
Shared infrastructure used by every Service (logging, time, EEPROM access, the Service registry). A Helper is not a Service and has no Config Parameters.
_Avoid_: utility, manager

**Board Helper**:
The Helper that reads the Board Identities at startup and tells Services which IO Board and Instrument Board are fitted.
_Avoid_: IO Board Service, board manager

**Config Parameter**:
A user-editable setting belonging to a Service. It is saved to the LCD Board EEPROM and loaded at startup.
_Avoid_: setting, option, config field

**Apply Mode**:
How a change to a Config Parameter takes effect: **Live** (the Service uses the new value straight away) or **Reset** (the change is saved and takes effect after the device restarts).
_Avoid_: update mode, reload type

**Colour Parameter**:
A **Config Parameter** holding a colour, stored as RGB and written `#RRGGBB`. Its default is usually a **Channel Colour**. The web page offers a colour picker with the eight Channel Colours as presets, named Colour 1 to Colour 8; the LCD offers only those eight; SCPI and Home Assistant use the `#RRGGBB` text.
_Avoid_: RGB parameter, colour setting, hex colour

**Secret Config Parameter**:
A Config Parameter that can be set but never read back, such as a password.
_Avoid_: hidden field, private setting

**Editor**:
The on-device screen for changing one Config Parameter, opened with Edit from a Service page's selection list. It works on a copy until Save.
_Avoid_: settings dialog, input box

**Editable character list**:
Every character a text Config Parameter may hold (`A–Z a–z 0–9 space . - _ @ ! # $ % & * + / : = ?`), in the order the text Editor cycles through them. Every path that sets text (web page, SCPI, Home Assistant, the device) refuses anything else.
_Avoid_: charset, allowed characters

**Fatal Error**:
A failure, raised by any Service, after which the device stops all normal operation and shows the failure until it is restarted.
_Avoid_: crash, panic, hard fault

**Pending Operation**:
Long work that a set command, a Soft Key, the web page or the Application started and that is still running, such as a Format or an Application's measurement; its owner begins it when the work starts and ends it when the work is done, and *OPC?, *OPC and *WAI wait until none is left.
_Avoid_: job, task, background command, overlapped command (that is the SCPI command that starts one)

**Teardown**:
The routine that makes a cancellable Pending Operation's hardware safe at once, called by Core (ABORt, *RST, the Abort key or button, or a Fatal Error) and never by its owner; it uses polled hardware only, and the operation ends as cancelled.
_Avoid_: cancel handler, cleanup, abort callback

**Sensor**:
One measured quantity (temperature, voltage, current, power or fan speed) from one physical source, owned by the Service that handles that quantity.
_Avoid_: probe, channel, measurement point

**Warning temperature**:
The threshold above which a temperature Sensor raises a Warning and every fan runs at full speed while the Instrument keeps running.
_Avoid_: overtemperature, thermal warning

**Critical temperature**:
The threshold above which a temperature Sensor causes a Fatal Error, with every fan at full speed and the Application shut down.
_Avoid_: overtemperature, thermal shutdown, overheat

**Warning**:
A problem the device can carry on through: a condition that pops up briefly when raised and stays listed until the user or the raising code clears it.
_Avoid_: alert, notification, alarm

**Error Code**:
The stable number identifying a Warning or Fatal Error, together with its default message: 100 × (ServiceId + 1) plus a number unique within that Service, with the lowest range reserved for problems outside any Service.
_Avoid_: fault code, error id, warning id

**Time source**:
Something that tells GTE the time, ranked by quality: a GNSS Receiver outranks NTP. The highest-ranked one that can currently tell the time is in charge, and the others' corrections are ignored.
_Avoid_: clock source, reference, time server (for a GNSS Receiver)

**Primary clock**:
The time zone of every time GTE shows or records: UTC plus a fixed offset, or, under **Auto-BST**, UK time. An Instrument may show a secondary clock beside it, which is its own.
_Avoid_: local time, wall clock, system time

**Auto-BST**:
The **Primary clock** setting under which GTE follows UK rules, GMT in winter and BST in summer, changing at 01:00 UTC on the last Sundays of March and October; while it is on, the fixed offset is not used.
_Avoid_: DST, summer time, daylight saving

**Status Value**:
A read-only, live value a Service reports about itself, such as whether something is running.
_Avoid_: status field, telemetry, reading
