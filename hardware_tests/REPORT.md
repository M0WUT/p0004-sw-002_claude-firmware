# Hardware test report

| | |
|---|---|
| Result | 93 passed, 12 failed, 54 error, 3 skipped |
| Parent commit | b790123feda3 |
| Staged changes | sha256:e7c8cf8f0b216843 |
| Unstaged changes in working tree | no |
| Firmware version | b790123_dirty |
| Board serial (STM32 UID) | 44001F000751343031333736 |
| IO Board | not fitted |
| Instrument Board | not fitted |
| Run | 2026-11-28 18:28:32, 2311.6 s |
| Flash / RAM used | 397,920 / 2,097,152 B, 219,828 / 524,288 B |

## Tests

| Test | Result | Time |
|---|---|---|
| `hardware_tests/test_boot.py::test_build_fits` | passed | 6.93 s |
| `hardware_tests/test_boot.py::test_boot_line` | passed | 9.98 s |
| `hardware_tests/test_boot.py::test_clocks` | passed | 1.71 s |
| `hardware_tests/test_boot.py::test_reset_reboots` | passed | 3.37 s |
| `hardware_tests/test_config_storage.py::test_values_persist` | passed | 19.89 s |
| `hardware_tests/test_config_storage.py::test_format_matches_sw001` | passed | 5.12 s |
| `hardware_tests/test_config_storage.py::test_block_grows_and_shifts` | passed | 24.73 s |
| `hardware_tests/test_config_storage.py::test_eeprom_full_fatal` | passed | 21.69 s |
| `hardware_tests/test_config_storage.py::test_stale_application_block_ignored` | passed | 4.80 s |
| `hardware_tests/test_config_storage.py::test_migration_chain` | passed | 14.13 s |
| `hardware_tests/test_config_storage.py::test_missing_migration_fatal` | passed | 39.51 s |
| `hardware_tests/test_config_storage.py::test_downgrade_fatal` | passed | 37.53 s |
| `hardware_tests/test_config_storage.py::test_blank_prompt` | failed | 15.04 s |
| `hardware_tests/test_config_storage.py::test_corrupt_block_prompt` | passed | 7.52 s |
| `hardware_tests/test_config_storage.py::test_corrupt_table_prompt` | passed | 9.23 s |
| `hardware_tests/test_config_storage.py::test_hold_key4_reinitialises` | failed | 10.52 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_keys_at_power_on` | passed | 22.90 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_before_config_load` | passed | 36.92 s |
| `hardware_tests/test_config_storage.py::test_debug_eeprom_is_ram_only` | passed | 19.13 s |
| `hardware_tests/test_config_storage.py::test_mac_untouched` | passed | 18.59 s |
| `hardware_tests/test_config_storage.py::test_fatal_record_logged_next_boot` | passed | 7.49 s |
| `hardware_tests/test_config_storage.py::test_watchdog_record_and_warning` | passed | 9.77 s |
| `hardware_tests/test_config_storage.py::test_soft_key_pins` | passed | 2.19 s |
| `hardware_tests/test_config_storage.py::test_real_soft_keys` | skipped | 0.00 s |
| `hardware_tests/test_display.py::test_tft_spi_setup` | passed | 4.13 s |
| `hardware_tests/test_display.py::test_backlight_pwm` | passed | 5.38 s |
| `hardware_tests/test_display.py::test_backlight_brightness_param` | passed | 10.41 s |
| `hardware_tests/test_display.py::test_frames_flushed_by_dma` | passed | 3.72 s |
| `hardware_tests/test_display.py::test_ui_survives_update_storm` | passed | 31.57 s |
| `hardware_tests/test_display.py::test_startup_screen` | passed | 8.16 s |
| `hardware_tests/test_display.py::test_colours` | passed | 7.62 s |
| `hardware_tests/test_display.py::test_blank_prompt_on_lcd` | passed | 8.57 s |
| `hardware_tests/test_display.py::test_corrupt_prompt_on_lcd` | passed | 6.23 s |
| `hardware_tests/test_display.py::test_factory_reset_on_lcd` | passed | 4.61 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[running]` | passed | 22.03 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[during-flush]` | passed | 23.11 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[config-load]` | passed | 29.49 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[stack-overflow]` | passed | 24.62 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[ninth-warning]` | passed | 24.15 s |
| `hardware_tests/test_display.py::test_fatal_restart[running]` | passed | 7.50 s |
| `hardware_tests/test_display.py::test_fatal_restart[config-load]` | passed | 11.56 s |
| `hardware_tests/test_display.py::test_fatal_restart_blocked` | passed | 16.91 s |
| `hardware_tests/test_framework.py::test_initialise_order` | passed | 2.61 s |
| `hardware_tests/test_framework.py::test_tick_periods` | passed | 12.84 s |
| `hardware_tests/test_framework.py::test_application_base` | passed | 2.08 s |
| `hardware_tests/test_framework.py::test_config_printed_at_boot` | passed | 2.10 s |
| `hardware_tests/test_framework.py::test_config_update_path` | passed | 2.35 s |
| `hardware_tests/test_framework.py::test_status_values` | passed | 2.24 s |
| `hardware_tests/test_framework.py::test_log_line_format` | passed | 2.65 s |
| `hardware_tests/test_framework.py::test_log_levels` | passed | 6.63 s |
| `hardware_tests/test_framework.py::test_time_from_boot` | passed | 12.29 s |
| `hardware_tests/test_framework.py::test_error_code_numbering` | passed | 2.59 s |
| `hardware_tests/test_framework.py::test_warning_raise` | failed | 2.49 s |
| `hardware_tests/test_framework.py::test_warning_update_in_place` | passed | 3.41 s |
| `hardware_tests/test_framework.py::test_warning_clear` | passed | 4.80 s |
| `hardware_tests/test_framework.py::test_nine_warnings_fatal` | passed | 4.31 s |
| `hardware_tests/test_framework.py::test_fatal_error` | failed | 15.53 s |
| `hardware_tests/test_framework.py::test_stack_overflow_fatal` | passed | 2.95 s |
| `hardware_tests/test_framework.py::test_watchdog_quiet_when_healthy` | passed | 22.79 s |
| `hardware_tests/test_framework.py::test_watchdog_resets_hung_task` | passed | 9.93 s |
| `hardware_tests/test_framework.py::test_watchdog_frozen_under_debugger` | passed | 14.99 s |
| `hardware_tests/test_harness.py::test_report_contents` | passed | 0.21 s |
| `hardware_tests/test_harness.py::test_hook_never_blocks` | passed | 0.33 s |
| `hardware_tests/test_harness.py::test_hook_skips_docs_only` | passed | 0.35 s |
| `hardware_tests/test_harness.py::test_hook_no_hardware` | passed | 0.07 s |
| `hardware_tests/test_harness.py::test_hook_skip_env` | passed | 0.06 s |
| `hardware_tests/test_harness.py::test_hook_waits_for_bench` | passed | 3.12 s |
| `hardware_tests/test_harness.py::test_spikes_not_collected` | passed | 0.28 s |
| `hardware_tests/test_harness.py::test_python_style` | passed | 3.08 s |
| `hardware_tests/test_harness.py::test_cpp_style` | passed | 1.98 s |
| `hardware_tests/test_harness.py::test_build_ignores_outer_git` | passed | 0.00 s |
| `hardware_tests/test_navigation.py::test_page_order` | passed | 15.99 s |
| `hardware_tests/test_navigation.py::test_service_page_rows` | passed | 20.64 s |
| `hardware_tests/test_navigation.py::test_page_values_live` | passed | 16.06 s |
| `hardware_tests/test_navigation.py::test_scroll_keys_only_on_long_pages` | passed | 36.50 s |
| `hardware_tests/test_navigation.py::test_select_mode` | passed | 37.44 s |
| `hardware_tests/test_navigation.py::test_application_pages` | passed | 10.25 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_app]` | passed | 8.32 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_pages]` | passed | 10.15 s |
| `hardware_tests/test_navigation.py::test_legend_always_visible_on_core_screens` | passed | 53.17 s |
| `hardware_tests/test_navigation.py::test_legend_hides_on_application_screen` | failed | 17.05 s |
| `hardware_tests/test_navigation.py::test_legend_overlays_page` | passed | 11.74 s |
| `hardware_tests/test_navigation.py::test_hold_fires_once` | passed | 15.48 s |
| `hardware_tests/test_navigation.py::test_warning_popup` | passed | 6.69 s |
| `hardware_tests/test_navigation.py::test_warning_popups_queue` | passed | 14.20 s |
| `hardware_tests/test_navigation.py::test_warning_update_no_popup` | passed | 16.12 s |
| `hardware_tests/test_navigation.py::test_warning_indicator` | passed | 13.26 s |
| `hardware_tests/test_navigation.py::test_warnings_page_list` | passed | 11.61 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_one` | passed | 20.43 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_all` | passed | 17.89 s |
| `hardware_tests/test_navigation.py::test_cleared_condition_reraised` | passed | 18.60 s |
| `hardware_tests/test_navigation.py::test_manual_display_looks_right` | skipped | 0.00 s |
| `hardware_tests/test_navigation.py::test_manual_real_keys_navigate` | skipped | 0.00 s |
| `hardware_tests/test_oss_licences.py::test_service_registered` | passed | 27.74 s |
| `hardware_tests/test_oss_licences.py::test_firmware_and_source` | passed | 2.79 s |
| `hardware_tests/test_oss_licences.py::test_core_rows` | passed | 3.11 s |
| `hardware_tests/test_oss_licences.py::test_every_linked_component_listed` | passed | 2.75 s |
| `hardware_tests/test_oss_licences.py::test_licence_values` | passed | 2.66 s |
| `hardware_tests/test_oss_licences.py::test_application_acknowledgements` | passed | 2.75 s |
| `hardware_tests/test_scpi_application.py::test_application_commands` | error | 27.66 s |
| `hardware_tests/test_scpi_application.py::test_numeric_suffix` | error | 18.35 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_table_full-SCPI command table full: TFULl:N\\d+]` | passed | 1.95 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_collision-SCPI command hash collision or duplicate: TCOLlisionA:]` | passed | 3.66 s |
| `hardware_tests/test_scpi_common.py::test_idn` | error | 24.22 s |
| `hardware_tests/test_scpi_common.py::test_rst` | error | 26.30 s |
| `hardware_tests/test_scpi_common.py::test_cls` | error | 17.47 s |
| `hardware_tests/test_scpi_common.py::test_esr_ese` | error | 16.94 s |
| `hardware_tests/test_scpi_common.py::test_stb_sre` | error | 18.19 s |
| `hardware_tests/test_scpi_common.py::test_opc_wai` | error | 16.70 s |
| `hardware_tests/test_scpi_common.py::test_tst` | error | 16.55 s |
| `hardware_tests/test_scpi_common.py::test_pyvisa_asrl` | error | 16.49 s |
| `hardware_tests/test_scpi_diag.py::test_diag_locked` | error | 16.53 s |
| `hardware_tests/test_scpi_diag.py::test_diag_warning` | error | 16.76 s |
| `hardware_tests/test_scpi_diag.py::test_diag_fatal` | error | 18.06 s |
| `hardware_tests/test_scpi_diag.py::test_diag_hang_watchdog` | failed | 27.80 s |
| `hardware_tests/test_scpi_docs.py::test_every_command_documented` | failed | 17.11 s |
| `hardware_tests/test_scpi_docs.py::test_application_commands_documented` | error | 25.87 s |
| `hardware_tests/test_scpi_docs.py::test_worked_examples_accepted` | failed | 25.98 s |
| `hardware_tests/test_scpi_gte.py::test_service_catalog` | error | 36.15 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_catalog` | error | 16.92 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_read` | error | 16.52 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_set` | error | 17.53 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-105--222]` | error | 17.41 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-12--224]` | error | 17.57 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[gain-9.0--221]` | error | 16.93 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-abc--104]` | error | 16.93 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-"20"--104]` | error | 18.56 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-GTE2--104]` | error | 17.68 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-"xxxxxxxxxxxxxxxxx"--222]` | error | 17.22 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-BOGUS--224]` | error | 16.49 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-MIN--224]` | error | 16.78 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[nope-1--224]` | error | 16.50 s |
| `hardware_tests/test_scpi_gte.py::test_unknown_service` | error | 17.32 s |
| `hardware_tests/test_scpi_gte.py::test_secret_parameter` | error | 17.39 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_defaults` | error | 18.22 s |
| `hardware_tests/test_scpi_gte.py::test_restart_required` | error | 16.54 s |
| `hardware_tests/test_scpi_gte.py::test_status_values` | error | 17.24 s |
| `hardware_tests/test_scpi_gte.py::test_log_level_over_scpi` | error | 16.31 s |
| `hardware_tests/test_scpi_parser.py::test_long_short_case` | error | 16.58 s |
| `hardware_tests/test_scpi_parser.py::test_compound_commands` | error | 16.79 s |
| `hardware_tests/test_scpi_parser.py::test_quoted_strings` | error | 16.65 s |
| `hardware_tests/test_scpi_parser.py::test_terminators` | error | 16.50 s |
| `hardware_tests/test_scpi_parser.py::test_pipelined_lines` | error | 17.17 s |
| `hardware_tests/test_scpi_parser.py::test_split_line` | error | 17.08 s |
| `hardware_tests/test_scpi_parser.py::test_undefined_header` | error | 19.15 s |
| `hardware_tests/test_scpi_parser.py::test_overlong_line` | error | 16.91 s |
| `hardware_tests/test_scpi_session.py::test_needs_dtr` | error | 16.64 s |
| `hardware_tests/test_scpi_session.py::test_release_and_reopen` | error | 16.32 s |
| `hardware_tests/test_scpi_system.py::test_syst_vers` | error | 16.56 s |
| `hardware_tests/test_scpi_system.py::test_error_queue` | error | 17.87 s |
| `hardware_tests/test_scpi_system.py::test_error_queue_overflow` | error | 18.85 s |
| `hardware_tests/test_scpi_system.py::test_warning_in_error_queue` | error | 16.79 s |
| `hardware_tests/test_scpi_system.py::test_ques_warning_bit` | error | 16.56 s |
| `hardware_tests/test_scpi_system.py::test_oper_register` | error | 17.40 s |
| `hardware_tests/test_scpi_system.py::test_enable_queries` | error | 16.69 s |
| `hardware_tests/test_scpi_system.py::test_stat_pres` | error | 16.43 s |
| `hardware_tests/test_scpi_system.py::test_syst_reboot` | failed | 26.46 s |
| `hardware_tests/test_scpi_system.py::test_factory_reset` | failed | 17.51 s |
| `hardware_tests/test_usb_device.py::test_enumerates_core` | failed | 29.91 s |
| `hardware_tests/test_usb_device.py::test_enumerates_application` | error | 30.75 s |
| `hardware_tests/test_usb_device.py::test_reenumerates_after_reset` | failed | 15.61 s |
| `hardware_tests/test_usb_device.py::test_cdc_soak` | error | 17.32 s |
