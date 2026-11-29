# Hardware test report

| | |
|---|---|
| Result | 217 passed, 4 skipped |
| Parent commit | 152a04d28d26 |
| Staged changes | sha256:32eda0907eb6bb65 |
| Unstaged changes in working tree | no |
| Firmware version | 152a04d_dirty |
| Board serial (STM32 UID) | 44001F000751343031333736 |
| IO Board | not fitted |
| Instrument Board | not fitted |
| Run | 2026-11-29 16:53:34, 1953.6 s |
| Flash / RAM used | 410,332 / 2,097,152 B, 221,152 / 524,288 B |

## Tests

| Test | What it checks | Result | Time |
|---|---|---|---|
| `hardware_tests/test_boot.py::test_build_fits` | The firmware builds for this board's own definition and fits in flash and RAM. | passed | 4.28 s |
| `hardware_tests/test_boot.py::test_boot_line` | After an SWD reset the boot line appears within 5 s, naming this build. | passed | 8.94 s |
| `hardware_tests/test_boot.py::test_clocks` | The 25 MHz crystal drives PLL1: SYSCLK 480 MHz at VOS0, USB kernel clock 48 MHz from PLL1Q. | passed | 1.67 s |
| `hardware_tests/test_boot.py::test_reset_reboots` | Two SWD resets in a row each give a fresh boot: boot line, reset reason, then CORE initialising. | passed | 3.28 s |
| `hardware_tests/test_config_storage.py::test_values_persist` | Values set through the generic path, including Log levels, survive a reset. Blocks span pages and start mid-page, exercising the driver. | passed | 17.37 s |
| `hardware_tests/test_config_storage.py::test_format_matches_sw001` | The stored bytes (re-read from the chip at boot) follow docs/eeprom.md, checked by an independent model. | passed | 4.48 s |
| `hardware_tests/test_config_storage.py::test_block_grows_and_shifts` | A block that grows is reallocated by shifting; the others keep their data. | passed | 17.83 s |
| `hardware_tests/test_config_storage.py::test_eeprom_full_fatal` | A config too big for the EEPROM is a Fatal Error naming the Service. | passed | 17.00 s |
| `hardware_tests/test_config_storage.py::test_stale_application_block_ignored` | A block for a ServiceId no longer registered stays, ignored. | passed | 4.38 s |
| `hardware_tests/test_config_storage.py::test_migration_chain` | A version 1 block loads in version 2 firmware through the 1->2 hook. | passed | 13.56 s |
| `hardware_tests/test_config_storage.py::test_missing_migration_fatal` | No 1->2 step: a Fatal Error naming the Service and the Soft Keys 1+4 fix. | passed | 32.11 s |
| `hardware_tests/test_config_storage.py::test_downgrade_fatal` | Version 2 data in version 1 firmware is a Fatal Error. | passed | 27.94 s |
| `hardware_tests/test_config_storage.py::test_blank_prompt` | Blank EEPROM: boot stops, prompt repeats every 2 s, no Service, no reset. | passed | 17.14 s |
| `hardware_tests/test_config_storage.py::test_corrupt_block_prompt` | A Service's CRC failure names that Service and says corrupt. | passed | 7.30 s |
| `hardware_tests/test_config_storage.py::test_corrupt_table_prompt` | An allocation table CRC failure names the table. | passed | 7.15 s |
| `hardware_tests/test_config_storage.py::test_hold_key4_reinitialises` | Holding Soft Key 4 for 3 s re-initialises only the failed block; a short hold does nothing. | passed | 11.64 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_keys_at_power_on` | Soft Keys 1+4 held 5 s at boot: everything to defaults, stale blocks reclaimed, restart. A 3 s hold cancels. | passed | 17.68 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_before_config_load` | Factory Reset still works when a migration Fatal Error would stop the boot. | passed | 27.68 s |
| `hardware_tests/test_config_storage.py::test_debug_eeprom_is_ram_only` | DEBUG\_EEPROM: no prompt on a fresh board, values lost at every reset. | passed | 15.75 s |
| `hardware_tests/test_config_storage.py::test_mac_untouched` | The factory MAC reads the same before and after a Factory Reset. | passed | 18.50 s |
| `hardware_tests/test_config_storage.py::test_fatal_record_logged_next_boot` | The fatal loop's polled-I2C record: the last Fatal Error is logged once at the next boot. | passed | 7.14 s |
| `hardware_tests/test_config_storage.py::test_watchdog_record_and_warning` | After a watchdog reset: the Service is logged and a Warning raised. | passed | 9.92 s |
| `hardware_tests/test_config_storage.py::test_soft_key_pins` | The Soft Key pins are inputs with pull-ups. | passed | 2.37 s |
| `hardware_tests/test_config_storage.py::test_real_soft_keys` | Manual: press Soft Keys 1-4 in turn when asked. | skipped | 0.00 s |
| `hardware_tests/test_display.py::test_tft_spi_setup` | SPI4 drives the panel as master at &lt;= 62.5 MHz on the sw-001 pins, with a DMA stream on its TX request. | passed | 3.52 s |
| `hardware_tests/test_display.py::test_backlight_pwm` | PE5 is TIM15 CH1 PWM at 25 kHz, on after startup, and switched on only once the first full frame was flushed (no garbage at power-on). | passed | 4.26 s |
| `hardware_tests/test_display.py::test_backlight_brightness_param` | DISPLAY's Backlight Config Parameter (5-100 %, default 100) changes the PWM duty within 0.5 s when set through the generic path, and survives a reset. | passed | 8.65 s |
| `hardware_tests/test_display.py::test_frames_flushed_by_dma` | A screen change is flushed through DMA (completed by its interrupt), with no transfer errors, and a full-screen redraw takes &lt; 20 ms. | passed | 3.42 s |
| `hardware_tests/test_display.py::test_ui_survives_update_storm` | Two tasks change Status Values at ~1 kHz for 20 s while keys are pressed: no Fatal Error, no watchdog reset, flushes keep completing, and the page shows the final values. | passed | 29.17 s |
| `hardware_tests/test_display.py::test_startup_screen` | From reset: "By Dan M0WUT", "Starting &lt;Service> service..." for each Service in registration order, then "Initialisation complete", then the first page with no extra wait. Also the version label, both logos, and that a key pressed during startup does nothing. | passed | 8.35 s |
| `hardware_tests/test_display.py::test_colours` | Snapshot of a Service page: background #080808, title and legend #e1970c, list text white, and Config Parameter and Status Value rows the same colour. | passed | 4.77 s |
| `hardware_tests/test_display.py::test_blank_prompt_on_lcd` | A blank config: the LCD shows the UART's question, with only Soft Key 4 in the legend and a "hold 3 s" line. Holding shows rising progress; a 1 s hold resets it and does nothing; a 3 s hold carries on with the boot. | passed | 7.28 s |
| `hardware_tests/test_display.py::test_corrupt_prompt_on_lcd` | A corrupt block: the LCD names the Service whose config failed. | passed | 5.83 s |
| `hardware_tests/test_display.py::test_factory_reset_on_lcd` | Soft Keys 1+4 held at power-on: the LCD shows the Factory Reset hold and its progress; released early, it says the Factory Reset was cancelled. | passed | 4.03 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[running]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 19.65 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[during-flush]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 19.65 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[config-load]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 24.93 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[stack-overflow]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 19.45 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[ninth-warning]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 19.84 s |
| `hardware_tests/test_display.py::test_fatal_restart[running]` | Holding Soft Key 4 for 3 s restarts the board (progress rises while held): it boots again after a software reset and reports the Fatal Error. Works both while running and in the boot code before the scheduler starts. | passed | 7.54 s |
| `hardware_tests/test_display.py::test_fatal_restart[config-load]` | Holding Soft Key 4 for 3 s restarts the board (progress rises while held): it boots again after a software reset and reports the Fatal Error. Works both while running and in the boot code before the scheduler starts. | passed | 12.88 s |
| `hardware_tests/test_display.py::test_fatal_hold_ignores_debugger` | A debugger that moves, resets and stops the cycle counter doesn't change how long the Restart hold takes: a 1.5 s hold shows the progress for the real time held, doesn't restart, and a 3.5 s hold afterwards does. | passed | 9.94 s |
| `hardware_tests/test_display.py::test_fatal_restart_blocked` | A Service can block the restart while a condition holds (the Thermal Service will, above the warning temperature, #52). Blocked: the cell reads "Blocked", the screen gives the reason, and a 4 s hold doesn't restart. Once the condition clears, the cell reads "Restart" within about 1 s and a 3 s hold restarts. | passed | 14.22 s |
| `hardware_tests/test_framework.py::test_initialise_order` | Every Service initialises in registration order before the scheduler starts; no tick before. | passed | 2.37 s |
| `hardware_tests/test_framework.py::test_tick_periods` | Services tick at their declared periods (100 ms and 250 ms) within ±1 %, by the host clock. | passed | 12.89 s |
| `hardware_tests/test_framework.py::test_application_base` | The Application derives from ApplicationService and its validate\_instrument\_board() is called. | passed | 2.21 s |
| `hardware_tests/test_framework.py::test_config_printed_at_boot` | Each Service prints its Config Parameters at boot, with units; secrets are masked. | passed | 2.22 s |
| `hardware_tests/test_framework.py::test_config_update_path` | Generic update path: range, step and custom rules; Live applies at once; Reset needs a restart. | passed | 2.32 s |
| `hardware_tests/test_framework.py::test_status_values` | Typed Status Values carry id, label, unit and display hint, with the exact value kept. | passed | 2.37 s |
| `hardware_tests/test_framework.py::test_log_line_format` | Every log line is: timestamp, \[Service\], severity, Error Code (or blank), message. | passed | 2.62 s |
| `hardware_tests/test_framework.py::test_log_levels` | Per-Service Log levels filter messages; Helpers follow CORE; Live changes apply at once. | passed | 6.14 s |
| `hardware_tests/test_framework.py::test_time_from_boot` | Timestamps start at 1970-01-01T00:00:00 at boot and track real time within 0.5 %. | passed | 12.38 s |
| `hardware_tests/test_framework.py::test_error_code_numbering` | Codes are 100 x (ServiceId + 1) + n with the header's message and severity. | passed | 2.62 s |
| `hardware_tests/test_framework.py::test_warning_raise` | A raise logs code, message and supplementary text, and turns the LED amber. | passed | 2.77 s |
| `hardware_tests/test_framework.py::test_warning_update_in_place` | Raising an active code again updates it, with no new entry. | passed | 3.22 s |
| `hardware_tests/test_framework.py::test_warning_clear` | Clearing by code removes it; with none left the LED goes off. | passed | 4.83 s |
| `hardware_tests/test_framework.py::test_nine_warnings_fatal` | A 9th active Warning is a Fatal Error. | passed | 3.42 s |
| `hardware_tests/test_framework.py::test_fatal_error` | Printed with code and Service, repeated every 2 s, other tasks stop, red LED blinks at 0.5 Hz, and the board never reboots (10 s > the 4 s IWDG timeout, so the fatal loop feeds it). | passed | 13.64 s |
| `hardware_tests/test_framework.py::test_fatal_clock_ignores_debugger` | A debugger that moves, resets and stops the cycle counter doesn't change the Fatal Error loop's timing: the UART line still repeats every 2 s. | passed | 17.31 s |
| `hardware_tests/test_framework.py::test_stack_overflow_fatal` | An overflowing task is a Fatal Error naming its Service. | passed | 2.97 s |
| `hardware_tests/test_framework.py::test_watchdog_quiet_when_healthy` | 20 s of normal running, no reset. | passed | 22.21 s |
| `hardware_tests/test_framework.py::test_watchdog_resets_hung_task` | A task that stops checking in resets the board; the next boot reports a watchdog reset. | passed | 10.21 s |
| `hardware_tests/test_framework.py::test_watchdog_frozen_under_debugger` | Halting the core over SWD for 6 s (longer than the 4 s timeout) causes no reset. | passed | 13.76 s |
| `hardware_tests/test_harness.py::test_report_contents` | REPORT.md and report.xml record exactly what was tested, and every test's result and time, with what it checks from its docstring. | passed | 0.16 s |
| `hardware_tests/test_harness.py::test_hook_never_blocks` | A failing test never blocks the commit, and the report is part of that same commit. | passed | 0.19 s |
| `hardware_tests/test_harness.py::test_hook_skips_docs_only` | A commit that stages only docs runs nothing and leaves the report alone. | passed | 0.22 s |
| `hardware_tests/test_harness.py::test_hook_no_hardware` | With no STLINK-V3 the commit still goes through and the report says why nothing ran. | passed | 0.06 s |
| `hardware_tests/test_harness.py::test_hook_skip_env` | GTE\_SKIP\_TESTS=1 skips the suite on purpose, and the report says so. | passed | 0.06 s |
| `hardware_tests/test_harness.py::test_hook_waits_for_bench` | While another run holds the bench lock the hook waits, then gives up with "not run: bench busy"; the commit still goes through. | passed | 2.07 s |
| `hardware_tests/test_harness.py::test_spikes_not_collected` | The suite never collects the bring-up spikes. | passed | 0.18 s |
| `hardware_tests/test_harness.py::test_every_test_described` | Every test has a docstring, which the report shows as what it checks. | passed | 0.02 s |
| `hardware_tests/test_harness.py::test_python_style` | All of the repo's Python is black-formatted and passes flake8 (max line 88). | passed | 2.11 s |
| `hardware_tests/test_harness.py::test_cpp_style` | Our C++ follows Google style: clang-format (Google) and a clean cpplint. Anything inside an @scpi documentation block is exempt. | passed | 1.25 s |
| `hardware_tests/test_harness.py::test_build_ignores_outer_git` | Builds run PlatformIO without the outer git's GIT\_\* variables. Under the pre-commit hook, git sets GIT\_INDEX\_FILE (and in a worktree GIT\_DIR); a build that installs a git-pinned library (the Vrekrer SCPI parser) would otherwise clone into the commit's own index and break the commit (issue #50). | passed | 0.00 s |
| `hardware_tests/test_navigation.py::test_page_order` | Next goes through the Application's pages, one page per Service, then Warnings, and wraps back to the first page. | passed | 9.54 s |
| `hardware_tests/test_navigation.py::test_service_page_rows` | A Service page lists its Config Parameters, then its Status Values, each with its label and value as the generic Display() formats it; secrets show as dots. CORE's page carries the About values. | passed | 10.90 s |
| `hardware_tests/test_navigation.py::test_page_values_live` | A Status Value change, and a Config Parameter set through the generic path by another task, both show on the open page within 0.5 s, with no key press. | passed | 9.49 s |
| `hardware_tests/test_navigation.py::test_scroll_keys_only_on_long_pages` | A page that fits: Next - - Edit, and Soft Keys 2 and 3 do nothing. A long page: Next UP DOWN Edit; DOWN scrolls one row at a time and stops at the last row, UP goes back to the top, scrolling never selects, and leaving with Next and coming back starts at the top. | passed | 26.50 s |
| `hardware_tests/test_navigation.py::test_select_mode` | Edit opens the selection list (UP DOWN - Back): the selection is clamped at both ends and kept in view; Edit (Soft Key 3) is blank on every row until the editors arrive (#57) and does nothing; Back returns to the page where it was. | passed | 20.99 s |
| `hardware_tests/test_navigation.py::test_application_pages` | Each Application page has Next plus its own Soft Keys 2-4; a labelled key reaches the Application, an unlabelled one does nothing. | passed | 5.63 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_app]` | With no Application pages (the Core-only firmware, or an Application that registers none), the carousel starts at the first Service page. | passed | 7.03 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_pages]` | With no Application pages (the Core-only firmware, or an Application that registers none), the carousel starts at the first Service page. | passed | 8.39 s |
| `hardware_tests/test_navigation.py::test_legend_always_visible_on_core_screens` | On Service pages, Warnings and the selection list the legend is still visible 7 s after the last press (the Application screens hide it after 5 s). | passed | 37.67 s |
| `hardware_tests/test_navigation.py::test_legend_hides_on_application_screen` | On an Application page the legend hides 5.0 s +-0.2 s after the last press (firmware time), each press restarts that time, the first press after it hides only shows it again, and the next press works normally. | passed | 25.71 s |
| `hardware_tests/test_navigation.py::test_legend_overlays_page` | Showing or hiding the legend doesn't move the page (the content keeps the whole 320 x 170), and the legend is four 80 px cells, cell n over key n. | passed | 11.41 s |
| `hardware_tests/test_navigation.py::test_hold_fires_once` | On Warnings -> Edit, Clear all shows "hold 2 s: Back". While it's held the progress rises and its cell is highlighted; at 2 s Back happens once, and the release doesn't also run Clear all. | passed | 13.55 s |
| `hardware_tests/test_navigation.py::test_warning_popup` | A new Warning pops up over the page within 0.2 s with "Warning &lt;code>", the message and the supplementary text, goes 2.0 s +-0.2 s later, and the page underneath hasn't changed. | passed | 6.03 s |
| `hardware_tests/test_navigation.py::test_warning_popups_queue` | Three Warnings raised together show one after another, 2 s each, in the order raised. | passed | 10.10 s |
| `hardware_tests/test_navigation.py::test_warning_update_no_popup` | Raising an active code again updates its row on the Warnings page but shows no new popup. | passed | 12.46 s |
| `hardware_tests/test_navigation.py::test_warning_indicator` | The Warning count at the top right appears only while Warnings are active, and shows how many. | passed | 12.07 s |
| `hardware_tests/test_navigation.py::test_warnings_page_list` | The Warnings page lists the active Warnings (code, message, supplementary text, time since boot), shows "No active warnings" when there are none, offers Edit only when the list isn't empty, and scrolls when long. | passed | 9.84 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_one` | Edit -> UP DOWN -> Clear removes the selected Warning (the UART logs it, the LED goes off after the last) and keeps a valid selection; clearing the last one returns to the Warnings page. | passed | 11.85 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_all` | Clear all clears every Warning; held for 2 s it is Back instead, and clears nothing. | passed | 13.90 s |
| `hardware_tests/test_navigation.py::test_cleared_condition_reraised` | When a cleared Warning's condition is still present, its Service raises it again: it pops up again and is back in the list. | passed | 12.50 s |
| `hardware_tests/test_navigation.py::test_manual_display_looks_right` | A person checks how it looks: the startup screen, a Service page, a Warning popup and the Fatal Error screen. At each one, press Soft Key 1 if it looks right, Soft Key 4 if not. Look for: both logos, colours, legible text, legend cells above their keys, no garbage at power-on, an even backlight. | skipped | 0.00 s |
| `hardware_tests/test_navigation.py::test_manual_real_keys_navigate` | Press the real Soft Key 1 three times: three page changes. This proves the button -> GPIO -> UI path that the override skips. | skipped | 0.00 s |
| `hardware_tests/test_network.py::test_w5500_detected` | The version register reads 4, and the MAC is the EEPROM's. | passed | 12.35 s |
| `hardware_tests/test_network.py::test_dhcp_lease` | A whole DISCOVER/OFFER/REQUEST/ACK, with our hostname, and what the GTE reports is what the server leased. | passed | 3.61 s |
| `hardware_tests/test_network.py::test_ping` | 50 pings to the leased address are all answered. | passed | 4.57 s |
| `hardware_tests/test_network.py::test_dhcp_renew` | DIAG:NETW:RENew asks the same server for the same address (no DISCOVER), and an open TCP session survives. | passed | 3.92 s |
| `hardware_tests/test_network.py::test_dhcp_renews_itself` | Renewal at T1 (half the lease), unprompted. Needs the bench's 2-minute lease. | passed | 62.95 s |
| `hardware_tests/test_network.py::test_dhcp_same_address_after_reset` | A restart asks for a lease again and gets the same address. | passed | 7.08 s |
| `hardware_tests/test_network.py::test_static_address` | A static address after a restart: no DHCP at all, and the lease is not used. | passed | 21.87 s |
| `hardware_tests/test_network.py::test_hostname` | Bad hostnames are refused; a good one reaches the DHCP server after a restart. | passed | 8.10 s |
| `hardware_tests/test_network.py::test_address_parameters_validated` | Masks, addresses and NTP servers that make no sense are refused. | passed | 13.51 s |
| `hardware_tests/test_network.py::test_defaults` | The shipping defaults (Core build), with the hostname from the MAC. NTP is then turned off again: the bench has no internet, so it would hold a Warning. | passed | 12.91 s |
| `hardware_tests/test_network.py::test_parameter_defaults` | PAR:DEF gives back the hostname made from the MAC. | passed | 13.20 s |
| `hardware_tests/test_network.py::test_link_down_up` | The PHY off (a real link drop): no address and no Warning; on again: back. | passed | 9.97 s |
| `hardware_tests/test_network.py::test_no_lease` | No DHCP server: USB SCPI works at once and stays quick, a Warning is raised, and the rest is as if disconnected. The Warning clears on a lease. | passed | 41.04 s |
| `hardware_tests/test_network.py::test_no_lease_warning_clears_when_unplugged` | The no-lease Warning clears when the link drops. | passed | 18.18 s |
| `hardware_tests/test_network.py::test_diag_locked` | The network and idle-time DIAG commands need DIAG:UNLock. | passed | 3.62 s |
| `hardware_tests/test_ntp.py::test_ntp_sync` | The clock goes from 1970 to the server's time, and the Status Values say so. | passed | 4.22 s |
| `hardware_tests/test_ntp.py::test_ntp_request` | A version 4 client packet, once per sync. | passed | 6.79 s |
| `hardware_tests/test_ntp.py::test_ntp_server_delay` | Time the server spends answering isn't network delay. | passed | 4.42 s |
| `hardware_tests/test_ntp.py::test_ntp_network_delay` | 400 ms one-way can't be told from 200 ms each way: within that. | passed | 4.37 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[origin]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 6.69 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[mode]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 7.70 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[kiss]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 4.62 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[unsynchronised]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 7.70 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[zero]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 7.70 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[truncated]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 6.59 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[port]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 6.64 s |
| `hardware_tests/test_ntp.py::test_ntp_retry` | A silent server: one Warning, a retry a minute (no flood), and a sync clears the Warning once the server is back. | passed | 65.78 s |
| `hardware_tests/test_ntp.py::test_ntp_interval` | Synced every ntpUpdateInterval; a sync can also put the clock back. | passed | 65.27 s |
| `hardware_tests/test_ntp.py::test_ntp_parameters_are_live` | Turning NTP on, and changing the server, take effect at once. | passed | 5.28 s |
| `hardware_tests/test_ntp.py::test_ntp_held` | While corrections are held a sync waits; releasing applies it, allowing for the time that passed. | passed | 7.50 s |
| `hardware_tests/test_ntp.py::test_ntp_era` | 2040 is after NTP's 32-bit seconds wrap (2036). | passed | 3.97 s |
| `hardware_tests/test_ntp.py::test_tasks_unaffected_by_clock` | The clock jumping doesn't change how often tasks run, upset the watchdog, or look like idle time to the session. | passed | 11.73 s |
| `hardware_tests/test_ntp.py::test_ntp_dns` | A server given by name. | passed | 3.77 s |
| `hardware_tests/test_ntp.py::test_ntp_no_dns_server` | A name with no DNS server to ask is a failed sync, not a hang. | skipped | 3.47 s |
| `hardware_tests/test_ntp.py::test_ntp_not_tried_without_link` | Link down clears the NTP Warning and stops trying; link up syncs. | passed | 8.66 s |
| `hardware_tests/test_oss_licences.py::test_service_registered` | Core firmware (no Application) and the test Application both start OSS\_LICENCES. | passed | 21.06 s |
| `hardware_tests/test_oss_licences.py::test_firmware_and_source` | The first two rows: the firmware's version (MIT) and where its source is. | passed | 3.02 s |
| `hardware_tests/test_oss_licences.py::test_core_rows` | Every Core row, with the version of the package actually linked and its licence, in order. | passed | 3.01 s |
| `hardware_tests/test_oss_licences.py::test_every_linked_component_listed` | Every framework part and library PlatformIO builds has a row, and every row is something that's built. Checked for the Core firmware and the test Application. | passed | 3.02 s |
| `hardware_tests/test_oss_licences.py::test_licence_values` | Every value except the source URL is "&lt;licence> (&lt;links>)": each SPDX id is a known one with a link to its spdx.org page, anything else is a LicenseRef- with its own link. Where a package declares its licence, the row agrees. | passed | 3.02 s |
| `hardware_tests/test_oss_licences.py::test_application_acknowledgements` | The test Application's own library row (added through Acknowledge()) comes after Core's rows. | passed | 3.02 s |
| `hardware_tests/test_scpi_application.py::test_application_commands` | TEST:A and TEST:B share one handler with different contexts; each reads back its own value. | passed | 12.35 s |
| `hardware_tests/test_scpi_application.py::test_numeric_suffix` | TEST:CHANnel2:VAL reaches the handler as channel 2; no suffix is channel 1; CHAN9 is out of range (-114). | passed | 4.07 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_table_full-SCPI command table full: TFULl:N\\d+]` | Registering past the table's limit, or a pair whose 32-bit hashes collide, is a Fatal Error at boot naming the header (open question 10). | passed | 1.41 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_collision-SCPI command hash collision or duplicate: TCOLlisionA:]` | Registering past the table's limit, or a pair whose 32-bit hashes collide, is a Fatal Error at boot naming the header (open question 10). | passed | 1.36 s |
| `hardware_tests/test_scpi_common.py::test_idn` | Core: M0WUT,GTE Core,&lt;UID>,&lt;Core version>. Test Application: its own name and version. The UID is the one read over SWD (and the USB serial). | passed | 24.36 s |
| `hardware_tests/test_scpi_common.py::test_rst` | \*RST calls the Application's reset hook, and leaves Config Parameters, the error queue and the status enables alone. | passed | 3.66 s |
| `hardware_tests/test_scpi_common.py::test_cls` | \*CLS clears the error queue and the ESR, QUES and OPER event registers; the enables are kept. | passed | 3.51 s |
| `hardware_tests/test_scpi_common.py::test_esr_ese` | The worked examples: after an unknown command \*ESR? gives 32, then 0. Execution errors set bit 4, device-specific errors (-350) bit 3. | passed | 3.56 s |
| `hardware_tests/test_scpi_common.py::test_stb_sre` | \*STB? is 4 while the queue holds errors (the worked example); \*ESE 32 sets bit 5; \*SRE 32 then sets bit 6 (MSS); \*SRE 256 gives -222. | passed | 3.62 s |
| `hardware_tests/test_scpi_common.py::test_opc_wai` | \*OPC? gives 1; \*OPC sets ESR bit 0; \*WAI is accepted. | passed | 3.51 s |
| `hardware_tests/test_scpi_common.py::test_tst` | \*TST? gives 0 (no self-test designed yet). | passed | 3.57 s |
| `hardware_tests/test_scpi_common.py::test_pyvisa_asrl` | PyVISA (pyvisa-py) opens the CDC port as an ASRL resource and gets \*IDN?, with LF terminations both ways (issue #6). | passed | 3.67 s |
| `hardware_tests/test_scpi_diag.py::test_diag_locked` | Before DIAG:UNL every DIAG command gives -203 and does nothing; a wrong key gives -224 and doesn't unlock; after SYST:REB it is locked again. | passed | 8.69 s |
| `hardware_tests/test_scpi_diag.py::test_diag_warning` | DIAG:WARN raises the CORE test Warning (UART and queue); DIAG:WARN:CLE clears it. | passed | 3.77 s |
| `hardware_tests/test_scpi_diag.py::test_diag_fatal` | DIAG:FAT stops the device with Fatal Error 107 from CORE (on the UART), USB stops answering, and an SWD reset recovers. | passed | 13.59 s |
| `hardware_tests/test_scpi_diag.py::test_diag_hang_watchdog` | Core firmware (the reset record needs the EEPROM, not DEBUG\_EEPROM): DIAG:HANG stops the SCPI task checking in; the watchdog resets the board, and the first SYST:ERR? afterwards names the Service. | passed | 21.77 s |
| `hardware_tests/test_scpi_docs.py::test_every_command_documented` | Core firmware: the registered headers match Core's @scpi blocks, both ways. | passed | 3.88 s |
| `hardware_tests/test_scpi_docs.py::test_application_commands_documented` | Test Application: registered = Core's blocks + the Application's blocks. | passed | 12.25 s |
| `hardware_tests/test_scpi_docs.py::test_worked_examples_accepted` | Every example in Core's blocks runs without a command (-1xx) error. Values aren't compared: they describe another Instrument. | passed | 12.46 s |
| `hardware_tests/test_scpi_gte.py::test_service_catalog` | Exactly the registered Services, quoted, upper case, in ServiceId order. | passed | 12.10 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_catalog` | The worked example ("CORE" has "logLevel"), the test Application's full list, and -224 for an unknown Service. | passed | 4.07 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_read` | One of each type, MIN/MAX/DEF, and the worked example (CORE logLevel INFO). | passed | 3.67 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_set` | A valid set applies at once (side effect on the UART); enum names in any case; booleans ON/OFF/1/0; MIN/MAX/DEF as values; an IP address. | passed | 3.71 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-105--222]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.72 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-12--224]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.57 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[gain-9.0--221]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.57 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-abc--104]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.62 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-"20"--104]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.57 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-GTE2--104]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.56 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-"xxxxxxxxxxxxxxxxx"--222]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.62 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-BOGUS--224]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.57 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-MIN--224]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.57 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[nope-1--224]` | Each failure adds the agreed error (open question 7) and changes nothing. | passed | 3.62 s |
| `hardware_tests/test_scpi_gte.py::test_unknown_service` | Setting a parameter of an unknown Service gives -224, naming that Service. | passed | 3.51 s |
| `hardware_tests/test_scpi_gte.py::test_secret_parameter` | A secret can be written but not read (-221), and its value never appears in a response or on the UART. | passed | 4.12 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_defaults` | PAR:DEF restores every parameter of one Service, including its Log level; other Services keep theirs. | passed | 3.62 s |
| `hardware_tests/test_scpi_gte.py::test_restart_required` | RES:REQ? is 0, and 1 after a change to a Reset-mode parameter, which is saved but not applied live (no side effect). | passed | 3.62 s |
| `hardware_tests/test_scpi_gte.py::test_status_values` | STAT:CAT? and the exact values (integer bytes, float, 1/0, quoted text); an unknown id gives -224. | passed | 4.07 s |
| `hardware_tests/test_scpi_gte.py::test_log_level_over_scpi` | The worked example: CORE's Log level to DEBUG makes its debug lines appear on the UART at once. | passed | 5.43 s |
| `hardware_tests/test_scpi_parser.py::test_long_short_case` | Long and short forms, any case, and the optional NEXT, are one command. | passed | 3.52 s |
| `hardware_tests/test_scpi_parser.py::test_compound_commands` | Responses from one line are joined by ';'; headers chain absolutely after ':' and relatively without it (SCPI-99 6.2.4). | passed | 3.51 s |
| `hardware_tests/test_scpi_parser.py::test_quoted_strings` | A comma inside a quoted parameter stays in it; a doubled quote is one quote. | passed | 3.67 s |
| `hardware_tests/test_scpi_parser.py::test_terminators` | LF and CRLF both work, empty lines are ignored, and every response ends with exactly one LF. | passed | 3.82 s |
| `hardware_tests/test_scpi_parser.py::test_pipelined_lines` | Several commands in one USB write all run, in order. | passed | 3.52 s |
| `hardware_tests/test_scpi_parser.py::test_split_line` | A command split across writes 500 ms apart still runs as one line. | passed | 5.13 s |
| `hardware_tests/test_scpi_parser.py::test_undefined_header` | An unknown command or query adds -113, gives no reply, and the next command works. | passed | 4.17 s |
| `hardware_tests/test_scpi_parser.py::test_overlong_line` | A line past the 255-character buffer gives one -363, none of it runs, and the next line works. | passed | 3.57 s |
| `hardware_tests/test_scpi_session.py::test_needs_dtr` | With DTR low a set isn't applied and a query gets no reply; raising DTR opens the session. | passed | 4.72 s |
| `hardware_tests/test_scpi_session.py::test_release_and_reopen` | Closing the port (DTR drops) releases the session; reopening works without a reset, and the error queue is kept. | passed | 3.92 s |
| `hardware_tests/test_scpi_session.py::test_tcp_refused_while_usb_open` | A TCP client is closed unanswered, with one Warning, while USB has it. | passed | 3.67 s |
| `hardware_tests/test_scpi_session.py::test_usb_refused_while_tcp_open` | USB gets no reply and nothing runs, with one Warning, while TCP has it. | passed | 4.77 s |
| `hardware_tests/test_scpi_session.py::test_second_tcp_client_refused` | A second TCP client is refused while the first has the session. | passed | 3.72 s |
| `hardware_tests/test_scpi_session.py::test_refused_attempts_dont_overflow` | 20 refusals are one active Warning (more than 8 active is a Fatal Error). | passed | 8.80 s |
| `hardware_tests/test_scpi_session.py::test_tcp_release[close]` | A TCP client closing (FIN or RST) frees the session for USB, with no Warning. | passed | 3.92 s |
| `hardware_tests/test_scpi_session.py::test_tcp_release[reset]` | A TCP client closing (FIN or RST) frees the session for USB, with no Warning. | passed | 3.92 s |
| `hardware_tests/test_scpi_session.py::test_dtr_release` | Closing the CDC port frees the session for TCP, with no Warning. | passed | 4.87 s |
| `hardware_tests/test_scpi_session.py::test_link_down_release` | The link dropping frees a TCP session. | passed | 3.87 s |
| `hardware_tests/test_scpi_session.py::test_idle_release` | A session idle for the idle time (10 min; 3 s here) is released: TCP is closed, and USB gives way to TCP. Traffic restarts the time. | passed | 17.77 s |
| `hardware_tests/test_scpi_session.py::test_waiting_usb_claims_after_release` | USB, turned away, is answered once TCP closes, without reopening the port. | passed | 4.37 s |
| `hardware_tests/test_scpi_session.py::test_state_across_sessions` | Half a line from a closed session is dropped; the error queue is kept, and DIAG stays unlocked until a restart. | passed | 6.53 s |
| `hardware_tests/test_scpi_session.py::test_split_usb_line_never_runs_in_part` | A USB command begun while TCP has the session, and finished after TCP closes, is dropped whole; the next whole line takes the session. | passed | 4.78 s |
| `hardware_tests/test_scpi_system.py::test_syst_vers` | SYST:VERS? gives the SCPI version the firmware follows, 1999.0. | passed | 3.52 s |
| `hardware_tests/test_scpi_system.py::test_error_queue` | Oldest first; SYST:ERR:COUN? counts; empty gives 0,"No error". | passed | 3.57 s |
| `hardware_tests/test_scpi_system.py::test_error_queue_overflow` | Past 16 entries the newest becomes -350 and the oldest are kept. | passed | 3.62 s |
| `hardware_tests/test_scpi_system.py::test_warning_in_error_queue` | A raised Warning is queued as &lt;code>,"&lt;message>: &lt;supplementary>". | passed | 3.62 s |
| `hardware_tests/test_scpi_system.py::test_ques_warning_bit` | QUES bit 9: COND? 512 while a Warning is active and 0 once cleared; EVEN? latches and clears on read; STAT:QUES:ENAB 512 sets STB bit 3. | passed | 3.57 s |
| `hardware_tests/test_scpi_system.py::test_oper_register` | An Application OPERation bit (9): COND?, EVEN? (cleared by reading) and ENAB routing it to STB bit 7. | passed | 3.56 s |
| `hardware_tests/test_scpi_system.py::test_enable_queries` | The enable registers read back; masks above 65535 give -222. | passed | 3.57 s |
| `hardware_tests/test_scpi_system.py::test_stat_pres` | STAT:PRES returns both enable registers to 0. | passed | 3.56 s |
| `hardware_tests/test_scpi_system.py::test_syst_reboot` | Real EEPROM: SYST:REB restarts (reset reason software), USB comes back, the pending Reset-mode change is applied and nothing is waiting any more. | passed | 16.93 s |
| `hardware_tests/test_scpi_system.py::test_factory_reset` | Real EEPROM: SYST:SEC:IMM restores every Service's defaults (Log levels too) after a restart; the MAC is unchanged. | passed | 8.40 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_idn` | \*IDN? over TCP is the same as over USB. | passed | 13.21 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_line_reader` | LF and CRLF, empty lines, several lines in one segment, and a line split across segments; every reply ends with exactly one LF. | passed | 4.42 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_overlong_line` | An overlong line gives -363 and none of it runs. | passed | 4.88 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_long_reply` | Over the W5500's 2 KiB socket buffer, read quickly and then slowly. | passed | 6.79 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_soak` | 2,000 back-to-back queries, all correct. | passed | 7.58 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_half_close` | A client that sends and shuts its side (nc -N) still gets its replies. | passed | 3.72 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_reconnect` | 50 connections, each straight after the last closes: no socket leaks, and none refused. | passed | 4.27 s |
| `hardware_tests/test_scpi_tcp.py::test_pyvisa_socket` | PyVISA opens the port as a TCPIP SOCKET resource. | passed | 3.67 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_reboot` | SYST:REB over TCP: the connection closes, and TCP works after the restart. | passed | 6.22 s |
| `hardware_tests/test_usb_device.py::test_enumerates_core` | Core firmware: CAFE:4004, M0WUT, "GTE Core", serial = the UID read over SWD, bcdDevice = Core version, one CDC ACM interface; within the timeout of a reset. | passed | 12.35 s |
| `hardware_tests/test_usb_device.py::test_enumerates_application` | The test Application: Product = its Instrument name; the rest as for Core. | passed | 12.35 s |
| `hardware_tests/test_usb_device.py::test_reenumerates_after_reset` | Three SWD resets in a row: each time the CDC port comes back and answers. | passed | 10.16 s |
| `hardware_tests/test_usb_device.py::test_cdc_soak` | 2,000 back-to-back queries: every reply complete and correct. | passed | 7.58 s |
