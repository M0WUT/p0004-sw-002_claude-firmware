# Hardware test report

| | |
|---|---|
| Result | 731 passed, 14 skipped, 13 xfailed |
| Parent commit | e540c0f24432 |
| Staged changes | sha256:a558ca0e9eddc429 |
| Unstaged changes in working tree | no |
| Firmware version | e540c0f_dirty |
| Board serial (STM32 UID) | 44001F000751343031333736 |
| IO Board | not fitted |
| Instrument Board | not fitted |
| Run | 2026-12-12 03:02:41, 13832.0 s |
| Flash / RAM used | 571,692 / 2,097,152 B, 190,076 / 524,288 B |
| Joined from | 17 chunks, on 1 rig(s) |

## Chunks

| Chunk | Rig (STLINK) | Board serial | IO Board | Instrument Board | Started | Time | Result | Earlier attempts |
|---|---|---|---|---|---|---|---|---|
| basic1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-11 23:12 | 6.8 min | 83 passed | none |
| core1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-11 23:48 | 16.7 min | 43 passed, 3 skipped, 3 xfailed | cut short: - |
| display1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-11 23:31 | 5.7 min | 18 passed | none |
| home_assistant1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 01:53 | 6.8 min | 43 passed, 1 xfailed | none |
| integration1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 02:25 | 12.6 min | 11 passed | none |
| network1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-11 23:54 | 9.0 min | 34 passed, 1 skipped | none |
| oss_licences1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 02:32 | 1.3 min | 7 passed | none |
| power1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 02:44 | 0.5 min | 1 passed, 3 xfailed | none |
| scpi1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 02:46 | 12.5 min | 90 passed | none |
| storage1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 00:11 | 39.0 min | 60 passed, 1 skipped | none |
| storage2 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 00:20 | 45.6 min | 89 passed, 4 skipped | none |
| storage3 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 00:59 | 8.1 min | 3 passed | none |
| thermal1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 02:46 | 2.4 min | 11 passed, 6 xfailed | none |
| ui1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-11 23:18 | 17.7 min | 46 passed, 4 skipped | none |
| ui2 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-11 23:12 | 12.1 min | 39 passed, 1 skipped | none |
| usb_device1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 02:59 | 1.2 min | 3 passed | none |
| web1 | 004900283331511434333834 | 44001F000751343031333736 | not fitted | not fitted | 2026-12-12 01:44 | 32.4 min | 150 passed | none |

## Tests

| Test | What it checks | Result | Time |
|---|---|---|---|
| `hardware_tests/test_application_logging.py::test_data_file[sd]` | data\_001.csv: the header with the run's parameters, a column row with units, and exactly the rows pushed, each with its time. | passed | 2367.61 s |
| `hardware_tests/test_application_logging.py::test_data_file[usb]` | data\_001.csv: the header with the run's parameters, a column row with units, and exactly the rows pushed, each with its time. | passed | 17.31 s |
| `hardware_tests/test_application_logging.py::test_second_run` | The next run is data\_002.csv; after a restart, data\_001.csv in a new folder. | passed | 19.35 s |
| `hardware_tests/test_application_logging.py::test_both_destinations` | With both Volumes enabled, both files hold the same rows. | passed | 36.70 s |
| `hardware_tests/test_application_logging.py::test_row_wrong_shape` | A row with the wrong number or type of values is refused and not written. | passed | 15.19 s |
| `hardware_tests/test_application_logging.py::test_while_off_and_twice` | Off: a row is refused and stopping does nothing. On: a second start is refused and the first run goes on. | passed | 15.14 s |
| `hardware_tests/test_application_logging.py::test_defaults` | Neither Volume is enabled for Application Logging by default. | passed | 6.89 s |
| `hardware_tests/test_application_logging.py::test_start_refused_none_enabled` | No Volume enabled: a Warning, and the Application refuses the command that would have started it, with -221. The next good start clears the Warning. | passed | 7.04 s |
| `hardware_tests/test_application_logging.py::test_start_refused[missing-sd]` | A Volume enabled for it is missing or has PC Access on: refused, naming it, with no file made on either Volume and no Warning. | passed | 11.17 s |
| `hardware_tests/test_application_logging.py::test_start_refused[missing-usb]` | A Volume enabled for it is missing or has PC Access on: refused, naming it, with no file made on either Volume and no Warning. | passed | 11.57 s |
| `hardware_tests/test_application_logging.py::test_start_refused[pc_access-sd]` | A Volume enabled for it is missing or has PC Access on: refused, naming it, with no file made on either Volume and no Warning. | passed | 18.92 s |
| `hardware_tests/test_application_logging.py::test_start_refused[pc_access-usb]` | A Volume enabled for it is missing or has PC Access on: refused, naming it, with no file made on either Volume and no Warning. | passed | 21.04 s |
| `hardware_tests/test_application_logging.py::test_pc_access_and_format_refused[sd]` | While running to a Volume: PC Access and Format are refused (-221) and nothing changes. Allowed on the other Volume, and once stopped. | passed | 42.59 s |
| `hardware_tests/test_application_logging.py::test_pc_access_and_format_refused[usb]` | While running to a Volume: PC Access and Format are refused (-221) and nothing changes. Allowed on the other Volume, and once stopped. | passed | 46.01 s |
| `hardware_tests/test_application_logging.py::test_oper_bit` | STAT:OPER bit 8: condition follows start and stop, the event latches once and clears when read, the summary works, and bits 9-12 are left alone. | passed | 7.18 s |
| `hardware_tests/test_application_logging.py::test_rst_stops` | \*RST: every row is written and the file closed, then the Application's reset hook runs. No Config Parameter changes. | passed | 20.06 s |
| `hardware_tests/test_application_logging.py::test_switch_changed_while_running` | Changing the switches during a run affects the next one only. | passed | 30.20 s |
| `hardware_tests/test_application_logging.py::test_flush_data[sd]` | Reset without warning in the middle of a run: every row older than 1.5 flush intervals is there, whole, and GTE and Linux both mount the Volume. (A cluster allocated after the last flush may be left over, as FAT allows.) | passed | 27.51 s |
| `hardware_tests/test_application_logging.py::test_flush_data[usb]` | Reset without warning in the middle of a run: every row older than 1.5 flush intervals is there, whole, and GTE and Linux both mount the Volume. (A cluster allocated after the last flush may be left over, as FAT allows.) | passed | 29.78 s |
| `hardware_tests/test_application_logging.py::test_throughput` | 100 rows/s of 8 columns to both Volumes for 60 s, with the Debug log on: no row lost, all in order, SCPI answers within 200 ms, no missed check-in. | passed | 93.17 s |
| `hardware_tests/test_application_logging.py::test_rows_kept_during_big_write[sd]` | 100 rows/s of 8 columns, with the Debug log on, while a storage job writes 16 MiB to the same Volume: the job doesn't keep the Volume from the log writer (issue #78), so no row is lost, no Warning is raised, and the log writer never waits 1 s for it. | passed | 76.96 s |
| `hardware_tests/test_application_logging.py::test_rows_kept_during_big_write[usb]` | 100 rows/s of 8 columns, with the Debug log on, while a storage job writes 16 MiB to the same Volume: the job doesn't keep the Volume from the log writer (issue #78), so no row is lost, no Warning is raised, and the log writer never waits 1 s for it. | passed | 80.22 s |
| `hardware_tests/test_application_logging.py::test_rows_lost_warning` | Rows pushed far too fast: one Warning, the lost ones counted, and the file still parses, with the rest in order. | passed | 21.94 s |
| `hardware_tests/test_application_logging.py::test_destination_lost[sd]` | A Volume removed (simulated, see #64) during a run: a Warning, the Application is told, the other has every row; then that one too: off. Put back: still off. | passed | 21.19 s |
| `hardware_tests/test_application_logging.py::test_destination_lost[usb]` | A Volume removed (simulated, see #64) during a run: a Warning, the Application is told, the other has every row; then that one too: off. Put back: still off. | passed | 21.24 s |
| `hardware_tests/test_application_logging.py::test_destination_lost_no_gap[sd]` | The Volume that stays gets every row of the run the other was removed from. | passed | 28.95 s |
| `hardware_tests/test_application_logging.py::test_destination_lost_no_gap[usb]` | The Volume that stays gets every row of the run the other was removed from. | passed | 26.88 s |
| `hardware_tests/test_application_logging.py::test_destination_lost_physical[sd]` | As test\_destination\_lost, with a person pulling the medium out. | skipped | 0.00 s |
| `hardware_tests/test_application_logging.py::test_destination_lost_physical[usb]` | As test\_destination\_lost, with a person pulling the medium out. | skipped | 0.00 s |
| `hardware_tests/test_application_logging.py::test_debug_log_doesnt_block_pc_access` | PC Access is allowed while only the Debug log is being written. | passed | 15.24 s |
| `hardware_tests/test_boards.py::test_no_boards[p0004-pcb-001_v1]` | With no Boards, Core alone and an Application with empty lists start normally: every Board value is "not fitted", with no Warning. | passed | 373.14 s |
| `hardware_tests/test_boards.py::test_no_boards[p0004-pcb-001_v1-test-ram]` | With no Boards, Core alone and an Application with empty lists start normally: every Board value is "not fitted", with no Warning. | passed | 19.72 s |
| `hardware_tests/test_boards.py::test_boards_read_before_services` | The Boards are read once per boot, before any Service initialises. | passed | 1.81 s |
| `hardware_tests/test_boards.py::test_missing_required_board_fatal[io]` | An Application whose list isn't empty stops with a Fatal Error saying what it needs, on the LCD and UART, before any Service has initialised. | passed | 45.72 s |
| `hardware_tests/test_boards.py::test_missing_required_board_fatal[instrument]` | An Application whose list isn't empty stops with a Fatal Error saying what it needs, on the LCD and UART, before any Service has initialised. | passed | 45.77 s |
| `hardware_tests/test_boards.py::test_missing_required_board_fatal[both]` | An Application whose list isn't empty stops with a Fatal Error saying what it needs, on the LCD and UART, before any Service has initialised. | passed | 45.81 s |
| `hardware_tests/test_boards.py::test_missing_board_restart_and_factory_reset` | From that Fatal Error, holding Soft Key 4 restarts (and the next boot reports it); Soft Keys 1+4 held at power-on still Factory Reset. | passed | 38.91 s |
| `hardware_tests/test_boards.py::test_real_board_fitted[io-True-False]` | With the Boards it needs fitted, each Application runs and reports them, with no Warning. | xfailed | 40.02 s |
| `hardware_tests/test_boards.py::test_real_board_fitted[instrument-False-True]` | With the Boards it needs fitted, each Application runs and reports them, with no Warning. | xfailed | 40.01 s |
| `hardware_tests/test_boards.py::test_real_board_fitted[both-True-True]` | With the Boards it needs fitted, each Application runs and reports them, with no Warning. | xfailed | 40.08 s |
| `hardware_tests/test_boot.py::test_build_fits` | The firmware builds for this board's own definition and fits in flash and RAM. | passed | 14.84 s |
| `hardware_tests/test_boot.py::test_boot_line` | After an SWD reset the boot line appears within 5 s, naming this build. | passed | 42.25 s |
| `hardware_tests/test_boot.py::test_clocks` | The 25 MHz crystal drives PLL1: SYSCLK 480 MHz at VOS0, USB kernel clock 48 MHz from PLL1Q. | passed | 28.76 s |
| `hardware_tests/test_boot.py::test_reset_reboots` | Two SWD resets in a row each give a fresh boot: boot line, reset reason, then CORE initialising. | passed | 30.68 s |
| `hardware_tests/test_buzzer.py::test_buzzer_params` | The User Interface page has the five Buzzer parameters, all ON after a Factory Reset; they can be set over SCPI and in the LCD editor, and survive a reset. | passed | 757.69 s |
| `hardware_tests/test_buzzer.py::test_buzzer_pwm` | While a tone sounds (a Fatal Error's first second), PB0 is TIM3 CH3 on AF2 at 600 Hz +-1 % and 50 % duty. Idle, TIM3's output is forced low, so no DC sits through the BS170 and the Buzzer. | passed | 14.20 s |
| `hardware_tests/test_buzzer.py::test_startup_morse` | From reset, the Buzzer sends Morse "?" (..--..) at 24 WPM: 50 ms dots, 150 ms dashes, 50 ms between elements (each +-2 ms). It starts when the UI Service starts, and the first page isn't held up by it. | passed | 7.80 s |
| `hardware_tests/test_buzzer.py::test_startup_morse_off` | With startupBeep OFF, the startup is silent. keyBeep doesn't affect it: with keyBeep OFF and startupBeep ON, the Morse sounds. | passed | 17.49 s |
| `hardware_tests/test_buzzer.py::test_silent_by_default` | Without --gte-sound or the sound mark, a test starts with all five Buzzer parameters OFF, set before anything sounds: nothing has played since the reset (no startup Morse), and a key press and a new Warning stay silent. | passed | 9.05 s |
| `hardware_tests/test_buzzer.py::test_key_blip` | Each Soft Key press that does something plays one 30 ms blip; a press on a blank legend cell is silent; a hold blips once, at the press, not again when it fires; the press that only wakes an Application page's legend blips. With keyBeep OFF no key makes a sound. | passed | 34.62 s |
| `hardware_tests/test_buzzer.py::test_warning_blip` | A new Warning plays one 250 ms blip; raising the same code again plays nothing (#19); three raised together play three, one after another. With warningBeep OFF a Warning is silent, but still pops up. | passed | 16.96 s |
| `hardware_tests/test_buzzer.py::test_fatal_beep[running]` | On a Fatal Error the tone is on exactly while the red LED is lit (1 s on, 1 s off, until restart), sampled over 5 s; it works while running and in the boot code before the scheduler starts, and the Restart hold still works while it sounds. | passed | 16.83 s |
| `hardware_tests/test_buzzer.py::test_fatal_beep[config-load]` | On a Fatal Error the tone is on exactly while the red LED is lit (1 s on, 1 s off, until restart), sampled over 5 s; it works while running and in the boot code before the scheduler starts, and the Restart hold still works while it sounds. | passed | 17.60 s |
| `hardware_tests/test_buzzer.py::test_fatal_beep_off` | With errorBeep OFF a Fatal Error is silent, the red LED still flashes, and the Restart hold still works. | passed | 19.94 s |
| `hardware_tests/test_buzzer.py::test_beep_overlap` | Sounds never cut into each other: a Warning raised during a key blip is played after it, whole. | passed | 9.05 s |
| `hardware_tests/test_buzzer.py::test_manual_buzzer_sounds` | A person listens: the startup Morse, a key blip, a Warning blip and the Fatal Error beeping with the red LED. After each, press the real Soft Key 1 if it sounded right, Soft Key 4 if not. | skipped | 0.00 s |
| `hardware_tests/test_config_storage.py::test_values_persist` | Values set over SCPI, including Log levels, survive a reset. Blocks span pages and start mid-page, exercising the driver. | passed | 22.31 s |
| `hardware_tests/test_config_storage.py::test_format_matches_sw001` | The stored bytes (re-read from the chip at boot) follow docs/eeprom.md, checked by an independent model. | passed | 11.58 s |
| `hardware_tests/test_config_storage.py::test_block_grows_and_shifts` | A block that grows is reallocated by shifting; the others keep their data. | passed | 37.88 s |
| `hardware_tests/test_config_storage.py::test_eeprom_full_fatal` | A config too big for the EEPROM is a Fatal Error naming the Service. | passed | 19.41 s |
| `hardware_tests/test_config_storage.py::test_stale_application_block_ignored` | A block for a ServiceId no longer registered stays, ignored. | passed | 9.31 s |
| `hardware_tests/test_config_storage.py::test_migration_chain` | A version 1 block loads in version 2 firmware through the 1->2 hook. | passed | 22.47 s |
| `hardware_tests/test_config_storage.py::test_missing_migration_fatal` | No 1->2 step: a Fatal Error naming the Service and the Soft Keys 1+4 fix. | passed | 50.35 s |
| `hardware_tests/test_config_storage.py::test_downgrade_fatal` | Version 2 data in version 1 firmware is a Fatal Error. | passed | 35.18 s |
| `hardware_tests/test_config_storage.py::test_blank_prompt` | Blank EEPROM: boot stops, prompt repeats every 2 s, no Service, no reset. | passed | 21.68 s |
| `hardware_tests/test_config_storage.py::test_corrupt_block_prompt` | A Service's CRC failure names that Service and says corrupt. | passed | 12.34 s |
| `hardware_tests/test_config_storage.py::test_corrupt_table_prompt` | An allocation table CRC failure names the table. | passed | 11.69 s |
| `hardware_tests/test_config_storage.py::test_hold_key4_reinitialises` | Holding Soft Key 4 for 3 s re-initialises only the failed block; a short hold does nothing. | passed | 18.69 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_keys_at_power_on` | Soft Keys 1+4 held 5 s at boot: everything to defaults, stale blocks reclaimed, restart. A 3 s hold cancels. | passed | 29.77 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_before_config_load` | Factory Reset still works when a migration Fatal Error would stop the boot. | passed | 34.98 s |
| `hardware_tests/test_config_storage.py::test_debug_eeprom_is_ram_only` | DEBUG\_EEPROM: no prompt on a fresh board, values lost at every reset. | passed | 18.68 s |
| `hardware_tests/test_config_storage.py::test_mac_untouched` | The factory MAC reads the same before and after a Factory Reset. | passed | 31.04 s |
| `hardware_tests/test_config_storage.py::test_fatal_record_logged_next_boot` | The fatal loop's polled-I2C record: the last Fatal Error is logged once at the next boot. | passed | 11.97 s |
| `hardware_tests/test_config_storage.py::test_soft_key_pins` | The Soft Key pins are inputs with pull-ups. | passed | 4.89 s |
| `hardware_tests/test_config_storage.py::test_real_soft_keys` | Manual: press Soft Keys 1-4 in turn when asked. | skipped | 0.00 s |
| `hardware_tests/test_core.py::test_core_status_values` | CORE's Status Values: ids, labels, the LCD Board as its PCB and version, and the free heap no less than its lowest (issue #77). | passed | 14.86 s |
| `hardware_tests/test_core.py::test_heap_budget` | Core alone, at idle with both Volumes mounted, keeps at least HEAP\_BUDGET of heap free for the Instrument (issue #77). | passed | 35.68 s |
| `hardware_tests/test_core.py::test_power_on_count_increments` | Fresh config counts this boot: 1. A software restart and an SWD reset each add 1. | passed | 26.25 s |
| `hardware_tests/test_core.py::test_power_on_count_editable` | Set to 100, it reads 100 at once and 101 after a restart. Negative, text and too-large values are refused and change nothing. | passed | 11.02 s |
| `hardware_tests/test_core.py::test_power_on_count_maximum` | At its maximum it stays there instead of wrapping. | passed | 11.01 s |
| `hardware_tests/test_core.py::test_power_on_count_defaults` | Resetting CORE's parameters gives 0; a Factory Reset gives 1, as the restart after it is counted. | passed | 19.99 s |
| `hardware_tests/test_core.py::test_power_on_count_writes_little` | Across a restart, only the count's lowest byte and its block's CRC change in the stored config. | passed | 11.82 s |
| `hardware_tests/test_debug_log.py::test_matches_uart[sd]` | Every log line of a boot is in log.csv as the UART printed it: order, timestamp, Service, severity, code and text. The first is from before the Volume mounted. | passed | 567.70 s |
| `hardware_tests/test_debug_log.py::test_matches_uart[usb]` | Every log line of a boot is in log.csv as the UART printed it: order, timestamp, Service, severity, code and text. The first is from before the Volume mounted. | passed | 17.31 s |
| `hardware_tests/test_debug_log.py::test_application_log[sd]` | application\_log.csv is exactly log.csv's lines from the Application Service (bar any logged in the moment between the two being closed). | passed | 15.20 s |
| `hardware_tests/test_debug_log.py::test_application_log[usb]` | application\_log.csv is exactly log.csv's lines from the Application Service (bar any logged in the moment between the two being closed). | passed | 17.26 s |
| `hardware_tests/test_debug_log.py::test_rfc4180_quoting` | Messages with commas, quotes, CR, LF, a leading # and nothing at all come back unchanged; supplementary text follows ": ". | passed | 15.24 s |
| `hardware_tests/test_debug_log.py::test_header[sd]` | #key,value lines: versions, Instrument, serial number, the three Boards and the start time, agreeing with \*IDN? and CORE's Status Values. | passed | 15.15 s |
| `hardware_tests/test_debug_log.py::test_header[usb]` | #key,value lines: versions, Instrument, serial number, the three Boards and the start time, agreeing with \*IDN? and CORE's Status Values. | passed | 17.61 s |
| `hardware_tests/test_debug_log.py::test_log_level` | A line below its Service's Log level is in neither the UART nor the file. Each Service has its own level, applied at once, and Helpers follow CORE's. | passed | 22.46 s |
| `hardware_tests/test_debug_log.py::test_warning_lines` | A Warning raised, raised again and cleared: its lines, with its code. | passed | 15.19 s |
| `hardware_tests/test_debug_log.py::test_secret_not_logged` | Setting a secret parameter leaves its value in no file. | passed | 15.09 s |
| `hardware_tests/test_debug_log.py::test_switches[sd]` | A Volume's switch off: its file stops, and the other's carries on. On again: it goes on in the same file, with one header. | passed | 34.63 s |
| `hardware_tests/test_debug_log.py::test_switches[usb]` | A Volume's switch off: its file stops, and the other's carries on. On again: it goes on in the same file, with one header. | passed | 34.08 s |
| `hardware_tests/test_debug_log.py::test_switches_saved` | The switches and the flush interval survive a restart (real EEPROM), and have the right defaults and limits. | passed | 26.76 s |
| `hardware_tests/test_debug_log.py::test_flush[1-sd]` | Reset without warning 1.5 flush intervals after a line: it's in the file, and the file is whole. | passed | 43.29 s |
| `hardware_tests/test_debug_log.py::test_flush[1-usb]` | Reset without warning 1.5 flush intervals after a line: it's in the file, and the file is whole. | passed | 34.42 s |
| `hardware_tests/test_debug_log.py::test_flush[10-sd]` | Reset without warning 1.5 flush intervals after a line: it's in the file, and the file is whole. | passed | 46.01 s |
| `hardware_tests/test_debug_log.py::test_flush[10-usb]` | Reset without warning 1.5 flush intervals after a line: it's in the file, and the file is whole. | passed | 48.28 s |
| `hardware_tests/test_debug_log.py::test_clean_close[sd]` | A line logged just before SYST:REB, or before PC Access goes on, is in the file, whatever the flush interval. | passed | 38.77 s |
| `hardware_tests/test_debug_log.py::test_clean_close[usb]` | A line logged just before SYST:REB, or before PC Access goes on, is in the file, whatever the flush interval. | passed | 32.10 s |
| `hardware_tests/test_debug_log.py::test_pc_access_drops[sd]` | Lines logged while a Volume has PC Access on never reach it, even afterwards; the other Volume has them. | passed | 53.78 s |
| `hardware_tests/test_debug_log.py::test_pc_access_drops[usb]` | Lines logged while a Volume has PC Access on never reach it, even afterwards; the other Volume has them. | passed | 44.35 s |
| `hardware_tests/test_debug_log.py::test_fatal_logged_next_boot` | After a Fatal Error the next boot's log.csv has one INFO line about it, and the boot after that has none. | passed | 53.05 s |
| `hardware_tests/test_debug_log.py::test_log_storm` | Two tasks logging as fast as they can for 10 s: every line is in the file or counted as lost, none torn; SCPI answers within 200 ms; no missed check-in. | passed | 37.97 s |
| `hardware_tests/test_debug_log.py::test_no_volume` | With no Volume, and one fitted later: no Warning, and its folder appears. | passed | 18.42 s |
| `hardware_tests/test_debug_log.py::test_core_has_no_application_log` | The Core firmware (no Application) writes log.csv and no application\_log.csv. | passed | 53.36 s |
| `hardware_tests/test_display.py::test_tft_spi_setup` | SPI4 drives the panel as master at &lt;= 62.5 MHz on the sw-001 pins, with a DMA stream on its TX request. | passed | 1078.59 s |
| `hardware_tests/test_display.py::test_backlight_pwm` | PE5 is TIM15 CH1 PWM at 25 kHz, on after startup, and switched on only once the first full frame was flushed (no garbage at power-on). | passed | 6.57 s |
| `hardware_tests/test_display.py::test_backlight_brightness_param` | DISPLAY's Backlight Config Parameter (5-100 %, default 100) changes the PWM duty within 0.5 s when set over SCPI, and survives a reset. | passed | 31.74 s |
| `hardware_tests/test_display.py::test_frames_flushed_by_dma` | A screen change is flushed through DMA (completed by its interrupt), with no transfer errors, and a full-screen redraw takes &lt; 20 ms. | passed | 16.86 s |
| `hardware_tests/test_display.py::test_startup_screen` | From reset: "By Dan M0WUT", "Starting &lt;Service> service..." for each Service in registration order, then "Initialisation complete", then the first page with no extra wait. Also the version label, both logos, and that a key pressed during startup does nothing. | passed | 7.85 s |
| `hardware_tests/test_display.py::test_colours` | Snapshot of a Service page: background #080808, title and legend #e1970c, list text white, and Config Parameter and Status Value rows the same colour. | passed | 7.03 s |
| `hardware_tests/test_display.py::test_blank_prompt_on_lcd` | A blank config: the LCD shows the UART's question, with only Soft Key 4 in the legend and a "hold 3 s" line. Holding shows rising progress; a 1 s hold resets it and does nothing; a 3 s hold carries on with the boot. | passed | 26.46 s |
| `hardware_tests/test_display.py::test_corrupt_prompt_on_lcd` | A corrupt block: the LCD names the Service whose config failed. | passed | 10.96 s |
| `hardware_tests/test_display.py::test_factory_reset_on_lcd` | Soft Keys 1+4 held at power-on: the LCD shows the Factory Reset hold and its progress; released early, it says the Factory Reset was cancelled. | passed | 8.36 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[running]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 30.59 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[during-flush]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 30.73 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[config-load]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 26.01 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[stack-overflow]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 30.33 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[ninth-warning]` | In every context the whole screen shows the code, message and supplementary text, with no popup, and the backlight stays on. The legend shows only Soft Key 4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress rises, then goes back to 0), change nothing; 10 s later it is still showing. | passed | 30.68 s |
| `hardware_tests/test_display.py::test_fatal_restart[running]` | Holding Soft Key 4 for 3 s restarts the board (progress rises while held): it boots again after a software reset and reports the Fatal Error. Works both while running and in the boot code before the scheduler starts. | passed | 12.02 s |
| `hardware_tests/test_display.py::test_fatal_restart[config-load]` | Holding Soft Key 4 for 3 s restarts the board (progress rises while held): it boots again after a software reset and reports the Fatal Error. Works both while running and in the boot code before the scheduler starts. | passed | 12.88 s |
| `hardware_tests/test_display.py::test_fatal_hold_ignores_debugger` | A debugger that moves, resets and stops the cycle counter doesn't change how long the Restart hold takes: a 1.5 s hold shows the progress for the real time held, doesn't restart, and a 3.5 s hold afterwards does. | passed | 14.53 s |
| `hardware_tests/test_display.py::test_fatal_restart_blocked` | A Service can block the restart while a condition holds (the Thermal Service will, above the warning temperature, #52). Blocked: the cell reads "Blocked", the screen gives the reason, and a 4 s hold doesn't restart. Once the condition clears, the cell reads "Restart" within about 1 s and a 3 s hold restarts. | passed | 19.24 s |
| `hardware_tests/test_editing.py::test_integer_editor` | Count (0-100, step 5): legend UP DOWN Save Back; UP and DOWN step by 5 and wrap at the ends; Back discards; Save writes through the generic path (the side effect runs), returns to the selection list on the same row with the new value, and the value survives a reset. | passed | 29.74 s |
| `hardware_tests/test_editing.py::test_number_auto_repeat` | Holding UP steps once at the press, then again every 0.1 s from 0.5 s. | passed | 34.58 s |
| `hardware_tests/test_editing.py::test_float_editor` | Gain: steps of 0.5 shown with one decimal, wrapping between 0.0 and 10.0. | passed | 19.53 s |
| `hardware_tests/test_editing.py::test_float_editor_shown_units` | A Thermal threshold with the unit set to Fahrenheit is edited in degrees F: it wraps at the ends of its range in F (-40.0 to 302.0, the TMP102's -40 to 150 C) and steps by 0.1 F, and is stored in degrees C. | passed | 13.81 s |
| `hardware_tests/test_editing.py::test_boolean_editor` | Enabled: UP and DOWN both toggle; Save writes it. | passed | 19.73 s |
| `hardware_tests/test_editing.py::test_enum_editor` | Mode: UP and DOWN step through OFF, SLOW, FAST, wrapping at the ends. | passed | 20.98 s |
| `hardware_tests/test_editing.py::test_text_editor_characters` | The highlighted character (an orange box in the snapshot) steps through the editable character list exactly once, in order, with UP, wrapping from the last back to the first; DOWN goes the other way. | passed | 68.38 s |
| `hardware_tests/test_editing.py::test_text_editor_cursor` | RIGHT moves right, one past the end, then wraps to the start. Past the end, UP adds the list's first character and Del does nothing. Del deletes the highlighted character and closes the gap. At full length RIGHT wraps from the last character. | passed | 40.00 s |
| `hardware_tests/test_editing.py::test_text_editor_holds` | A short RIGHT or Del acts once, on release. Holding RIGHT shows progress and saves at 2 s, and the release doesn't also move the cursor. Holding Del 2 s goes Back: nothing saved, nothing deleted. | passed | 25.15 s |
| `hardware_tests/test_editing.py::test_text_charset` | Text Config Parameters only take characters from the editable list, on every path: SCPI refuses others (-224). A value stored before that rule, holding one, shows unchanged; UP or DOWN on that character jump to the start of the editable character list. | passed | 22.03 s |
| `hardware_tests/test_editing.py::test_ip_editor` | Address: the editor cycles only 0-9 and "."; a valid address is saved; an invalid one is refused with a popup and nothing changes. | passed | 41.00 s |
| `hardware_tests/test_editing.py::test_secret_editor` | Password: the row shows dots; the editor starts blank, and the old value is never in the UI state or on screen (only the empty highlight box is drawn); Save stores the new one, Back keeps it. | passed | 28.10 s |
| `hardware_tests/test_editing.py::test_save_refused_popup` | Gain to 8.5 with Enabled ON is refused by the Service's own rule: a popup with its reason, nothing saved. While it's up, the legend shows only OK and stays visible, other keys do nothing, and it is still up 10 s later. OK returns to the editor with 8.5 still there. | passed | 29.97 s |
| `hardware_tests/test_editing.py::test_save_needs_restart` | Channels applies after a restart: Save stores it and offers Restart now / Later. Later closes the popup; Restart restarts the board. | passed | 40.87 s |
| `hardware_tests/test_editing.py::test_editor_keeps_its_copy` | While Count is being edited, SCPI sets it: the editor keeps the user's value; Back then shows the SCPI value. | passed | 29.27 s |
| `hardware_tests/test_editing.py::test_warning_popup_over_editor` | A Warning raised while editing pops up for 2 s over the editor; keys keep editing underneath, and the edit is intact afterwards. | passed | 22.63 s |
| `hardware_tests/test_editing.py::test_manual_text_editor_looks_right` | A person checks the text Editor: the highlighted character, the legend with its "hold 2 s" lines, and a secret's row shown as dots. Press the real Soft Key 1 if it looks right, Soft Key 4 if not. | skipped | 0.00 s |
| `hardware_tests/test_framework.py::test_initialise_order` | Every Service initialises in registration order before the scheduler starts; no tick before. | passed | 18.11 s |
| `hardware_tests/test_framework.py::test_tick_periods` | Services tick at their declared periods (100 ms and 250 ms) within ±1 %, by the host clock. | passed | 12.48 s |
| `hardware_tests/test_framework.py::test_application_base` | The Application derives from ApplicationService and is registered. With no Instrument Board fitted there is nothing to validate, so its validate\_instrument\_board() is not called (issue #45). | passed | 1.81 s |
| `hardware_tests/test_framework.py::test_config_printed_at_boot` | Each Service prints its Config Parameters at boot, with units; secrets are masked. | passed | 1.81 s |
| `hardware_tests/test_framework.py::test_too_many_config_params_fatal` | A Service declaring more Config Parameters than the limit (32, issue #75) is a Fatal Error at boot naming it, rather than a parameter silently dropped. | passed | 19.45 s |
| `hardware_tests/test_framework.py::test_log_line_format` | Every log line is: timestamp, \[Service\], severity, Error Code (or blank), message. | passed | 13.29 s |
| `hardware_tests/test_framework.py::test_log_levels` | Per-Service Log levels, set over SCPI, filter messages on the UART; Helpers follow CORE; changes apply at once. | passed | 9.61 s |
| `hardware_tests/test_framework.py::test_time_from_boot` | Timestamps start at 1970-01-01T00:00:00 at boot and track real time within 0.5 %. | passed | 11.97 s |
| `hardware_tests/test_framework.py::test_error_code_numbering` | Codes are 100 x (ServiceId + 1) + n with the header's message and severity, in the error queue and on the UART. | passed | 4.07 s |
| `hardware_tests/test_framework.py::test_warning_raise` | A raise logs code, message and supplementary text, sets QUEStionable bit 9, and turns the LED amber. | passed | 4.32 s |
| `hardware_tests/test_framework.py::test_warning_update_in_place` | Raising an active code again updates it, with no new entry: one clear leaves none active. | passed | 4.11 s |
| `hardware_tests/test_framework.py::test_warning_clear` | Clearing by code removes only that one; with none left the LED goes off. | passed | 4.42 s |
| `hardware_tests/test_framework.py::test_nine_warnings_fatal` | A 9th active Warning is a Fatal Error. | passed | 9.42 s |
| `hardware_tests/test_framework.py::test_fatal_error` | Printed with code and Service, repeated every 2 s, other tasks stop, red LED blinks at 0.5 Hz, and the board never reboots (10 s > the 4 s IWDG timeout, so the fatal loop feeds it). | passed | 19.98 s |
| `hardware_tests/test_framework.py::test_fatal_clock_ignores_debugger` | A debugger that moves, resets and stops the cycle counter doesn't change the Fatal Error loop's timing: the UART line still repeats every 2 s. | passed | 23.57 s |
| `hardware_tests/test_framework.py::test_stack_overflow_fatal` | An overflowing task is a Fatal Error naming its Service. | passed | 9.21 s |
| `hardware_tests/test_framework.py::test_watchdog_quiet_when_healthy` | 20 s of normal running, no reset. | passed | 21.80 s |
| `hardware_tests/test_framework.py::test_watchdog_resets_hung_task` | Real EEPROM (the record needs it): a task that stops checking in resets the board. The next boot reports a watchdog reset and logs the Service, and raises a Warning naming it, which is first in the error queue. | passed | 27.99 s |
| `hardware_tests/test_framework.py::test_watchdog_frozen_under_debugger` | Halting the core over SWD for 6 s (longer than the 4 s timeout) causes no reset. | passed | 24.44 s |
| `hardware_tests/test_harness.py::test_report_contents` | REPORT.md and report.xml record exactly what was tested, and every test's result and time, with what it checks from its docstring. | passed | 0.16 s |
| `hardware_tests/test_harness.py::test_hook_never_blocks` | A failing test never blocks the commit, and the report is part of that same commit. | passed | 0.19 s |
| `hardware_tests/test_harness.py::test_hook_skips_docs_only` | A commit that stages only docs runs nothing and leaves the report alone. | passed | 0.22 s |
| `hardware_tests/test_harness.py::test_hook_no_hardware` | With no STLINK-V3 the commit still goes through and the report says why nothing ran. | passed | 0.07 s |
| `hardware_tests/test_harness.py::test_hook_skip_env` | GTE\_SKIP\_TESTS=1 skips the suite on purpose, and the report says so. | passed | 0.07 s |
| `hardware_tests/test_harness.py::test_hook_pytest_missing` | When pytest can't start (say a worktree with no hardware\_tests/.venv), the report says the suite didn't run, never an earlier run's result. | passed | 0.24 s |
| `hardware_tests/test_harness.py::test_rigs_found` | A rig is a hub with everything below it, on both halves of a USB 3 hub; devices elsewhere, and the same port numbers on another controller, are not part of it. | passed | 0.00 s |
| `hardware_tests/test_harness.py::test_rigs_ambiguous` | Two STLINKs or two Ethernet adapters on one hub are refused, not guessed at. | passed | 0.00 s |
| `hardware_tests/test_harness.py::test_rig_taken` | A run with hardware tests holds its rig by itself, and lets go after. | passed | 0.12 s |
| `hardware_tests/test_harness.py::test_rig_only_for_hardware` | Tests that don't need the board take no rig, nor does listing tests. Code that touches the board takes one even in a test that isn't marked. | passed | 0.34 s |
| `hardware_tests/test_harness.py::test_rig_busy` | While someone else has the only rig, nothing runs: the run ends after the wait, failing, and says who has it. | passed | 2.43 s |
| `hardware_tests/test_harness.py::test_rig_waits` | It starts as soon as a rig is free. | passed | 3.13 s |
| `hardware_tests/test_harness.py::test_rig_wait_fits` | The wait outlasts a whole chunk, and a full wait and then a chunk at its limit stay under the 2 h a background command may run. | passed | 0.00 s |
| `hardware_tests/test_harness.py::test_rig_killed` | A run that is killed leaves its rig free. | passed | 0.21 s |
| `hardware_tests/test_harness.py::test_rig_random` | With several rigs free, which one a run gets is random, and a busy one is never taken. | passed | 0.59 s |
| `hardware_tests/test_harness.py::test_rig_inherited` | Under "rigs.py run", it uses the rig it was given: no waiting for itself. | passed | 0.19 s |
| `hardware_tests/test_harness.py::test_rig_tool` | rigs.py run gives its command the rig's STLINK, and gives up like pytest. | passed | 1.16 s |
| `hardware_tests/test_harness.py::test_suite_claim` | A suite claim holds the rig from claim to release: its runs use it, one after another, and nobody else gets it in between, even with no run going. | passed | 3.01 s |
| `hardware_tests/test_harness.py::test_suite_runs_one_at_a_time` | A second run of the same suite waits for the first to end, and a run of the suite that is killed leaves the rig to the suite, not to anyone else. | passed | 4.74 s |
| `hardware_tests/test_harness.py::test_suite_claim_lapses` | A suite claim with no run under it lapses, and its token then fails, saying why, rather than taking another rig. | passed | 1.82 s |
| `hardware_tests/test_harness.py::test_suite_lapse_after_killed_run` | A run under a suite claim keeps the claim fresh while it runs, so if it is killed, the claim lapses only the lapse time after that, not after its start. | passed | 7.01 s |
| `hardware_tests/test_harness.py::test_suite_release_refused` | Release needs the suite's token, and refuses while one of its runs is going. | passed | 0.36 s |
| `hardware_tests/test_harness.py::test_hook_bench_busy` | While other runs hold every rig, the hook's pytest waits, then the report says "not run: bench busy"; the commit still goes through. | passed | 2.30 s |
| `hardware_tests/test_harness.py::test_chunks_cover_everything` | Every test of the real suite is in exactly one chunk, and a name's chunks are numbered from 1 without gaps. | passed | 0.36 s |
| `hardware_tests/test_harness.py::test_chunk_mark_required[none]` | A test with no chunk mark, two, or an unknown one stops the collection. | passed | 0.14 s |
| `hardware_tests/test_harness.py::test_chunk_mark_required[two]` | A test with no chunk mark, two, or an unknown one stops the collection. | passed | 0.14 s |
| `hardware_tests/test_harness.py::test_chunk_mark_required[unknown]` | A test with no chunk mark, two, or an unknown one stops the collection. | passed | 0.14 s |
| `hardware_tests/test_harness.py::test_chunk_runs_its_own` | A chunk runs its tests only, and says where it saved its result. | passed | 0.17 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk web1 -k c]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.11 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk web1 -m core1]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.11 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk web1 -x]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.11 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk web1 --no-flash]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.11 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk web1 hardware_tests/test_web.py]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.11 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk web1 --gte-merge]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.11 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk web3]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.16 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-chunk nothing1]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.12 s |
| `hardware_tests/test_harness.py::test_chunk_whole_only[--gte-merge -k c]` | Nothing narrower than a whole chunk, or a whole suite to join, is accepted. | passed | 0.11 s |
| `hardware_tests/test_harness.py::test_chunk_needs_staged` | With unstaged or untracked changes a chunk and a merge are refused, as the hash wouldn't say what was tested. | passed | 0.22 s |
| `hardware_tests/test_harness.py::test_merge` | The joined report and XML hold every test once, in the suite's order, with the right counts, the chunks' rigs and Boards, and each test's description. | passed | 0.62 s |
| `hardware_tests/test_harness.py::test_merge_refuses_missing` | Refused with no results, with a chunk missing, and with one cut short. | passed | 0.98 s |
| `hardware_tests/test_harness.py::test_merge_refuses_other_code` | Refused for a chunk run on other staged changes, or on another parent commit. | passed | 0.84 s |
| `hardware_tests/test_harness.py::test_merge_refuses_changed_while_running` | A chunk during which the code changed doesn't count. | passed | 0.65 s |
| `hardware_tests/test_harness.py::test_merge_refuses_firmware` | Refused if the chunks ran different firmware versions. | passed | 0.64 s |
| `hardware_tests/test_harness.py::test_merge_refuses_options` | Refused if only some chunks ran with --manual. | passed | 0.65 s |
| `hardware_tests/test_harness.py::test_merge_refuses_wrong_tests` | Refused if a test is in no chunk's results, or in two, or isn't in the suite. | passed | 1.00 s |
| `hardware_tests/test_harness.py::test_merge_refuses_long` | Refused, saying which to split, if a chunk took longer than the limit. | passed | 0.65 s |
| `hardware_tests/test_harness.py::test_merge_latest_attempt` | A chunk run again counts as it was the last time, and the report lists what came before. | passed | 0.88 s |
| `hardware_tests/test_harness.py::test_merge_other_directory` | Results made in another checkout are joined with --gte-results. | passed | 0.79 s |
| `hardware_tests/test_harness.py::test_hook_uses_joined_report` | The hook commits a joined report of exactly what is staged, whatever its results and even with no hardware or GTE\_SKIP\_TESTS, and runs nothing. | passed | 0.67 s |
| `hardware_tests/test_harness.py::test_hook_refuses_other_report[staged]` | A report of other changes or another parent, with unstaged changes about, or that isn't a joined one: the hook runs the suite, as if there were none. | passed | 0.80 s |
| `hardware_tests/test_harness.py::test_hook_refuses_other_report[unstaged]` | A report of other changes or another parent, with unstaged changes about, or that isn't a joined one: the hook runs the suite, as if there were none. | passed | 0.79 s |
| `hardware_tests/test_harness.py::test_hook_refuses_other_report[parent]` | A report of other changes or another parent, with unstaged changes about, or that isn't a joined one: the hook runs the suite, as if there were none. | passed | 0.80 s |
| `hardware_tests/test_harness.py::test_hook_refuses_other_report[not joined]` | A report of other changes or another parent, with unstaged changes about, or that isn't a joined one: the hook runs the suite, as if there were none. | passed | 0.80 s |
| `hardware_tests/test_harness.py::test_openocd_and_ports_guarded` | The real suite loads rigs.py, and everything that reaches the board (OpenOCD, the UART and SCPI ports) takes a rig, and the first two use that rig's STLINK. | passed | 0.00 s |
| `hardware_tests/test_harness.py::test_spikes_not_collected` | The suite never collects the bring-up spikes. | passed | 0.36 s |
| `hardware_tests/test_harness.py::test_every_test_described` | Every test has a docstring, which the report shows as what it checks. | passed | 0.08 s |
| `hardware_tests/test_harness.py::test_python_style` | All of the repo's Python is black-formatted, passes flake8 (max line 88) and pyright, and pyrightconfig.json names no missing paths. | passed | 3.17 s |
| `hardware_tests/test_harness.py::test_icon_font_committed` | The committed icon font (issue #71) holds exactly the seven Font Awesome 5 glyphs, at 12 px and 4 bpp, made by the pinned lv\_font\_conv from the Font Awesome file of the LVGL version platformio.ini uses; the UI Service draws each of them. | passed | 0.00 s |
| `hardware_tests/test_harness.py::test_cpp_style` | Our C++ follows Google style: clang-format (Google) and a clean cpplint. Anything inside an @scpi documentation block is exempt. | passed | 2.38 s |
| `hardware_tests/test_harness.py::test_build_ignores_outer_git` | Builds run PlatformIO without the outer git's GIT\_\* variables. Under the pre-commit hook, git sets GIT\_INDEX\_FILE (and in a worktree GIT\_DIR); a build that installs a git-pinned library (the Vrekrer SCPI parser) would otherwise clone into the commit's own index and break the commit (issue #50). | passed | 0.00 s |
| `hardware_tests/test_home_assistant.py::test_parameters` | #16's settings with their defaults; the password is Secret. | passed | 1951.81 s |
| `hardware_tests/test_home_assistant.py::test_disabled` | Set up but not enabled: no connection at all. | passed | 19.09 s |
| `hardware_tests/test_home_assistant.py::test_connect` | CONNECT carries the client id, credentials, a keep-alive and the Last Will; then \`online\` is published, retained. | passed | 4.58 s |
| `hardware_tests/test_home_assistant.py::test_keep_alive` | Nothing to publish for two keep-alive periods: PINGREQs keep it up. | passed | 26.64 s |
| `hardware_tests/test_home_assistant.py::test_refused` | A refused CONNECT is Warning 1201, retried no faster than every 5 s; once the broker accepts, the Warning clears. | passed | 14.65 s |
| `hardware_tests/test_home_assistant.py::test_unreachable` | Nothing listening on the port is Warning 1202, and it keeps trying. | passed | 9.66 s |
| `hardware_tests/test_home_assistant.py::test_disabled_clears_warning` | Turning the export off clears its Warning: a broker that isn't used isn't a problem. | passed | 5.02 s |
| `hardware_tests/test_home_assistant.py::test_enable_needs_broker_host` | With no broker host, turning the export on is refused (-221), and it stays off. | passed | 3.97 s |
| `hardware_tests/test_home_assistant.py::test_no_broker_host` | The broker host cleared while the export is on: Warning 1203 while it is empty, and no connection. A host again connects and clears the Warning. | passed | 5.74 s |
| `hardware_tests/test_home_assistant.py::test_broker_hostname` | The broker host as a name, resolved through the bench DNS; the "broker" Status Value gives the address in use. | passed | 5.73 s |
| `hardware_tests/test_home_assistant.py::test_discovery_complete` | One retained discovery message per Status Value and non-secret Config Parameter of every Service but OSS\_LICENCES, and nothing else. No two share an id or a name. | passed | 6.43 s |
| `hardware_tests/test_home_assistant.py::test_discovery_payload` | Every entity's name, ids, topics, icon and device; read-only. | passed | 20.02 s |
| `hardware_tests/test_home_assistant.py::test_entity_kinds` | Booleans are binary\_sensors; temperatures have their unit, a device class and a state class; Config Parameters have the cog icon and no device class. | passed | 4.57 s |
| `hardware_tests/test_home_assistant.py::test_power_and_fan_icons` | Voltage, current, power and fan speed icons (no such Sensors on LCD Board v1). | xfailed | 4.56 s |
| `hardware_tests/test_home_assistant.py::test_states_match_scpi` | Every entity's retained state is the value SCPI gives (temperatures in whole degrees, booleans ON/OFF). | passed | 7.69 s |
| `hardware_tests/test_home_assistant.py::test_secrets_never_sent` | No Secret Config Parameter is an entity, and no password is ever sent except HOME\_ASSISTANT's own, in CONNECT. | passed | 4.62 s |
| `hardware_tests/test_home_assistant.py::test_warning_count` | CORE's active Warning count is an entity, and follows Warnings. | passed | 6.18 s |
| `hardware_tests/test_home_assistant.py::test_publish_on_change` | A changed value is published within the interval; unchanged ones aren't published again. | passed | 10.77 s |
| `hardware_tests/test_home_assistant.py::test_rate_limit` | A value changing every 200 ms is published at most once per interval, and its last value within an interval of the last change. | passed | 13.99 s |
| `hardware_tests/test_home_assistant.py::test_change_threshold` | A temperature is published in whole degrees, so a change that doesn't move the whole degree isn't published. | passed | 8.81 s |
| `hardware_tests/test_home_assistant.py::test_reconnect` | The broker drops the connection: the GTE reconnects and publishes everything again. | passed | 5.18 s |
| `hardware_tests/test_home_assistant.py::test_link_loss` | The link drops and comes back: reconnect with a full publish. | passed | 11.37 s |
| `hardware_tests/test_home_assistant.py::test_live_settings` | A new discovery prefix: \`offline\`, a clean disconnect, and everything discovered again under the new prefix. No restart. | passed | 5.93 s |
| `hardware_tests/test_home_assistant.py::test_disable` | Turning it off publishes \`offline\` and disconnects cleanly, for good; on again connects. | passed | 12.32 s |
| `hardware_tests/test_home_assistant.py::test_hostname` | After a hostname change and a restart, the HA device is named after the new hostname, and the unique ids stay the same. | passed | 27.48 s |
| `hardware_tests/test_home_assistant.py::test_temperature_unit` | With THERMAL in Fahrenheit, temperatures are rediscovered in °F and published in whole °F. | passed | 16.81 s |
| `hardware_tests/test_home_assistant.py::test_status_values` | HOME\_ASSISTANT's own Status Values. | passed | 5.63 s |
| `hardware_tests/test_home_assistant.py::test_memory` | After two full publishes (connect, broker drop, reconnect), the HOME\_ASSISTANT task has at least MIN\_STACK\_WORDS of its stack never used, and its entity records take no more than HEAP\_SHARE of the heap. | passed | 5.17 s |
| `hardware_tests/test_home_assistant.py::test_real_entities` | Home Assistant accepts every discovery message: exactly one entity per exported value, each named after its device and then "&lt;Service> · &lt;Label>". Nothing about MQTT in its log. | passed | 10.39 s |
| `hardware_tests/test_home_assistant.py::test_real_device` | Every entity is on one HA device: id gte\_&lt;mac>, manufacturer M0WUT, model and software version the Instrument's, named after the hostname. | passed | 5.72 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[boolean status]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.23 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[integer status]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.13 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[bytes status]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 6.19 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[temperature status]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.07 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[text status]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.13 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[integer parameter]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.13 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[float parameter]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.13 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[boolean parameter]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.08 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[text parameter]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 6.19 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[enumeration parameter]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.07 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[IP address parameter]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.13 s |
| `hardware_tests/test_home_assistant.py::test_real_value_kinds[temperature parameter]` | Each kind of value as Home Assistant shows it: its domain, state, unit, device class, state class and icon. Booleans are on/off binary sensors, temperatures whole degrees, and Status Values with a number are measurements. A Config Parameter's state is its SCPI value. | passed | 5.13 s |
| `hardware_tests/test_home_assistant.py::test_real_values` | Changes reach Home Assistant: a temperature in whole degrees, a Config Parameter, and the active Warning count. | passed | 7.75 s |
| `hardware_tests/test_home_assistant.py::test_real_unavailable` | The link drops: the broker publishes the Last Will and every entity goes unavailable. The link comes back: every entity is available again. | passed | 29.64 s |
| `hardware_tests/test_i2c.py::test_probe` | The EEPROM and TMP102 ACK; the Board and IO Expander addresses don't (none are fitted). 500 probes of an absent address don't disturb the next read. | passed | 16.06 s |
| `hardware_tests/test_i2c.py::test_read_known_registers` | The TMP102's limits read their power-on values in both byte orders, by byte, by word and as a block, and the EEPROM's factory ID reads through 2-byte addressing. | passed | 3.82 s |
| `hardware_tests/test_i2c.py::test_write_read_back` | A 16-bit write to the TMP102's T\_HIGH reads back in the same byte order, and a byte write to a spare EEPROM address reads back; both are restored. | passed | 4.02 s |
| `hardware_tests/test_i2c.py::test_data_nack` | Reading a block from an absent address gives -1 and nothing else happens. | passed | 3.92 s |
| `hardware_tests/test_i2c.py::test_failure_fatal[read8]` | A failed byte or word transfer while running is a Fatal Error naming the bus, address and register. | passed | 8.86 s |
| `hardware_tests/test_i2c.py::test_failure_fatal[read16]` | A failed byte or word transfer while running is a Fatal Error naming the bus, address and register. | passed | 9.22 s |
| `hardware_tests/test_i2c.py::test_failure_fatal[write8]` | A failed byte or word transfer while running is a Fatal Error naming the bus, address and register. | passed | 9.21 s |
| `hardware_tests/test_i2c.py::test_failure_fatal[write16]` | A failed byte or word transfer while running is a Fatal Error naming the bus, address and register. | passed | 9.21 s |
| `hardware_tests/test_i2c.py::test_failure_recorded` | Real EEPROM: the Fatal Error after a failed read is still saved over the same bus, and reported at the next boot. | passed | 19.75 s |
| `hardware_tests/test_i2c.py::test_scan` | The boot scan finds the EEPROM and TMP102 on the internal bus and nothing on CN7 and CN8 (nothing is plugged in), in CORE's Status Values and the boot log. | passed | 14.90 s |
| `hardware_tests/test_i2c.py::test_scan_once_and_quick` | All three buses are scanned once, in under 100 ms, and not again. | passed | 8.91 s |
| `hardware_tests/test_i2c.py::test_manual_user_bus[CN7]` | A person plugs an I2C device into CN7 (then CN8): it is listed on that bus only after a restart. With SDA shorted to GND the board still boots, quickly, and reports "bus stuck". | skipped | 0.00 s |
| `hardware_tests/test_i2c.py::test_manual_user_bus[CN8]` | A person plugs an I2C device into CN7 (then CN8): it is listed on that bus only after a restart. With SDA shorted to GND the board still boots, quickly, and reports "bus stuck". | skipped | 0.00 s |
| `hardware_tests/test_icon_window.py::test_window_on_every_page` | On every carousel page (Application, Service and Warnings pages), with the legend showing and, on an Application page, hidden: inside the window there are only the icons shown, each in its own colour, and empty slots are background. | passed | 469.30 s |
| `hardware_tests/test_icon_window.py::test_titles_stop_before_window` | Core's titles are 142 px wide and end in dots if too long: an editor titled "Beep on remote operation" stops before the window. The longest page title in use, "Test Application", is shown in full. | passed | 23.95 s |
| `hardware_tests/test_icon_window.py::test_application_page_under_window` | The test Application's pages draw magenta under the whole window: none of it shows, as the window's opaque background covers it. | passed | 8.90 s |
| `hardware_tests/test_icon_window.py::test_icons_over_popup_and_dialog` | A Warning popup (from y = 30) and a dialog (from y = 20) leave the icons showing and unchanged: the popup, the Format confirmation. | passed | 20.93 s |
| `hardware_tests/test_icon_window.py::test_remote_icon` | REM (white) shows exactly while the SCPI Service's "remote" is 1: a USB session, SYST:LOC, SYST:REM, a TCP session, and Local held. | passed | 10.40 s |
| `hardware_tests/test_icon_window.py::test_logging_icon` | The red dot shows while Application Logging is on: from its start until its last row is written, as the Status Value applicationLogging. | passed | 10.76 s |
| `hardware_tests/test_icon_window.py::test_pc_connected_icon` | The PC icon follows pcConnected (read over TCP): deconfigured by the PC (as good as unplugged on this board, issue #20), it goes; configured again, it's back. | passed | 4.97 s |
| `hardware_tests/test_icon_window.py::test_ethernet_icon` | The Ethernet icon shows with a link and an address: the PHY off hides it, on again it's back with the address, and a lease renewal doesn't hide it. | passed | 6.44 s |
| `hardware_tests/test_icon_window.py::test_ethernet_icon_needs_address` | With a link but no DHCP server, there's no address and no Ethernet icon; the icon shows once the lease comes. | passed | 9.26 s |
| `hardware_tests/test_icon_window.py::test_ntp_icon` | NTP (white) shows while the time is current: not before the first sync, from it on, not while useNtp is OFF, and shown after the sync that follows turning it back ON. | passed | 5.93 s |
| `hardware_tests/test_icon_window.py::test_ntp_icon_stale` | With ntpUpdateInterval 1 min and a server that stops answering, NTP shows until 2 min after the last good sync and is gone by 0.5 s after that. Takes about 2.5 minutes. | passed | 125.42 s |
| `hardware_tests/test_icon_window.py::test_volume_icon[sd]` | A Volume's icon: hidden while Absent; white while GTE has it (Mounting, GTE, Formatting); green while the PC has it (PC Access on, then Releasing); red when Unusable; hidden with PC Access on and the medium gone. The PC icon doesn't change. Erases the medium. | passed | 30.94 s |
| `hardware_tests/test_icon_window.py::test_volume_icon[usb]` | A Volume's icon: hidden while Absent; white while GTE has it (Mounting, GTE, Formatting); green while the PC has it (PC Access on, then Releasing); red when Unusable; hidden with PC Access on and the medium gone. The PC icon doesn't change. Erases the medium. | passed | 43.37 s |
| `hardware_tests/test_icon_window.py::test_pc_access_icon` | PC Access turns the medium's own icon green, and back to white when it goes off; the PC icon doesn't change. | passed | 12.21 s |
| `hardware_tests/test_icon_window.py::test_temperature_slot_reserved` | Slot 8 (the Warning temperature, drawn by issue #52) is always empty, also while Warnings are active. | passed | 10.05 s |
| `hardware_tests/test_icon_window.py::test_warning_icon` | The Warnings icon (amber) appears only while Warnings are active, with how many: 1, 2 and 8; hidden once all are cleared. | passed | 27.00 s |
| `hardware_tests/test_icon_window.py::test_manual_icon_window_looks_right` | A person checks how the Icon Window looks with as many icons on as possible (REM, Application Logging, PC, Ethernet, NTP, the SD card green, the USB stick white, 3 Warnings), on a Service page and on an Application page. At each one, press Soft Key 1 if it looks right, Soft Key 4 if not. Look for: legible glyphs and text, even spacing, the right colours, nothing cut off at the edges. | skipped | 0.00 s |
| `hardware_tests/test_integration.py::test_ui_survives_update_storm` | Two tasks change Status Values at ~1 kHz for 20 s while keys are pressed: no Fatal Error, no watchdog reset, flushes keep completing, and the page shows the final values, as SCPI gives them. | passed | 456.76 s |
| `hardware_tests/test_integration.py::test_cdc_soak` | 2,000 back-to-back queries: every reply complete and correct. | passed | 7.83 s |
| `hardware_tests/test_integration.py::test_bus_shared_between_tasks` | 20 s of EEPROM reads and config saves in the SCPI task, with another task reading the TMP102 all the time: every value is right. | passed | 42.96 s |
| `hardware_tests/test_integration.py::test_cleanup_responsive` | Deleting a folder of 1,000 files during a run: no row lost and no missed check-in. | passed | 404.17 s |
| `hardware_tests/test_integration.py::test_clock_held` | A clock correction during Application Logging waits: the rows' times have no jump. It's applied on stop, on \*RST, and when the last Volume is lost. | passed | 51.10 s |
| `hardware_tests/test_integration.py::test_services_run_during_format` | While the USB stick is formatted, SCPI answers in &lt; 250 ms, the LCD goes on being drawn, the SD card works, and no Service misses a check-in. | passed | 13.34 s |
| `hardware_tests/test_integration.py::test_scpi_during_transfers` | While both drives are busy, every \*IDN? on USB is answered in &lt; 250 ms. | passed | 57.35 s |
| `hardware_tests/test_integration.py::test_tcp_scpi_during_transfers` | The same over TCP. | passed | 41.90 s |
| `hardware_tests/test_integration.py::test_lcd_during_transfers` | While both drives are busy, key presses act and frames are flushed. | passed | 44.25 s |
| `hardware_tests/test_integration.py::test_scpi_during_requests` | With two clients requesting as fast as they can, SCPI answers within 250 ms, on USB and then on TCP, and a Soft Key still changes the LCD's page. | passed | 5.47 s |
| `hardware_tests/test_integration.py::test_log_written_during_requests` | Three clients requesting as fast as they can for 30 s, with lines logged all the time: the Debug log's SD card and USB stick carry on (no I/O Warning), and no check-in is missed. | passed | 34.00 s |
| `hardware_tests/test_log_cleanup_errors.py::test_cleanup_busy_goes_on` | The Volume busy for a moment while old folders are deleted: the deletion goes on to the end, with no Warning. | passed | 2923.74 s |
| `hardware_tests/test_log_cleanup_errors.py::test_cleanup_error_warns[IO-1-I/O error]` | A Volume error, or the Volume busy for too long, while old folders are deleted: the deletion stops, with a line in the Debug log and a Warning. The next file finishes the half-deleted folder, though there's room for it by then. | passed | 174.30 s |
| `hardware_tests/test_log_cleanup_errors.py::test_cleanup_error_warns[BUSY-3-Busy]` | A Volume error, or the Volume busy for too long, while old folders are deleted: the deletion stops, with a line in the Debug log and a Warning. The next file finishes the half-deleted folder, though there's room for it by then. | passed | 121.53 s |
| `hardware_tests/test_log_folders.py::test_folder_per_boot[sd]` | Each boot's folder is numbered one above the last, on each Volume by itself. | passed | 58.48 s |
| `hardware_tests/test_log_folders.py::test_folder_per_boot[usb]` | Each boot's folder is numbered one above the last, on each Volume by itself. | passed | 48.19 s |
| `hardware_tests/test_log_folders.py::test_folder_numbering` | Empty: 0001. The next is above the highest, not in a gap; 9999 is followed by 10000; other names are ignored, and neither overwritten nor deleted. | passed | 43.41 s |
| `hardware_tests/test_log_folders.py::test_same_volume_returns` | PC Access on and off in one boot: the same folder, the same file. | passed | 25.82 s |
| `hardware_tests/test_log_folders.py::test_other_volume_returns` | Formatted, or the folder deleted by the PC: a new folder, with headers. | passed | 38.36 s |
| `hardware_tests/test_log_folders.py::test_file_limit_follows_capacity` | The limit is 1/32 of a small Volume: no file passes it. | passed | 35.65 s |
| `hardware_tests/test_log_folders.py::test_split_data[sd]` | data\_001.csv goes on as data\_001\_2.csv and \_3, each with its header; no row is lost, repeated or split. | passed | 51.26 s |
| `hardware_tests/test_log_folders.py::test_split_data[usb]` | data\_001.csv goes on as data\_001\_2.csv and \_3, each with its header; no row is lost, repeated or split. | passed | 63.14 s |
| `hardware_tests/test_log_folders.py::test_split_log[sd]` | log.csv just below the Volume's limit (filled up by the PC): the next lines go on in log\_2.csv, with a header, and log.csv stays below it. | passed | 44.46 s |
| `hardware_tests/test_log_folders.py::test_split_log[usb]` | log.csv just below the Volume's limit (filled up by the PC): the next lines go on in log\_2.csv, with a header, and log.csv stays below it. | passed | 59.45 s |
| `hardware_tests/test_log_folders.py::test_split_log_full_size` | As test\_split\_log at the 100 MB limit of a full-size stick (about 7 minutes; it needs no person). | skipped | 0.00 s |
| `hardware_tests/test_log_folders.py::test_cleanup_oldest_first[sd]` | Too little room at the start: the lowest-numbered folders go, only as many as needed; the rest, and everything outside them, stays as it was. | passed | 119.82 s |
| `hardware_tests/test_log_folders.py::test_cleanup_oldest_first[usb]` | Too little room at the start: the lowest-numbered folders go, only as many as needed; the rest, and everything outside them, stays as it was. | passed | 208.60 s |
| `hardware_tests/test_log_folders.py::test_cleanup_not_needed` | Room for a whole file: nothing is deleted. | passed | 103.46 s |
| `hardware_tests/test_log_folders.py::test_cleanup_on_data_and_split` | Room is also made for a new data file and for a continuation, and the current boot's folder is never deleted. | passed | 78.94 s |
| `hardware_tests/test_log_folders.py::test_cleanup_cant_reach` | Other files fill the Volume: deleting every old folder wouldn't be enough, so none is deleted, and there's one Warning. | passed | 115.10 s |
| `hardware_tests/test_log_folders.py::test_volume_full[sd]` | Really full during a run: the Volume is dropped with a Warning, and everything before that is there, whole. | passed | 75.82 s |
| `hardware_tests/test_log_folders.py::test_volume_full[usb]` | Really full during a run: the Volume is dropped with a Warning, and everything before that is there, whole. | passed | 91.95 s |
| `hardware_tests/test_navigation.py::test_page_order` | Next goes through the Application's pages, one page per Service, then Warnings, and wraps back to the first page. | passed | 15.56 s |
| `hardware_tests/test_navigation.py::test_service_page_rows` | A Service page lists its Config Parameters, then its Status Values, each with its label and value as the generic Display() formats it; secrets show as dots. CORE's page carries the About values. | passed | 17.17 s |
| `hardware_tests/test_navigation.py::test_page_values_live` | A Status Value change, and a Config Parameter set over SCPI, both show on the open page within 0.5 s, with no key press. | passed | 14.71 s |
| `hardware_tests/test_navigation.py::test_scroll_keys_only_on_long_pages` | A page that fits: Next - - Edit, and Soft Keys 2 and 3 do nothing. A long page: Next UP DOWN Edit; DOWN scrolls one row at a time and stops at the last row, UP goes back to the top, scrolling never selects, and leaving with Next and coming back starts at the top. | passed | 34.22 s |
| `hardware_tests/test_navigation.py::test_select_mode` | Edit opens the selection list (UP DOWN Edit Back): the selection is clamped at both ends and kept in view; Edit (Soft Key 3) is labelled on every Config Parameter row and opens its editor (#57), and is blank and does nothing on a Status Value row; Back returns to the page where it was. | passed | 29.82 s |
| `hardware_tests/test_navigation.py::test_application_pages` | Each Application page has Next plus its own Soft Keys 2-4; a labelled key reaches the Application, an unlabelled one does nothing. | passed | 8.03 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_app]` | With no Application pages (the Core-only firmware, or an Application that registers none), the carousel starts at the first Service page. | passed | 12.36 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_pages]` | With no Application pages (the Core-only firmware, or an Application that registers none), the carousel starts at the first Service page. | passed | 13.75 s |
| `hardware_tests/test_navigation.py::test_legend_always_visible_on_core_screens` | On Service pages, Warnings and the selection list the legend is still visible 7 s after the last press (the Application screens hide it after 5 s). | passed | 47.32 s |
| `hardware_tests/test_navigation.py::test_legend_hides_on_application_screen` | On an Application page the legend hides 5.0 s +-0.2 s after the last press (firmware time), each press restarts that time, the first press after it hides only shows it again, and the next press works normally. | passed | 28.42 s |
| `hardware_tests/test_navigation.py::test_legend_overlays_page` | Showing or hiding the legend doesn't move the page (the content keeps the whole 320 x 170), and the legend is four 80 px cells, cell n over key n. | passed | 21.60 s |
| `hardware_tests/test_navigation.py::test_hold_fires_once` | On Warnings -> Edit, Clear all shows "hold 2 s: Back". While it's held the progress rises and its cell is highlighted; at 2 s Back happens once, and the release doesn't also run Clear all. | passed | 19.07 s |
| `hardware_tests/test_navigation.py::test_warning_popup` | A new Warning pops up over the page within 0.2 s with "Warning &lt;code>", the message and the supplementary text, goes 2.0 s +-0.2 s later, and the page underneath hasn't changed. (The Test Application's page: none of its values follow the Warnings, as Core's "Active Warnings" does.) | passed | 16.37 s |
| `hardware_tests/test_navigation.py::test_warning_popups_queue` | Three Warnings raised together show one after another, 2 s each, in the order raised. | passed | 12.31 s |
| `hardware_tests/test_navigation.py::test_warning_update_no_popup` | Raising an active code again updates its row on the Warnings page but shows no new popup. | passed | 18.33 s |
| `hardware_tests/test_navigation.py::test_warnings_page_list` | The Warnings page lists the active Warnings (code, message, supplementary text, time since boot), shows "No active warnings" when there are none, offers Edit only when the list isn't empty, and scrolls when long. | passed | 15.32 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_one` | Edit -> UP DOWN -> Clear removes the selected Warning (the UART logs it, the LED goes off after the last) and keeps a valid selection; clearing the last one returns to the Warnings page. | passed | 17.37 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_all` | Clear all clears every Warning; held for 2 s it is Back instead, and clears nothing. | passed | 19.47 s |
| `hardware_tests/test_navigation.py::test_cleared_condition_reraised` | When a cleared Warning's condition is still present, its Service raises it again: it pops up again and is back in the list. | passed | 18.28 s |
| `hardware_tests/test_navigation.py::test_manual_display_looks_right` | A person checks how it looks: the startup screen, a Service page, a Warning popup and the Fatal Error screen. At each one, press Soft Key 1 if it looks right, Soft Key 4 if not. Look for: both logos, colours, legible text, legend cells above their keys, no garbage at power-on, an even backlight. | skipped | 0.00 s |
| `hardware_tests/test_navigation.py::test_manual_real_keys_navigate` | Press the real Soft Key 1 three times: three page changes. This proves the button -> GPIO -> UI path that the override skips. | skipped | 0.00 s |
| `hardware_tests/test_network.py::test_w5500_detected` | The version register reads 4, and the MAC is the EEPROM's. | passed | 1017.58 s |
| `hardware_tests/test_network.py::test_dhcp_lease` | A whole DISCOVER/OFFER/REQUEST/ACK, with our hostname, and what the GTE reports is what the server leased. | passed | 3.87 s |
| `hardware_tests/test_network.py::test_ping` | 50 pings to the leased address are all answered. | passed | 6.04 s |
| `hardware_tests/test_network.py::test_dhcp_renew` | DIAG:NETW:RENew asks the same server for the same address (no DISCOVER), and an open TCP session survives. | passed | 4.22 s |
| `hardware_tests/test_network.py::test_dhcp_renews_itself` | Renewal at T1 (half the lease), unprompted. Needs the bench's 2-minute lease. | passed | 63.71 s |
| `hardware_tests/test_network.py::test_dhcp_same_address_after_reset` | A restart asks for a lease again and gets the same address. | passed | 7.64 s |
| `hardware_tests/test_network.py::test_static_address` | A static address after a restart: no DHCP at all, and the lease is not used. | passed | 32.00 s |
| `hardware_tests/test_network.py::test_hostname` | Bad hostnames are refused; a good one reaches the DHCP server after a restart. | passed | 11.02 s |
| `hardware_tests/test_network.py::test_address_parameters_validated` | Masks, addresses and NTP servers that make no sense are refused. | passed | 15.21 s |
| `hardware_tests/test_network.py::test_defaults` | The shipping defaults (Core build), with the hostname from the MAC. NTP is then turned off again: the bench has no internet, so it would hold a Warning. | passed | 36.01 s |
| `hardware_tests/test_network.py::test_parameter_defaults` | PAR:DEF gives back the hostname made from the MAC. | passed | 15.12 s |
| `hardware_tests/test_network.py::test_link_down_up` | The PHY off (a real link drop): no address and no Warning; on again: back. | passed | 11.02 s |
| `hardware_tests/test_network.py::test_no_lease` | No DHCP server: USB SCPI works at once and stays quick, a Warning is raised, and the rest is as if disconnected. The Warning clears on a lease. | passed | 41.09 s |
| `hardware_tests/test_network.py::test_no_lease_warning_clears_when_unplugged` | The no-lease Warning clears when the link drops. | passed | 18.33 s |
| `hardware_tests/test_network.py::test_diag_locked` | The network DIAG commands need DIAG:UNLock. | passed | 4.07 s |
| `hardware_tests/test_ntp.py::test_ntp_sync` | The clock goes from 1970 to the server's time, and the Status Values say so. | passed | 4.68 s |
| `hardware_tests/test_ntp.py::test_ntp_request` | A version 4 client packet, once per sync. | passed | 7.04 s |
| `hardware_tests/test_ntp.py::test_ntp_server_delay` | Time the server spends answering isn't network delay. | passed | 5.83 s |
| `hardware_tests/test_ntp.py::test_ntp_network_delay` | 400 ms one-way can't be told from 200 ms each way: within that. | passed | 4.77 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[origin]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 7.00 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[mode]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 6.89 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[kiss]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 4.87 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[unsynchronised]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 7.90 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[zero]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 6.89 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[truncated]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 6.94 s |
| `hardware_tests/test_ntp.py::test_ntp_bad_replies[port]` | A bad reply: the clock isn't touched, the NTP Warning is raised and the rest carries on. | passed | 6.89 s |
| `hardware_tests/test_ntp.py::test_ntp_retry` | A silent server: one Warning, a retry a minute (no flood), and a sync clears the Warning once the server is back. | passed | 66.15 s |
| `hardware_tests/test_ntp.py::test_ntp_interval` | Synced every ntpUpdateInterval; a sync can also put the clock back. | passed | 64.45 s |
| `hardware_tests/test_ntp.py::test_ntp_parameters_are_live` | Turning NTP on, and changing the server, take effect at once. | passed | 5.48 s |
| `hardware_tests/test_ntp.py::test_ntp_held` | While corrections are held a sync waits; releasing applies it, allowing for the time that passed. | passed | 7.80 s |
| `hardware_tests/test_ntp.py::test_ntp_era` | 2040 is after NTP's 32-bit seconds wrap (2036). | passed | 4.48 s |
| `hardware_tests/test_ntp.py::test_tasks_unaffected_by_clock` | The clock jumping doesn't change how often tasks run, upset the watchdog, or look like idle time to the session. | passed | 13.08 s |
| `hardware_tests/test_ntp.py::test_ntp_dns` | A server given by name. | passed | 4.02 s |
| `hardware_tests/test_ntp.py::test_ntp_no_dns_server` | A name with no DNS server to ask is a failed sync, not a hang. | skipped | 4.98 s |
| `hardware_tests/test_ntp.py::test_ntp_not_tried_without_link` | Link down clears the NTP Warning and stops trying; link up syncs. | passed | 10.11 s |
| `hardware_tests/test_oss_licences.py::test_service_registered[p0004-pcb-001_v1]` | Core firmware (no Application) and the test Application both have OSS\_LICENCES. | passed | 790.18 s |
| `hardware_tests/test_oss_licences.py::test_service_registered[p0004-pcb-001_v1-test-ram]` | Core firmware (no Application) and the test Application both have OSS\_LICENCES. | passed | 19.68 s |
| `hardware_tests/test_oss_licences.py::test_firmware_and_source` | The first two rows: the firmware's version (MIT) and where its source is. | passed | 3.87 s |
| `hardware_tests/test_oss_licences.py::test_core_rows` | Every Core row, with the version of the package actually linked and its licence, in order. | passed | 3.87 s |
| `hardware_tests/test_oss_licences.py::test_every_linked_component_listed` | Every framework part and library PlatformIO builds has a row, and every row is something that's built. Checked for the Core firmware and the test Application. | passed | 3.82 s |
| `hardware_tests/test_oss_licences.py::test_licence_values` | Every value except the source URL is "&lt;licence> (&lt;links>)": each SPDX id is a known one with a link to its spdx.org page, anything else is a LicenseRef- with its own link. Where a package declares its licence, the row agrees. | passed | 3.87 s |
| `hardware_tests/test_oss_licences.py::test_application_acknowledgements` | The test Application's own library row (added through Acknowledge()) comes after Core's rows. | passed | 4.08 s |
| `hardware_tests/test_power.py::test_no_io_board` | With no IO Board, POWER's source Status Values read "not fitted", it has no voltage or current Sensors (LCD Board v1 has no INA3221), and a Source LED override is refused. | passed | 95.69 s |
| `hardware_tests/test_power.py::test_sources` | The Valid and Selected sources, the USB-PD state and contract, and the PoE state and class match the IO Expander's registers. | xfailed | 4.02 s |
| `hardware_tests/test_power.py::test_ina3221_sensors` | Each INA3221 channel in the Boards' definitions gives voltage, current and power Sensors, with power = voltage x current to within 1 %. | xfailed | 3.82 s |
| `hardware_tests/test_power.py::test_source_led_override` | DIAG:POWer:LED overrides a Source LED, which then reads back what was set; DIAG:POWer:LED:CLEar hands it back to the IO Expander. | xfailed | 3.87 s |
| `hardware_tests/test_remote.py::test_usb_session_is_remote` | Opening the CDC port starts remote operation, with one start sound; the legend is the Local one and stays up on an Application page past its 5 s hide time. Closing the port (DTR low) returns to local operation, with the stop sound. | passed | 12.02 s |
| `hardware_tests/test_remote.py::test_tcp_session_is_remote` | A TCP connection starts remote operation and its close ends it, with the same sounds. | passed | 5.68 s |
| `hardware_tests/test_remote.py::test_refused_connection_stays_local` | With USB holding the session in local operation, a refused TCP client changes nothing: still local, no sound. | passed | 4.93 s |
| `hardware_tests/test_remote.py::test_waiting_usb_starts_remote` | A USB port waiting behind TCP: TCP closing ends remote operation (stop sound), and USB's next whole line starts it again (start sound). | passed | 6.48 s |
| `hardware_tests/test_remote.py::test_syst_loc_and_rem` | SYST:LOC returns to local operation with the session kept: keys work, the legend is the page's own, and the stop sound plays. Later commands keep it local. SYST:REM goes back to remote (start sound). Each is a no-op in its own state. SYST:RWL is not implemented (-113). | passed | 6.83 s |
| `hardware_tests/test_remote.py::test_nothing_else_changes` | Going into and out of remote operation (SYST:LOC/REM and a new session) keeps \*ESE, the error queue, an active Warning, a changed Config Parameter and the page shown: there is no \*RST. | passed | 5.23 s |
| `hardware_tests/test_remote.py::test_fatal_error_unresponsive` | A Fatal Error leaves SCPI unresponsive: the TCP session gets no reply, FIN or RST, and the USB device stays enumerated but answers nothing. | passed | 15.52 s |
| `hardware_tests/test_remote.py::test_errors_keep_session` | SCPI errors and Warnings leave the session open and the Instrument in remote operation. | passed | 4.32 s |
| `hardware_tests/test_remote.py::test_remote_sounds_off` | With remoteBeep OFF, remote operation starting and stopping (SYST:LOC/REM, Local, and a session closing and opening) makes no sound. | passed | 9.19 s |
| `hardware_tests/test_remote.py::test_keys_refused` | On an Application page, a Service page and the Warnings page, every Soft Key but Local is refused silently, and the page keeps updating live (the Application page's counter is redrawn; a new Warning gets its row). | passed | 26.28 s |
| `hardware_tests/test_remote.py::test_remote_cancels[select]` | SYST:REM cancels whatever is in progress without saving: back to browsing the same page with no dialog. | passed | 7.63 s |
| `hardware_tests/test_remote.py::test_remote_cancels[editor]` | SYST:REM cancels whatever is in progress without saving: back to browsing the same page with no dialog. | passed | 17.17 s |
| `hardware_tests/test_remote.py::test_remote_cancels[refusal]` | SYST:REM cancels whatever is in progress without saving: back to browsing the same page with no dialog. | passed | 17.62 s |
| `hardware_tests/test_remote.py::test_remote_cancels[restart]` | SYST:REM cancels whatever is in progress without saving: back to browsing the same page with no dialog. | passed | 19.58 s |
| `hardware_tests/test_remote.py::test_remote_cancels[format_confirm]` | SYST:REM cancels whatever is in progress without saving: back to browsing the same page with no dialog. | passed | 17.71 s |
| `hardware_tests/test_remote.py::test_new_session_cancels` | A new session starting remote operation cancels an open editor as SYST:REM does: back to browsing the same page, nothing saved. | passed | 17.62 s |
| `hardware_tests/test_remote.py::test_key_down_across_change` | A key already down when remote operation starts or stops is ignored until released: Next held while remote operation starts does nothing on release, Local held from before a start, or across a stop and a start, doesn't count, and Next held across SYST:LOC doesn't act. Once released, a new press acts as normal. | passed | 19.90 s |
| `hardware_tests/test_remote.py::test_fatal_restart_hold_in_remote` | The Fatal Error screen's Restart hold works in remote operation (a session open, no SYST:LOC): Restart held 3 s restarts the Instrument. | passed | 27.36 s |
| `hardware_tests/test_remote.py::test_format_overlay_blocks_local` | In remote operation, a Format started over SCPI keeps its progress overlay: holding Local 3 s does nothing until the Format ends, then the legend is Local again and the hold closes the session. On the USB stick, which takes longer. Erases it. | passed | 28.61 s |
| `hardware_tests/test_remote.py::test_local_usb` | Holding Local shows its progress, and 2 s does nothing. 3 s closes the USB session: logged as INFO "Session released: USB (Local)", no Warning, local operation, the stop sound. The port, still open, is then ignored, even after a TCP session comes and goes, until DTR goes low then high. | passed | 13.72 s |
| `hardware_tests/test_remote.py::test_local_tcp` | Local closes a TCP session's connection, logged as "Session released: TCP (Local)"; a client may connect again at once, which starts remote operation. | passed | 8.13 s |
| `hardware_tests/test_remote.py::test_local_ignores_waiting_usb` | A USB port waiting behind TCP's session when Local is held is ignored too, until DTR goes low then high; a new TCP client takes the session meanwhile. | passed | 10.61 s |
| `hardware_tests/test_remote.py::test_local_lets_command_finish` | Local held while a command runs: the command finishes (all of its line), the rest of the input is dropped, and the session closes. | passed | 9.31 s |
| `hardware_tests/test_scpi_application.py::test_application_commands` | TEST:A and TEST:B share one handler with different contexts; each reads back its own value. | passed | 47.93 s |
| `hardware_tests/test_scpi_application.py::test_numeric_suffix` | TEST:CHANnel2:VAL reaches the handler as channel 2; no suffix is channel 1; CHAN9 is out of range (-114). | passed | 4.37 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_table_full-SCPI command table full: TFULl:N[A-Z]+]` | Registering past the table's limit, a pair whose 32-bit hashes collide, or a keyword that another keyword's short or long form would also match (the parser keeps one table of keywords for every command, issue #68), is a Fatal Error at boot naming the header (open question 10). | passed | 1.86 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_collision-SCPI command hash collision or duplicate: TCOLAlpha:]` | Registering past the table's limit, a pair whose 32-bit hashes collide, or a keyword that another keyword's short or long form would also match (the parser keeps one table of keywords for every command, issue #68), is a Fatal Error at boot naming the header (open question 10). | passed | 1.81 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_short_form-SCPI keywords share a short form: TSHOrtB]` | Registering past the table's limit, a pair whose 32-bit hashes collide, or a keyword that another keyword's short or long form would also match (the parser keeps one table of keywords for every command, issue #68), is a Fatal Error at boot naming the header (open question 10). | passed | 1.81 s |
| `hardware_tests/test_scpi_common.py::test_idn` | Core: M0WUT,GTE Core,&lt;UID>,&lt;Core version>. Test Application: its own name and version. The UID is the one read over SWD (and the USB serial). | passed | 54.66 s |
| `hardware_tests/test_scpi_common.py::test_rst` | \*RST calls the Application's reset hook, and leaves Config Parameters, the error queue and the status enables alone. | passed | 3.98 s |
| `hardware_tests/test_scpi_common.py::test_cls` | \*CLS clears the error queue and the ESR, QUES and OPER event registers; the enables are kept. | passed | 4.02 s |
| `hardware_tests/test_scpi_common.py::test_esr_ese` | The worked examples: after an unknown command \*ESR? gives 32, then 0. Execution errors set bit 4, device-specific errors (-350) bit 3. | passed | 3.82 s |
| `hardware_tests/test_scpi_common.py::test_stb_sre` | \*STB? is 4 while the queue holds errors (the worked example); \*ESE 32 sets bit 5; \*SRE 32 then sets bit 6 (MSS); \*SRE 256 gives -222. | passed | 3.82 s |
| `hardware_tests/test_scpi_common.py::test_opc_wai` | \*OPC? gives 1; \*OPC sets ESR bit 0; \*WAI is accepted. | passed | 3.82 s |
| `hardware_tests/test_scpi_common.py::test_tst` | \*TST? gives 0 (no self-test designed yet). | passed | 3.82 s |
| `hardware_tests/test_scpi_common.py::test_pyvisa_asrl` | PyVISA (pyvisa-py) opens the CDC port as an ASRL resource and gets \*IDN?, with LF terminations both ways (issue #6). | passed | 3.82 s |
| `hardware_tests/test_scpi_diag.py::test_diag_locked` | Before DIAG:UNL every DIAG command gives -203 and does nothing; a wrong key gives -224 and doesn't unlock; after SYST:REB it is locked again. | passed | 11.06 s |
| `hardware_tests/test_scpi_diag.py::test_diag_warning` | DIAG:WARN raises the CORE test Warning (UART and queue); DIAG:WARN:CLE clears it. | passed | 4.06 s |
| `hardware_tests/test_scpi_diag.py::test_diag_fatal` | DIAG:FAT stops the device with Fatal Error 107 from CORE (on the UART), USB stops answering, and an SWD reset recovers. | passed | 14.09 s |
| `hardware_tests/test_scpi_diag.py::test_diag_stacks` | DIAG:MEM:STAC? lists every task with the stack words it has never used (issue #77); every Core task is there, with at least 64 words to spare. | passed | 3.83 s |
| `hardware_tests/test_scpi_diag.py::test_diag_log_measurements` | DIAG:LOG:RING? gives each ring reader's most held and its ring's size; DIAG:LOG:STAL? each Volume writer's longest gap between steps; DIAG:LOG:RES starts both again (issue #77). | passed | 3.87 s |
| `hardware_tests/test_scpi_diag.py::test_diag_hang_watchdog` | Core firmware (the reset record needs the EEPROM, not DEBUG\_EEPROM): DIAG:HANG stops the SCPI task checking in; the watchdog resets the board, and the first SYST:ERR? afterwards names the Service. | passed | 40.75 s |
| `hardware_tests/test_scpi_docs.py::test_every_command_documented` | Core firmware: the registered headers match Core's @scpi blocks, both ways. | passed | 30.89 s |
| `hardware_tests/test_scpi_docs.py::test_application_commands_documented` | Test Application: registered = Core's blocks + the Application's blocks. | passed | 14.91 s |
| `hardware_tests/test_scpi_docs.py::test_example_shape` | Every example is "command &#124; explanation", or "query &#124; response &#124; explanation" for a query, as the SCPI manual generator insists (no board needed). | passed | 0.01 s |
| `hardware_tests/test_scpi_docs.py::test_errors_shape` | Every errors: line is a comma-separated list of error codes and nothing else, as the SCPI manual generator insists: the code alone defines the error. Say when it happens in details: (no board needed). | passed | 0.01 s |
| `hardware_tests/test_scpi_docs.py::test_worked_examples_accepted` | Every example in Core's blocks runs without a command (-1xx) error. Values aren't compared: they describe another Instrument. | passed | 30.93 s |
| `hardware_tests/test_scpi_gte.py::test_service_catalog` | Exactly the registered Services, quoted, upper case, in ServiceId order. | passed | 14.81 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_catalog` | The worked example (CORE has "logLevel" and "powerOnCount"), the test Application's full list, and -224 for an unknown Service. | passed | 4.38 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_read` | One of each type, MIN/MAX/DEF, and the worked example (CORE logLevel INFO). | passed | 3.87 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_set` | A valid set applies at once (side effect on the UART); enum names in any case; booleans ON/OFF/1/0; MIN/MAX/DEF as values; an IP address. | passed | 4.02 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-105--222-Out of range 0 to 100]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.92 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-12--224-Must be a multiple of 5 from 0]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.82 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[gain-9.0--221-Gain above 8 dB needs Enabled OFF]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.87 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-abc--104-None]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.82 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-"20"--104-None]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.82 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-GTE2--104-None]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.88 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-"xxxxxxxxxxxxxxxxx"--222-None]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.82 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-BOGUS--224-None]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.82 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-MIN--224-None]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 3.88 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[nope-1--224-None]` | Each failure adds the agreed error (open question 7), with the reason where one is given, and changes nothing. | passed | 4.08 s |
| `hardware_tests/test_scpi_gte.py::test_unknown_service` | Setting a parameter of an unknown Service gives -224, naming that Service. | passed | 3.77 s |
| `hardware_tests/test_scpi_gte.py::test_secret_parameter` | A secret can be written but not read (-221), and its value never appears in a response or on the UART. | passed | 4.43 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_defaults` | PAR:DEF restores every parameter of one Service, including its Log level; other Services keep theirs. | passed | 4.07 s |
| `hardware_tests/test_scpi_gte.py::test_restart_required` | RES:REQ? is 0, and 1 after a change to a Reset-mode parameter, which is saved but not applied live (no side effect). | passed | 3.87 s |
| `hardware_tests/test_scpi_gte.py::test_status_values` | STAT:CAT? and the exact values (integer bytes, float, 1/0, quoted text); an unknown id gives -224. | passed | 4.53 s |
| `hardware_tests/test_scpi_gte.py::test_labels_per_service[STAT]` | SYST:GTE:&lt;service>:STAT:LAB? and :PAR:LAB? list that Service's labels, one per id in CATalog?'s order, by short and long keyword ("" when it has none). | passed | 4.02 s |
| `hardware_tests/test_scpi_gte.py::test_labels_per_service[PAR]` | SYST:GTE:&lt;service>:STAT:LAB? and :PAR:LAB? list that Service's labels, one per id in CATalog?'s order, by short and long keyword ("" when it has none). | passed | 4.02 s |
| `hardware_tests/test_scpi_gte.py::test_labels_all[STAT]` | SYST:GTE:STAT:LAB? and :PAR:LAB? list every Service's labels, in SYST:GTE:CAT?'s order. | passed | 4.07 s |
| `hardware_tests/test_scpi_gte.py::test_labels_all[PAR]` | SYST:GTE:STAT:LAB? and :PAR:LAB? list every Service's labels, in SYST:GTE:CAT?'s order. | passed | 4.08 s |
| `hardware_tests/test_scpi_gte.py::test_label_errors` | A Service the Instrument doesn't have gives -113; a parameter gives -108. | passed | 4.98 s |
| `hardware_tests/test_scpi_gte.py::test_log_level_over_scpi` | The worked example: CORE's Log level to DEBUG makes its debug lines appear on the UART at once. | passed | 5.83 s |
| `hardware_tests/test_scpi_parser.py::test_long_short_case` | Long and short forms, any case, and the optional NEXT, are one command. | passed | 4.02 s |
| `hardware_tests/test_scpi_parser.py::test_compound_commands` | Responses from one line are joined by ';'; headers chain absolutely after ':' and relatively without it (SCPI-99 6.2.4). | passed | 3.82 s |
| `hardware_tests/test_scpi_parser.py::test_quoted_strings` | A comma inside a quoted parameter stays in it; a doubled quote is one quote. (Shown through a test Warning's text: a text Config Parameter takes neither character, issue #51.) | passed | 3.83 s |
| `hardware_tests/test_scpi_parser.py::test_terminators` | LF and CRLF both work, empty lines are ignored, and every response ends with exactly one LF. | passed | 4.12 s |
| `hardware_tests/test_scpi_parser.py::test_pipelined_lines` | Several commands in one USB write all run, in order. | passed | 3.82 s |
| `hardware_tests/test_scpi_parser.py::test_split_line` | A command split across writes 500 ms apart still runs as one line. | passed | 5.33 s |
| `hardware_tests/test_scpi_parser.py::test_undefined_header` | An unknown command or query adds -113, gives no reply, and the next command works. | passed | 4.42 s |
| `hardware_tests/test_scpi_parser.py::test_overlong_line` | A line past the 255-character buffer gives one -363, none of it runs, and the next line works. | passed | 3.87 s |
| `hardware_tests/test_scpi_session.py::test_needs_dtr` | With DTR low a set isn't applied and a query gets no reply; raising DTR opens the session. | passed | 4.98 s |
| `hardware_tests/test_scpi_session.py::test_release_and_reopen` | Closing the port (DTR drops) releases the session; reopening works without a reset, and the error queue is kept. | passed | 4.07 s |
| `hardware_tests/test_scpi_session.py::test_tcp_refused_while_usb_open` | A TCP client is closed unanswered, with one Warning, while USB has it. | passed | 4.02 s |
| `hardware_tests/test_scpi_session.py::test_usb_refused_while_tcp_open` | USB gets no reply and nothing runs, with one Warning, while TCP has it. | passed | 6.14 s |
| `hardware_tests/test_scpi_session.py::test_second_tcp_client_refused` | A second TCP client is refused while the first has the session. | passed | 4.12 s |
| `hardware_tests/test_scpi_session.py::test_refused_attempts_dont_overflow` | 20 refusals are one active Warning (more than 8 active is a Fatal Error). | passed | 8.10 s |
| `hardware_tests/test_scpi_session.py::test_tcp_release[close]` | A TCP client closing (FIN or RST) frees the session for USB, with no Warning. | passed | 4.07 s |
| `hardware_tests/test_scpi_session.py::test_tcp_release[reset]` | A TCP client closing (FIN or RST) frees the session for USB, with no Warning. | passed | 4.18 s |
| `hardware_tests/test_scpi_session.py::test_dtr_release` | Closing the CDC port frees the session for TCP, with no Warning. | passed | 3.87 s |
| `hardware_tests/test_scpi_session.py::test_link_down_release` | The link dropping frees a TCP session. | passed | 4.38 s |
| `hardware_tests/test_scpi_session.py::test_idle_session_kept` | A session is never released for being idle (#68): an idle USB session, then an idle TCP session, each still answers after 70 s with nothing sent. There is no idle time to set, and the boot log no longer mentions one. | passed | 144.08 s |
| `hardware_tests/test_scpi_session.py::test_waiting_usb_claims_after_release` | USB, turned away, is answered once TCP closes, without reopening the port. | passed | 5.78 s |
| `hardware_tests/test_scpi_session.py::test_state_across_sessions` | Half a line from a closed session is dropped; the error queue is kept, and DIAG stays unlocked until a restart. | passed | 7.23 s |
| `hardware_tests/test_scpi_session.py::test_split_usb_line_never_runs_in_part` | A USB command begun while TCP has the session, and finished after TCP closes, is dropped whole; the next whole line takes the session. | passed | 5.99 s |
| `hardware_tests/test_scpi_system.py::test_syst_vers` | SYST:VERS? gives the SCPI version the firmware follows, 1999.0. | passed | 4.02 s |
| `hardware_tests/test_scpi_system.py::test_error_queue` | Oldest first; SYST:ERR:COUN? counts; empty gives 0,"No error". | passed | 3.77 s |
| `hardware_tests/test_scpi_system.py::test_error_queue_overflow` | Past 16 entries the newest becomes -350 and the oldest are kept. | passed | 3.92 s |
| `hardware_tests/test_scpi_system.py::test_warning_in_error_queue` | A raised Warning is queued as &lt;code>,"&lt;message>: &lt;supplementary>". | passed | 4.08 s |
| `hardware_tests/test_scpi_system.py::test_ques_warning_bit` | QUES bit 9: COND? 512 while a Warning is active and 0 once cleared; EVEN? latches and clears on read; STAT:QUES:ENAB 512 sets STB bit 3. | passed | 3.83 s |
| `hardware_tests/test_scpi_system.py::test_oper_register` | An Application OPERation bit (9): COND?, EVEN? (cleared by reading) and ENAB routing it to STB bit 7. | passed | 3.82 s |
| `hardware_tests/test_scpi_system.py::test_enable_queries` | The enable registers read back; masks above 65535 give -222. | passed | 3.83 s |
| `hardware_tests/test_scpi_system.py::test_stat_pres` | STAT:PRES returns both enable registers to 0. | passed | 3.82 s |
| `hardware_tests/test_scpi_system.py::test_syst_reboot` | Real EEPROM: SYST:REB restarts (reset reason software), USB comes back, the pending Reset-mode change is applied and nothing is waiting any more. | passed | 22.06 s |
| `hardware_tests/test_scpi_system.py::test_factory_reset` | Real EEPROM: SYST:SEC:IMM restores every Service's defaults (Log levels too) after a restart; the MAC is unchanged. | passed | 13.60 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_idn` | \*IDN? over TCP is the same as over USB. | passed | 15.11 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_line_reader` | LF and CRLF, empty lines, several lines in one segment, and a line split across segments; every reply ends with exactly one LF. | passed | 4.89 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_overlong_line` | An overlong line gives -363 and none of it runs. | passed | 4.03 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_long_reply` | Over the W5500's 2 KiB socket buffer, read quickly and then slowly. | passed | 7.00 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_soak` | 2,000 back-to-back queries, all correct. | passed | 8.08 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_half_close` | A client that sends and shuts its side (nc -N) still gets its replies. | passed | 3.92 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_reconnect` | 50 connections, each straight after the last closes: no socket leaks, and none refused. | passed | 5.78 s |
| `hardware_tests/test_scpi_tcp.py::test_pyvisa_socket` | PyVISA opens the port as a TCPIP SOCKET resource. | passed | 3.97 s |
| `hardware_tests/test_scpi_tcp.py::test_tcp_reboot` | SYST:REB over TCP: the connection closes, and TCP works after the restart. | passed | 6.89 s |
| `hardware_tests/test_storage.py::test_detected[sd]` | The Volume is GTE's, and its size and use agree with what Linux reports through PC Access; the boot log says what it is. | passed | 27.32 s |
| `hardware_tests/test_storage.py::test_detected[usb]` | The Volume is GTE's, and its size and use agree with what Linux reports through PC Access; the boot log says what it is. | passed | 51.91 s |
| `hardware_tests/test_storage.py::test_bytes_used_follows_writes[sd]` | A 1 MiB file raises bytes used by 1 MiB (to the cluster) and removing it puts it back. SCPI gives the exact number; the LCD shows it for people. | passed | 12.36 s |
| `hardware_tests/test_storage.py::test_bytes_used_follows_writes[usb]` | A 1 MiB file raises bytes used by 1 MiB (to the cluster) and removing it puts it back. SCPI gives the exact number; the LCD shows it for people. | passed | 12.01 s |
| `hardware_tests/test_storage.py::test_file_api[sd]` | Create, append, read back and list 4 MiB through the test Application: the content is right, a second create is refused, and no Service is held up. | passed | 13.83 s |
| `hardware_tests/test_storage.py::test_file_api[usb]` | Create, append, read back and list 4 MiB through the test Application: the content is right, a second create is refused, and no Service is held up. | passed | 17.29 s |
| `hardware_tests/test_storage.py::test_files_seen_by_pc[sd]` | A file the firmware wrote has the right content on Linux, and one Linux wrote has the right content in the firmware. | passed | 22.31 s |
| `hardware_tests/test_storage.py::test_files_seen_by_pc[usb]` | A file the firmware wrote has the right content on Linux, and one Linux wrote has the right content in the firmware. | passed | 27.25 s |
| `hardware_tests/test_storage.py::test_both_volumes_at_once` | Both Volumes written at the same time: both right, no missed check-in, every task's stack and the heap still with room to spare (issue #77). | passed | 21.37 s |
| `hardware_tests/test_storage.py::test_heap_lowest_follows_storage_jobs` | CORE's lowest free heap (issue #77) starts again at DIAG:MEM:RES, takes in most of what two storage jobs borrow at once (a stack and a buffer each, about 28 KiB), and never rises. | passed | 11.16 s |
| `hardware_tests/test_storage.py::test_file_api_refused[sd]` | Bad and over-long names, missing files, too many open files, PC Access and an absent Volume each give their own error; nothing is left half-open. | passed | 15.45 s |
| `hardware_tests/test_storage.py::test_file_api_refused[usb]` | Bad and over-long names, missing files, too many open files, PC Access and an absent Volume each give their own error; nothing is left half-open. | passed | 18.66 s |
| `hardware_tests/test_storage.py::test_longest_name` | A 200-character name works. (A name over FAT's 255 can't be sent: SCPI lines end at 255 characters.) | passed | 4.87 s |
| `hardware_tests/test_storage.py::test_long_and_unicode_names[sd]` | A long name and a non-ASCII one that Linux made list and read correctly. | passed | 15.35 s |
| `hardware_tests/test_storage.py::test_long_and_unicode_names[usb]` | A long name and a non-ASCII one that Linux made list and read correctly. | passed | 17.46 s |
| `hardware_tests/test_storage.py::test_removed_and_inserted[sd]` | Removed: Absent, 0 bytes, an open file's next write fails cleanly. Put back: usable without a restart. No Warning either way. The stick really disconnects (VBUS off); 10 times. | passed | 12.93 s |
| `hardware_tests/test_storage.py::test_removed_and_inserted[usb]` | Removed: Absent, 0 bytes, an open file's next write fails cleanly. Put back: usable without a restart. No Warning either way. The stick really disconnects (VBUS off); 10 times. | passed | 23.56 s |
| `hardware_tests/test_storage.py::test_removal_during_write[sd]` | Removed in the middle of a write: the writer gets one error, SCPI goes on answering, no Fatal Error or watchdog reset, and the Volume comes back. | passed | 9.81 s |
| `hardware_tests/test_storage.py::test_removal_during_write[usb]` | Removed in the middle of a write: the writer gets one error, SCPI goes on answering, no Fatal Error or watchdog reset, and the Volume comes back. | passed | 12.23 s |
| `hardware_tests/test_storage.py::test_vbus_fault` | The power switch's fault output (forced low over SWD) raises Warning 1001, again if it's cleared with the fault still there. Cutting VBUS ends it; with VBUS back on it returns, and releasing the pin clears it. | passed | 16.12 s |
| `hardware_tests/test_storage.py::test_boot_without_media` | Started with neither medium: both Absent, no Warning, and SCPI works as usual; fitted afterwards, both are GTE's. | passed | 8.34 s |
| `hardware_tests/test_storage.py::test_unusable_volume[sd]` | A Volume with no filesystem is unusable, with one Warning; PC Access still works, and Format makes it usable and clears the Warning. Erases the medium. | passed | 27.14 s |
| `hardware_tests/test_storage.py::test_unusable_volume[usb]` | A Volume with no filesystem is unusable, with one Warning; PC Access still works, and Format makes it usable and clears the Warning. Erases the medium. | passed | 36.15 s |
| `hardware_tests/test_storage.py::test_full[sd]` | A full Volume: "Volume full", the file keeps what fitted, and it can be removed. Erases the medium (a small filesystem is put on it, then it's formatted). | passed | 41.53 s |
| `hardware_tests/test_storage.py::test_full[usb]` | A full Volume: "Volume full", the file keeps what fitted, and it can be removed. Erases the medium (a small filesystem is put on it, then it's formatted). | passed | 88.12 s |
| `hardware_tests/test_storage.py::test_restart_keeps_files[sd]` | SYST:REB with a file open: what was written is there after the restart. | passed | 29.49 s |
| `hardware_tests/test_storage.py::test_restart_keeps_files[usb]` | SYST:REB with a file open: what was written is there after the restart. | passed | 14.64 s |
| `hardware_tests/test_storage_format.py::test_format[sd]` | All files gone, GTE mounts it, Linux mounts it and finds nothing wrong. | passed | 19.47 s |
| `hardware_tests/test_storage_format.py::test_format[usb]` | All files gone, GTE mounts it, Linux mounts it and finds nothing wrong. | passed | 42.79 s |
| `hardware_tests/test_storage_format.py::test_format_progress[sd]` | Progress never goes down, moves through at least 5 values and ends at 100. | passed | 5.62 s |
| `hardware_tests/test_storage_format.py::test_format_progress[usb]` | Progress never goes down, moves through at least 5 values and ends at 100. | passed | 12.87 s |
| `hardware_tests/test_storage_format.py::test_format_needs_confirmation[sd]` | Without "ERASE" nothing is written: -109, -224 or -104. | passed | 7.03 s |
| `hardware_tests/test_storage_format.py::test_format_needs_confirmation[usb]` | Without "ERASE" nothing is written: -109, -224 or -104. | passed | 7.79 s |
| `hardware_tests/test_storage_format.py::test_format_refused[sd]` | Refused (-221) with PC Access on, with the Volume absent, and while one is already running; nothing else changes. | passed | 13.74 s |
| `hardware_tests/test_storage_format.py::test_format_refused[usb]` | Refused (-221) with PC Access on, with the Volume absent, and while one is already running; nothing else changes. | passed | 24.41 s |
| `hardware_tests/test_storage_format.py::test_pc_access_refused_during_format[sd]` | PC Access on is refused, with a message, while a Format runs; works after. | passed | 15.40 s |
| `hardware_tests/test_storage_format.py::test_pc_access_refused_during_format[usb]` | PC Access on is refused, with a message, while a Format runs; works after. | passed | 24.11 s |
| `hardware_tests/test_storage_format.py::test_format_overlay` | Started over SCPI, the LCD shows a progress overlay that agrees with SCPI; no key closes it or changes the page, the legend is blank, and it goes when the Format ends, with the same page underneath. On the USB stick, which takes longer. | passed | 15.27 s |
| `hardware_tests/test_storage_format.py::test_format_refused_on_lcd` | Yes held after PC Access has come on: refused, and the message stays until OK. | passed | 27.11 s |
| `hardware_tests/test_storage_format.py::test_format_from_lcd` | Storage page, Edit, Format SD card: asks first. No, and a 1 s hold of Yes, do nothing; holding Yes 3 s formats, with progress, and back to the list. | passed | 25.54 s |
| `hardware_tests/test_storage_format.py::test_format_offered_only_while_gte_owns` | The Format row isn't there while PC Access is on. | passed | 12.56 s |
| `hardware_tests/test_storage_format.py::test_storage_page[sd]` | The Storage page has rows for the Volume, and they follow it. | passed | 10.50 s |
| `hardware_tests/test_storage_format.py::test_storage_page[usb]` | The Storage page has rows for the Volume, and they follow it. | passed | 11.25 s |
| `hardware_tests/test_storage_format.py::test_format_medium_removed[sd]` | Removed part-way: a Warning, the overlay closes and the Volume is absent. Put back it is there again (perhaps unusable), and another Format works. | passed | 6.43 s |
| `hardware_tests/test_storage_format.py::test_format_medium_removed[usb]` | Removed part-way: a Warning, the overlay closes and the Volume is absent. Put back it is there again (perhaps unusable), and another Format works. | passed | 15.30 s |
| `hardware_tests/test_storage_pc.py::test_descriptors` | Two removable drives with their own names, drive 0 the SD card and drive 1 the USB stick, whether the Volume is GTE's, the PC's or absent. | passed | 19.58 s |
| `hardware_tests/test_storage_pc.py::test_no_medium_by_default[sd]` | GTE owns the Volume after a restart: the drive is there with no medium. | passed | 4.87 s |
| `hardware_tests/test_storage_pc.py::test_no_medium_by_default[usb]` | GTE owns the Volume after a restart: the drive is there with no medium. | passed | 4.88 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_on[sd]` | PC Access on: the drive has its medium within 5 s and is writable, the other drive stays empty, and the firmware refuses to touch the files. | passed | 17.76 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_on[usb]` | PC Access on: the drive has its medium within 5 s and is writable, the other drive stays empty, and the firmware refuses to touch the files. | passed | 21.14 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_off[sd]` | PC Access off: no medium again, GTE mounts it no sooner than 2 s after the PC's last write, and the PC's files are there. | passed | 16.61 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_off[usb]` | PC Access off: no medium again, GTE mounts it no sooner than 2 s after the PC's last write, and the PC's files are there. | passed | 18.67 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_off_waits_for_writes[sd]` | Switched off while the PC is still writing: GTE waits for it, everything the PC had written is there, and Linux finds nothing wrong with the filesystem. | passed | 44.93 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_off_waits_for_writes[usb]` | Switched off while the PC is still writing: GTE waits for it, everything the PC had written is there, and Linux finds nothing wrong with the filesystem. | passed | 79.98 s |
| `hardware_tests/test_storage_pc.py::test_release_has_a_limit[sd]` | A PC that never stops writing loses the drive 30 s after PC Access goes off. | passed | 42.90 s |
| `hardware_tests/test_storage_pc.py::test_release_has_a_limit[usb]` | A PC that never stops writing loses the drive 30 s after PC Access goes off. | passed | 44.56 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_back_on_while_releasing[sd]` | PC Access off then straight on again: the PC keeps its medium. | passed | 21.13 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_back_on_while_releasing[usb]` | PC Access off then straight on again: the PC keeps its medium. | passed | 24.11 s |
| `hardware_tests/test_storage_pc.py::test_medium_changed_seen[sd]` | PC Access off, the firmware changes a file, PC Access on: Linux reads the new content rather than its cache. 5 times. | passed | 57.39 s |
| `hardware_tests/test_storage_pc.py::test_medium_changed_seen[usb]` | PC Access off, the firmware changes a file, PC Access on: Linux reads the new content rather than its cache. 5 times. | passed | 67.82 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_resets_at_start` | Real EEPROM: PC Access saved on is off again after SYST:REB and after an SWD reset. | passed | 27.38 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_survives_removal[sd]` | On, then the medium is taken out and put back: still on, and the PC gets it. | passed | 31.07 s |
| `hardware_tests/test_storage_pc.py::test_pc_access_survives_removal[usb]` | On, then the medium is taken out and put back: still on, and the PC gets it. | passed | 22.29 s |
| `hardware_tests/test_storage_pc.py::test_pc_eject[sd]` | Ejected on the PC: no medium, PC Access stays on and GTE doesn't take it. Switching PC Access off then gives it to GTE at once; on again, the PC has it. | passed | 19.62 s |
| `hardware_tests/test_storage_pc.py::test_pc_eject[usb]` | Ejected on the PC: no medium, PC Access stays on and GTE doesn't take it. Switching PC Access off then gives it to GTE at once; on again, the PC has it. | passed | 21.84 s |
| `hardware_tests/test_storage_pc.py::test_bytes_used_while_pc_owns[sd]` | Bytes used follows a file the PC wrote within 70 s, and looking writes nothing (the drive's first 4 MiB, which hold the FATs' start, don't change). | passed | 78.05 s |
| `hardware_tests/test_storage_pc.py::test_bytes_used_while_pc_owns[usb]` | Bytes used follows a file the PC wrote within 70 s, and looking writes nothing (the drive's first 4 MiB, which hold the FATs' start, don't change). | passed | 79.65 s |
| `hardware_tests/test_storage_pc.py::test_pc_writes[sd]` | 16 MiB of random data written on the PC, remounted and read back; the firmware then reads the same. | passed | 82.78 s |
| `hardware_tests/test_storage_pc.py::test_pc_writes[usb]` | 16 MiB of random data written on the PC, remounted and read back; the firmware then reads the same. | passed | 111.45 s |
| `hardware_tests/test_storage_pc.py::test_throughput_write[sd]` | At least 400 KiB/s written to the Volume from the PC, with fsync. | passed | 30.41 s |
| `hardware_tests/test_storage_pc.py::test_throughput_write[usb]` | At least 400 KiB/s written to the Volume from the PC, with fsync. | passed | 37.05 s |
| `hardware_tests/test_storage_pc.py::test_throughput_read[sd]` | At least 500 KiB/s read from the SD card, 450 KiB/s from the stick. | passed | 36.27 s |
| `hardware_tests/test_storage_pc.py::test_throughput_read[usb]` | At least 500 KiB/s read from the SD card, 450 KiB/s from the stick. | passed | 47.07 s |
| `hardware_tests/test_storage_pc.py::test_both_drives_at_once` | Both drives read and written for 60 s: no errors, no missed check-in. | passed | 99.12 s |
| `hardware_tests/test_storage_pc.py::test_pc_connected_status` | pcConnected is 1 while the PC has the device configured and 0 once it deconfigures it, read over TCP. | passed | 4.38 s |
| `hardware_tests/test_storage_pc.py::test_restart_during_transfer[sd]` | SYST:REB while the PC is writing: the PC gets an error, the board comes back, and Linux can check the Volume and write to it again. | passed | 36.84 s |
| `hardware_tests/test_storage_pc.py::test_restart_during_transfer[usb]` | SYST:REB while the PC is writing: the PC gets an error, the board comes back, and Linux can check the Volume and write to it again. | passed | 57.28 s |
| `hardware_tests/test_storage_pc.py::test_read_past_the_end[sd]` | A read past the end of the medium fails, without a Warning or losing the medium; the last block reads. | passed | 9.76 s |
| `hardware_tests/test_storage_pc.py::test_read_past_the_end[usb]` | A read past the end of the medium fails, without a Warning or losing the medium; the last block reads. | passed | 10.81 s |
| `hardware_tests/test_storage_pc.py::test_real_removal[sd]` | Pull the real SD card or USB stick, then refit it: Absent, then GTE, and no Warning. | skipped | 0.00 s |
| `hardware_tests/test_storage_pc.py::test_real_removal[usb]` | Pull the real SD card or USB stick, then refit it: Absent, then GTE, and no Warning. | skipped | 0.00 s |
| `hardware_tests/test_thermal.py::test_tmp102_sensor` | THERMAL has a Status Value for the LCD Board's TMP102, in °C, within 0.5 °C of a direct read of the chip, and plausible for a bench (10 to 50 °C). | passed | 766.59 s |
| `hardware_tests/test_thermal.py::test_threshold_parameters` | The TMP102's warning and critical temperatures default to LCD Board v1's 50 and 60 °C, with a 5 °C hysteresis and °C as the unit. A warning temperature at or above the critical one, or a critical one at or below the warning one, is refused and changes nothing. | passed | 3.87 s |
| `hardware_tests/test_thermal.py::test_warning_temperature` | A Sensor above its warning temperature raises Warning 601, which gives the Sensor and its reading. 2 °C below the warning temperature it stays raised (the 5 °C hysteresis); 6 °C below, it clears. | passed | 9.46 s |
| `hardware_tests/test_thermal.py::test_fake_refused` | DIAG:THERmal:FAKE refuses a Sensor that doesn't exist and a temperature a TMP102 can't read. | passed | 3.87 s |
| `hardware_tests/test_thermal.py::test_critical_temperature` | A Sensor above its critical temperature stops the device with Fatal Error 602, giving the Sensor, its reading and the critical temperature on the LCD and the UART. | passed | 10.48 s |
| `hardware_tests/test_thermal.py::test_critical_restart_allowed` | With the default thresholds the real TMP102 is below the 50 °C warning temperature, so the restart is allowed even though THERMAL saw 65 °C (a fake): the cell reads "Restart" and a 3 s hold restarts, recording Fatal Error 602. | passed | 29.01 s |
| `hardware_tests/test_thermal.py::test_critical_restart_blocked` | With the warning temperature below room temperature (5 °C), the restart is blocked: the cell reads "Blocked", the reason is the real TMP102's reading (within 1 °C of the reading just before) against the warning temperature, and a 4 s hold doesn't restart. The config is in RAM, so the next reset restores it. | passed | 27.84 s |
| `hardware_tests/test_thermal.py::test_temperature_unit` | In FAHRENHEIT the readings, thresholds, hysteresis and Warning text are all in °F, on SCPI and on the LCD, and thresholds are entered in °F. Temperatures are kept in °C: one entered in °F reads back in °C once the unit is CELSIUS again. | passed | 9.14 s |
| `hardware_tests/test_thermal.py::test_no_fans_without_io_board` | With no IO Board there are no fans: THERMAL reports 0, with no fan Status Values or curve parameters, and the test Application's optional fan mapping applies without an error. | passed | 3.92 s |
| `hardware_tests/test_thermal.py::test_fan_mapping_fatal[fans_required-603-Required fan not detected: fan 1]` | The Application's fan mapping, applied in its first tick, is a Fatal Error if it requires a fan that wasn't detected (here, none is fitted) or names a Sensor that isn't present. | passed | 1.81 s |
| `hardware_tests/test_thermal.py::test_fan_mapping_fatal[mapped_sensor_missing-604-Fan mapped to a Sensor that isn't present: fan 1: noSuchSensor]` | The Application's fan mapping, applied in its first tick, is a Fatal Error if it requires a fan that wasn't detected (here, none is fitted) or names a Sensor that isn't present. | passed | 1.86 s |
| `hardware_tests/test_thermal.py::test_fan_detection` | Every fan in the IO Board model's definition is detected and turning. | xfailed | 4.01 s |
| `hardware_tests/test_thermal.py::test_fan_curve` | Fan 1 follows the LCD Board's TMP102 along its default curve (25 °C 20 %, 32 °C 35 %, 39 °C 55 %, 46 °C 80 %, 50 °C 100 %): clamped below the first point, linear between points. With a 10 s filter, a step reaches about 63 % of the way in 10 s. | xfailed | 4.02 s |
| `hardware_tests/test_thermal.py::test_curve_ascending` | A curve temperature that would put the points out of ascending order is refused, and changes nothing. | xfailed | 3.82 s |
| `hardware_tests/test_thermal.py::test_warning_fans_full` | Above the warning temperature every fan goes to 100 % at once, bypassing even a long filter. | xfailed | 3.87 s |
| `hardware_tests/test_thermal.py::test_critical_fans_full` | Before the critical temperature's Fatal Error, every fan is set to 100 % and read back, as the UART shows (SCPI is gone by then). | xfailed | 4.77 s |
| `hardware_tests/test_thermal.py::test_watchdog_kept` | THERMAL writes the IO Expander every second, so after 15 s its watchdog (10 s) has not expired: INT\_STATUS bit 7 is clear. | xfailed | 3.92 s |
| `hardware_tests/test_usb_device.py::test_enumerates_core` | Core firmware: CAFE:4004, M0WUT, "GTE Core", serial = the UID read over SWD, bcdDevice = Core version, one CDC ACM and one MSC interface; within the timeout of a reset. | passed | 182.31 s |
| `hardware_tests/test_usb_device.py::test_enumerates_application` | The test Application: Product = its Instrument name; the rest as for Core. | passed | 19.47 s |
| `hardware_tests/test_usb_device.py::test_reenumerates_after_reset` | Three SWD resets in a row: each time the CDC port comes back and answers. | passed | 11.51 s |
| `hardware_tests/test_web_access.py::test_no_password_refuses_everything` | As delivered, with no password: every protected route is refused, and nothing logs in. | passed | 501.52 s |
| `hardware_tests/test_web_access.py::test_set_first_password` | Too short or too long is refused, as is a character outside the editable character list (#51); a good one works, once only, and logs in. | passed | 4.12 s |
| `hardware_tests/test_web_access.py::test_longest_password` | 31 characters, including every symbol of the editable character list (one of which JSON may escape), set and used; one outside the list is refused (#51). | passed | 4.07 s |
| `hardware_tests/test_web_access.py::test_first_password_cross_site` | Another web site's page can't set the first password. | passed | 4.03 s |
| `hardware_tests/test_web_access.py::test_guarded` | Password set, not logged in: every protected route is refused with 401, /config goes to the login page, and nothing is changed or revealed. | passed | 4.43 s |
| `hardware_tests/test_web_access.py::test_allowed_when_logged_in` | The same routes work once logged in (restarts are tested elsewhere). | passed | 4.13 s |
| `hardware_tests/test_web_access.py::test_still_open` | Read-only API calls and the Application's page need no login. | passed | 5.13 s |
| `hardware_tests/test_web_access.py::test_login_logout` | The cookie is HttpOnly and SameSite=Strict; a wrong password gives none; logout kills it. | passed | 5.03 s |
| `hardware_tests/test_web_access.py::test_forged_cookie` | Made-up, truncated, extended and empty cookies are refused; tokens differ at each login. | passed | 3.83 s |
| `hardware_tests/test_web_access.py::test_session_idle` | A login ends after its idle time (3 s here). Using it keeps it alive; what a page asks for by itself, about once a second, doesn't. | passed | 16.97 s |
| `hardware_tests/test_web_access.py::test_session_ends_at_restart` | The password survives a restart; logins don't. | passed | 26.81 s |
| `hardware_tests/test_web_access.py::test_password_change_ends_sessions` | Changing the password, over SCPI or the web, ends every session. | passed | 15.22 s |
| `hardware_tests/test_web_access.py::test_password_rules` | Shorter than 8 characters is refused over SCPI and the web alike. | passed | 4.02 s |
| `hardware_tests/test_web_access.py::test_too_many_sessions` | Four logins work at once; a fifth ends the least recently used. | passed | 5.34 s |
| `hardware_tests/test_web_access.py::test_guessing_slowed` | After 5 wrong passwords every login is refused for 30 s, even the right one; other requests aren't delayed, existing logins still work, and there is no Warning. | passed | 34.95 s |
| `hardware_tests/test_web_access.py::test_wrong_logins_forgotten` | A right password starts the count again. | passed | 4.12 s |
| `hardware_tests/test_web_access.py::test_cross_site_write_refused` | A POST from another site's page, or that isn't JSON, changes nothing, even with the cookie. | passed | 4.02 s |
| `hardware_tests/test_web_access.py::test_foreign_host_refused` | Only the address and the hostname (with or without a domain) are answered. | passed | 4.07 s |
| `hardware_tests/test_web_access.py::test_password_recovery` | A forgotten password is cleared over SCPI; the next visitor sets a new one. | passed | 4.08 s |
| `hardware_tests/test_web_access.py::test_defaults_clear_password` | Resetting WEB to its defaults clears the password and ends every login. | passed | 4.08 s |
| `hardware_tests/test_web_access.py::test_scpi_tcp_still_open` | SCPI over TCP needs no password. | passed | 4.13 s |
| `hardware_tests/test_web_api.py::test_services_complete` | Every Service in ServiceId order, with every Config Parameter and Status Value: ids, labels, limits and values all as SCPI reports them. | passed | 4.27 s |
| `hardware_tests/test_web_api.py::test_parameter_description` | One of each type, in full. | passed | 3.87 s |
| `hardware_tests/test_web_api.py::test_text_unchanged` | Every symbol of the editable character list comes back as written, in strict JSON. Text with anything else (quotes, backslashes, control characters, non-ASCII) is refused and the value is kept (#51). | passed | 4.48 s |
| `hardware_tests/test_web_api.py::test_not_utf8` | Bytes that aren't UTF-8 (a Warning's text, set over SCPI) become U+FFFD; the JSON stays valid. (A text Config Parameter can't hold them, issue #51.) | passed | 4.17 s |
| `hardware_tests/test_web_api.py::test_secret_never_returned` | A secret's value is in no reply and on no UART line; only whether one is set. | passed | 3.97 s |
| `hardware_tests/test_web_api.py::test_status_one_service` | One Service's Status Values equal SCPI's; the display text is for people. | passed | 4.02 s |
| `hardware_tests/test_web_api.py::test_status_errors` | A missing or malformed service is 400; an unknown one is 404. | passed | 4.08 s |
| `hardware_tests/test_web_api.py::test_status_live` | A value changed over SCPI is in the next reply. | passed | 3.83 s |
| `hardware_tests/test_web_api.py::test_not_a_number` | A Status Value that isn't finite is null, shown as text. | passed | 3.83 s |
| `hardware_tests/test_web_api.py::test_summary` | The Instrument's name; the Warning count and restart-needed flag as they change. | passed | 3.93 s |
| `hardware_tests/test_web_api.py::test_services_while_changing` | /api/services stays valid, strict JSON while values change at 1 kHz. | passed | 4.83 s |
| `hardware_tests/test_web_api.py::test_system` | Versions and serial number as \*IDN? gives them; the MAC as NETWORK does. | passed | 4.07 s |
| `hardware_tests/test_web_api.py::test_config_set[count-20-20-20]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 4.13 s |
| `hardware_tests/test_web_api.py::test_config_set[count-25-25-25]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 4.07 s |
| `hardware_tests/test_web_api.py::test_config_set[gain-3.5-3.5-3.5]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 5.09 s |
| `hardware_tests/test_web_api.py::test_config_set[gain-4.0-4.0-4]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 3.88 s |
| `hardware_tests/test_web_api.py::test_config_set[enabled-False-0-False]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 4.13 s |
| `hardware_tests/test_web_api.py::test_config_set[enabled-ON-1-True]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 4.07 s |
| `hardware_tests/test_web_api.py::test_config_set[name-Web name-Web name-Web name]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 5.08 s |
| `hardware_tests/test_web_api.py::test_config_set[mode-FAST-FAST-FAST]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 3.88 s |
| `hardware_tests/test_web_api.py::test_config_set[address-10.1.2.3-10.1.2.3-10.1.2.3]` | Each type applies at once, with its side effect, and reads back over SCPI. | passed | 4.12 s |
| `hardware_tests/test_web_api.py::test_config_persists` | One value of each type set from the web is in the EEPROM: still there after a restart. | passed | 22.16 s |
| `hardware_tests/test_web_api.py::test_config_refused[count-105-Out of range 0 to 100]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 15.87 s |
| `hardware_tests/test_web_api.py::test_config_refused[count-12-Must be a multiple of 5 from 0]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 3.92 s |
| `hardware_tests/test_web_api.py::test_config_refused[count-abc-Not an integer]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 4.13 s |
| `hardware_tests/test_web_api.py::test_config_refused[count-10.5-Not an integer]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 5.08 s |
| `hardware_tests/test_web_api.py::test_config_refused[count-None-value: the new value]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 4.08 s |
| `hardware_tests/test_web_api.py::test_config_refused[gain-9.0-Gain above 8 dB needs Enabled OFF]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 4.13 s |
| `hardware_tests/test_web_api.py::test_config_refused[gain-nan-Not a number]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 5.08 s |
| `hardware_tests/test_web_api.py::test_config_refused[enabled-maybe-Not ON or OFF]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 3.88 s |
| `hardware_tests/test_web_api.py::test_config_refused[name-xxxxxxxxxxxxxxxxx-Longer than 16 characters]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 4.12 s |
| `hardware_tests/test_web_api.py::test_config_refused[name-long]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 4.08 s |
| `hardware_tests/test_web_api.py::test_config_refused[mode-BOGUS-Not one of the allowed values]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 4.08 s |
| `hardware_tests/test_web_api.py::test_config_refused[address-1.2.3-Not an IPv4 address]` | Each refusal is 400 with the reason SCPI gives, and nothing changes. | passed | 4.13 s |
| `hardware_tests/test_web_api.py::test_config_bad_requests` | Unknown Services and parameters are 404; missing members are 400. | passed | 5.03 s |
| `hardware_tests/test_web_api.py::test_config_reset_mode` | A Reset-mode parameter is saved, not applied: the reply says a restart is needed. | passed | 3.88 s |
| `hardware_tests/test_web_api.py::test_config_from_both` | The web and SCPI setting one text 200 times each: it is always one of the two, never a mix. | passed | 11.14 s |
| `hardware_tests/test_web_api.py::test_defaults` | One Service goes back to its defaults; others don't change. | passed | 4.02 s |
| `hardware_tests/test_web_api.py::test_warnings_list` | Each active Warning with its code, message, text, source and time, as logged. | passed | 5.08 s |
| `hardware_tests/test_web_api.py::test_warnings_clear` | Clear one, clear one that isn't active, clear all. | passed | 4.13 s |
| `hardware_tests/test_web_api.py::test_warnings_reraised` | A Warning whose condition is still present comes back after being cleared. | passed | 4.63 s |
| `hardware_tests/test_web_api.py::test_reboot` | The reply arrives whole before the restart; the reset reason is software; every login has ended. | passed | 9.85 s |
| `hardware_tests/test_web_api.py::test_factory_reset` | Needs {"confirm":"ERASE"}; then every Service is at its defaults, and the password has to be set again. | passed | 25.59 s |
| `hardware_tests/test_web_api.py::test_app_endpoints` | The test Application's own endpoints: a query, a body, a long reply, and its errors. | passed | 15.17 s |
| `hardware_tests/test_web_files.py::test_volumes` | Presence, capacity, used space and PC Access as SCPI reports them. | passed | 5.14 s |
| `hardware_tests/test_web_files.py::test_absent_volume[sd]` | A removed Volume is "absent", with no space; its files give the reason; it comes back when refitted. | passed | 5.69 s |
| `hardware_tests/test_web_files.py::test_absent_volume[usb]` | A removed Volume is "absent", with no space; its files give the reason; it comes back when refitted. | passed | 6.63 s |
| `hardware_tests/test_web_files.py::test_listing[sd]` | Names (long, non-ASCII, with URL characters), sizes and folders as Linux wrote them; an empty folder is empty. | passed | 25.42 s |
| `hardware_tests/test_web_files.py::test_listing[usb]` | Names (long, non-ASCII, with URL characters), sizes and folders as Linux wrote them; an empty folder is empty. | passed | 32.92 s |
| `hardware_tests/test_web_files.py::test_listing_long[sd]` | 500 files with long names in one folder: each once. | passed | 81.13 s |
| `hardware_tests/test_web_files.py::test_listing_long[usb]` | 500 files with long names in one folder: each once. | passed | 104.96 s |
| `hardware_tests/test_web_files.py::test_download[sd]` | Empty, 1 byte, just around a sector and 5 MiB: the SHA-256 of what Linux wrote, with the right length and name. | passed | 34.82 s |
| `hardware_tests/test_web_files.py::test_download[usb]` | Empty, 1 byte, just around a sector and 5 MiB: the SHA-256 of what Linux wrote, with the right length and name. | passed | 43.78 s |
| `hardware_tests/test_web_files.py::test_download_speed[sd]` | At least 200 KiB/s. | passed | 30.13 s |
| `hardware_tests/test_web_files.py::test_download_speed[usb]` | At least 200 KiB/s. | passed | 37.30 s |
| `hardware_tests/test_web_files.py::test_two_downloads` | One from each Volume at once: both right, SCPI answers within 250 ms, and no missed check-in. | passed | 52.15 s |
| `hardware_tests/test_web_files.py::test_download_interrupted[client-sd]` | The client going away, the Volume being removed, and PC Access going on, all part-way: the download ends short, its file is closed, and the Volume can be handed over and used again. | passed | 47.20 s |
| `hardware_tests/test_web_files.py::test_download_interrupted[client-usb]` | The client going away, the Volume being removed, and PC Access going on, all part-way: the download ends short, its file is closed, and the Volume can be handed over and used again. | passed | 59.13 s |
| `hardware_tests/test_web_files.py::test_download_interrupted[removed-sd]` | The client going away, the Volume being removed, and PC Access going on, all part-way: the download ends short, its file is closed, and the Volume can be handed over and used again. | passed | 46.94 s |
| `hardware_tests/test_web_files.py::test_download_interrupted[removed-usb]` | The client going away, the Volume being removed, and PC Access going on, all part-way: the download ends short, its file is closed, and the Volume can be handed over and used again. | passed | 60.15 s |
| `hardware_tests/test_web_files.py::test_download_interrupted[pc_access-sd]` | The client going away, the Volume being removed, and PC Access going on, all part-way: the download ends short, its file is closed, and the Volume can be handed over and used again. | passed | 46.20 s |
| `hardware_tests/test_web_files.py::test_download_interrupted[pc_access-usb]` | The client going away, the Volume being removed, and PC Access going on, all part-way: the download ends short, its file is closed, and the Volume can be handed over and used again. | passed | 58.14 s |
| `hardware_tests/test_web_files.py::test_bad_paths` | Climbing out, missing, a folder as a file, a file as a folder, bad characters, unknown or no Volume: each refused. | passed | 15.65 s |
| `hardware_tests/test_web_files.py::test_pc_access[sd]` | Switched on and off from the web. While on, listing and download say why not, and the other Volume carries on. | passed | 17.76 s |
| `hardware_tests/test_web_files.py::test_pc_access[usb]` | Switched on and off from the web. While on, listing and download say why not, and the other Volume carries on. | passed | 20.94 s |
| `hardware_tests/test_web_files.py::test_format_refused` | Without the confirmation, for an unknown Volume, or with PC Access on: refused, and the files are still there. | passed | 17.77 s |
| `hardware_tests/test_web_files.py::test_format[sd]` | Progress rises to 100 and the state says so; the Volume is then empty; the same over SCPI. | passed | 16.96 s |
| `hardware_tests/test_web_files.py::test_format[usb]` | Progress rises to 100 and the state says so; the Volume is then empty; the same over SCPI. | passed | 27.08 s |
| `hardware_tests/test_web_files.py::test_logging_shown` | Only the Volume being logged to says so, and Format isn't offered for it. | passed | 5.18 s |
| `hardware_tests/test_web_files.py::test_refused_while_logging` | PC Access and Format are refused with Storage's own reason, and logging carries on. | passed | 6.19 s |
| `hardware_tests/test_web_files.py::test_download_while_logging` | A data file being written downloads as far as its last flush, complete as far as it goes; logging at 100 rows/s loses no row and has no gap. | passed | 25.37 s |
| `hardware_tests/test_web_pages.py::test_no_errors` | Every tab and page opens with no script error, no failed request, and nothing asked of any other host. | passed | 36.05 s |
| `hardware_tests/test_web_pages.py::test_tabs` | One tab per Service in ServiceId order, by display name, then Warnings, Files and System; the tab survives a reload. | passed | 4.88 s |
| `hardware_tests/test_web_pages.py::test_narrow_screen` | On a 400 px wide screen no page scrolls sideways. | passed | 30.35 s |
| `hardware_tests/test_web_pages.py::test_edit_typed[count-25-25-25]` | A typed value is saved by Update (checked over SCPI) and shown as current. | passed | 4.42 s |
| `hardware_tests/test_web_pages.py::test_edit_typed[gain-3.5-3.5-3.5 dB]` | A typed value is saved by Update (checked over SCPI) and shown as current. | passed | 4.32 s |
| `hardware_tests/test_web_pages.py::test_edit_typed[name-From web-"From web"-From web]` | A typed value is saved by Update (checked over SCPI) and shown as current. | passed | 5.37 s |
| `hardware_tests/test_web_pages.py::test_edit_typed[address-10.9.8.7-10.9.8.7-10.9.8.7]` | A typed value is saved by Update (checked over SCPI) and shown as current. | passed | 4.37 s |
| `hardware_tests/test_web_pages.py::test_edit_chosen` | A checkbox for a boolean and a list for an enumeration, saved by Update. | passed | 4.52 s |
| `hardware_tests/test_web_pages.py::test_current_follows_scpi` | A value set over SCPI meanwhile is there when its tab is shown again. | passed | 4.78 s |
| `hardware_tests/test_web_pages.py::test_limits_shown` | Limits, step, unit and "needs a restart" beside each parameter. | passed | 4.22 s |
| `hardware_tests/test_web_pages.py::test_edit_refused` | A refused value shows the Instrument's reason beside the row, and what was typed stays. | passed | 4.47 s |
| `hardware_tests/test_web_pages.py::test_secret_row` | A secret shows only Set or Not set, in a password field that is emptied once saved. | passed | 4.62 s |
| `hardware_tests/test_web_pages.py::test_defaults_button` | Reset to defaults asks first; Cancel does nothing; OK works and shows it. | passed | 4.47 s |
| `hardware_tests/test_web_pages.py::test_hostile_text` | Text holding HTML and script is shown as text in a Warning, and nothing runs. A Config Parameter can't hold it: "&lt;" and ">" aren't in the editable character list (#51), so the setting is refused. | passed | 17.31 s |
| `hardware_tests/test_web_pages.py::test_only_visible_tab_polled` | Only the visible tab's status and the summary are asked for, about once a second each; changing tab changes it; nothing while the page is hidden. | passed | 25.93 s |
| `hardware_tests/test_web_pages.py::test_status_updates` | A value changed over SCPI shows within 2 s. | passed | 6.44 s |
| `hardware_tests/test_web_pages.py::test_status_display_text` | Values show their display text: bytes, units, Yes and No. | passed | 4.32 s |
| `hardware_tests/test_web_pages.py::test_charts` | A chart for each numeric Status Value and none for the others. It gains a point a second, keeps its history when another tab is shown, and starts again after a reload. | passed | 13.13 s |
| `hardware_tests/test_web_pages.py::test_chart_gap` | A value that isn't a number leaves a gap, not an error. | passed | 6.33 s |
| `hardware_tests/test_web_pages.py::test_top_bar[/config]` | The Instrument's name, the Warning count (a link to Warnings), Settings, and the restart banner, on /config and on the test Application's page. | passed | 6.48 s |
| `hardware_tests/test_web_pages.py::test_top_bar[/]` | The Instrument's name, the Warning count (a link to Warnings), Settings, and the restart banner, on /config and on the test Application's page. | passed | 6.38 s |
| `hardware_tests/test_web_pages.py::test_banner_reboot` | The restart banner's Reboot asks, then restarts; Cancel does nothing. | passed | 6.53 s |
| `hardware_tests/test_web_pages.py::test_application_page` | The test Application's page works without a login: live data and the bar; its Settings link leads to the password page. | passed | 4.38 s |
| `hardware_tests/test_web_pages.py::test_warnings_page` | Warnings come and go without a reload; Clear and Clear all work. | passed | 6.34 s |
| `hardware_tests/test_web_pages.py::test_system_page` | Versions, identity and the Boards, as CORE reports them; Reboot and Factory Reset ask first, and Cancel does nothing. | passed | 6.68 s |
| `hardware_tests/test_web_pages.py::test_files_page[sd]` | Space, folders (down and up) and files with sizes and working download links. | passed | 13.03 s |
| `hardware_tests/test_web_pages.py::test_files_page[usb]` | Space, folders (down and up) and files with sizes and working download links. | passed | 14.95 s |
| `hardware_tests/test_web_pages.py::test_files_page_pc_access` | Switching PC Access on warns first; Cancel does nothing. While on, the page says the Volume is with the PC; off brings its files back. | passed | 8.81 s |
| `hardware_tests/test_web_pages.py::test_files_page_format` | Format asks first; Cancel does nothing; then the progress bar shows, and it ends with "Formatted". | passed | 6.84 s |
| `hardware_tests/test_web_pages.py::test_first_password_page` | With no password, /config asks for one: the two must match and be long enough; then the settings open. | passed | 5.17 s |
| `hardware_tests/test_web_pages.py::test_login_page` | Log out leads to the login page; a wrong password says so; the right one opens the settings. | passed | 4.47 s |
| `hardware_tests/test_web_pages.py::test_session_ends_on_page` | A session that ends while /config is open brings up the login page. | passed | 6.39 s |
| `hardware_tests/test_web_pages.py::test_device_gone` | With the link down the page says it has lost contact, and recovers by itself. | passed | 31.51 s |
| `hardware_tests/test_web_pages.py::test_device_fatal` | After a Fatal Error the page says it has lost contact. | passed | 28.07 s |
| `hardware_tests/test_web_pages.py::test_recovers_after_restart` | After a restart the page finds the Instrument again and asks for the password (which is lost here, with the config in RAM). | passed | 11.40 s |
| `hardware_tests/test_web_pages.py::test_two_pages_at_once` | Two open pages, six requests at a time from one of them, all get through. | passed | 4.57 s |
| `hardware_tests/test_web_pages.py::test_core_only` | The Core firmware (no Application): / leads to the settings, which work. | passed | 35.80 s |
| `hardware_tests/test_web_server.py::test_config_served` | /config is gzipped HTML that unpacks to web/config.html byte for byte. | passed | 15.05 s |
| `hardware_tests/test_web_server.py::test_static_files` | Every Core and test Application file is served as it is in the repo, with its type; uPlot is the pinned 1.6.32, and its licence file isn't served. | passed | 3.93 s |
| `hardware_tests/test_web_server.py::test_etag` | If-None-Match with the file's ETag gives 304 and no body; a wrong one gives the file. | passed | 4.07 s |
| `hardware_tests/test_web_server.py::test_root_redirects` | The Core firmware has no Application page: / redirects to /config. | passed | 30.89 s |
| `hardware_tests/test_web_server.py::test_root_application_page` | / is the test Application's page, without a password being set. | passed | 14.81 s |
| `hardware_tests/test_web_server.py::test_unknown_path` | 404, with the reason in JSON. | passed | 3.88 s |
| `hardware_tests/test_web_server.py::test_wrong_method` | 405 with Allow, for endpoints and files. | passed | 3.88 s |
| `hardware_tests/test_web_server.py::test_head` | HEAD has GET's headers, and no body. | passed | 4.13 s |
| `hardware_tests/test_web_server.py::test_split_request` | A request arriving a byte at a time, and a head and body in separate segments. | passed | 5.33 s |
| `hardware_tests/test_web_server.py::test_bad_requests` | Each malformed or oversized request gets its own 4xx or 5xx, and the next request works. | passed | 3.92 s |
| `hardware_tests/test_web_server.py::test_slow_client` | A client that sends half a request is closed after 5 s without holding up another. Clients that send nothing at all give way to one that does. | passed | 10.26 s |
| `hardware_tests/test_web_server.py::test_client_disappears` | A client that resets in the middle of a reply, 50 times, costs no socket. | passed | 6.18 s |
| `hardware_tests/test_web_server.py::test_three_at_once` | Three requests at the same moment are all answered, 20 times. | passed | 5.57 s |
| `hardware_tests/test_web_server.py::test_six_at_once` | A browser's burst of six is all answered, once refused ones are retried. | passed | 6.93 s |
| `hardware_tests/test_web_server.py::test_soak` | 1,000 requests, all correct, with no heap lost and no missed check-in. | passed | 7.89 s |
| `hardware_tests/test_web_server.py::test_download_speed_from_flash` | uPlot (about 22 KiB gzipped) arrives in under half a second. | passed | 4.17 s |
| `hardware_tests/test_web_server.py::test_link_down_up` | The link dropping in the middle of a reply, then coming back: served again within 15 s, with no Warning. | passed | 11.62 s |
| `hardware_tests/test_web_server.py::test_boot_without_network` | Starts, and answers SCPI, before there is any address; no Warning. | passed | 3.87 s |
| `hardware_tests/test_web_server.py::test_fatal_stops_responding` | After a Fatal Error nothing answers; after a restart it does. | passed | 14.66 s |
| `hardware_tests/test_web_server.py::test_rejected_route_count` | The requests Status Value counts requests, whatever their answer. | passed | 4.02 s |
| `hardware_tests/test_web_server.py::test_diag_locked` | DIAG:WEB:IDLE needs DIAG:UNLock. | passed | 3.97 s |
