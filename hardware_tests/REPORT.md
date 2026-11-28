# Hardware test report

| | |
|---|---|
| Result | 90 passed, 15 failed, 54 error, 3 skipped |
| Parent commit | 21b5f353debc |
| Staged changes | sha256:b4fd527abb0e7146 |
| Unstaged changes in working tree | no |
| Firmware version | 21b5f35_dirty |
| Board serial (STM32 UID) | 44001F000751343031333736 |
| IO Board | not fitted |
| Instrument Board | not fitted |
| Run | 2026-11-28 19:11:20, 2424.5 s |
| Flash / RAM used | 397,920 / 2,097,152 B, 219,828 / 524,288 B |

## Tests

| Test | Result | Time |
|---|---|---|
| `hardware_tests/test_boot.py::test_build_fits` | passed | 7.27 s |
| `hardware_tests/test_boot.py::test_boot_line` | passed | 12.02 s |
| `hardware_tests/test_boot.py::test_clocks` | passed | 1.59 s |
| `hardware_tests/test_boot.py::test_reset_reboots` | passed | 3.45 s |
| `hardware_tests/test_config_storage.py::test_values_persist` | passed | 21.40 s |
| `hardware_tests/test_config_storage.py::test_format_matches_sw001` | passed | 4.44 s |
| `hardware_tests/test_config_storage.py::test_block_grows_and_shifts` | failed | 26.45 s |
| `hardware_tests/test_config_storage.py::test_eeprom_full_fatal` | passed | 25.29 s |
| `hardware_tests/test_config_storage.py::test_stale_application_block_ignored` | passed | 4.79 s |
| `hardware_tests/test_config_storage.py::test_migration_chain` | passed | 14.66 s |
| `hardware_tests/test_config_storage.py::test_missing_migration_fatal` | passed | 37.56 s |
| `hardware_tests/test_config_storage.py::test_downgrade_fatal` | passed | 38.11 s |
| `hardware_tests/test_config_storage.py::test_blank_prompt` | failed | 23.81 s |
| `hardware_tests/test_config_storage.py::test_corrupt_block_prompt` | failed | 8.44 s |
| `hardware_tests/test_config_storage.py::test_corrupt_table_prompt` | passed | 7.87 s |
| `hardware_tests/test_config_storage.py::test_hold_key4_reinitialises` | failed | 10.68 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_keys_at_power_on` | passed | 20.43 s |
| `hardware_tests/test_config_storage.py::test_factory_reset_before_config_load` | failed | 6.18 s |
| `hardware_tests/test_config_storage.py::test_debug_eeprom_is_ram_only` | passed | 30.66 s |
| `hardware_tests/test_config_storage.py::test_mac_untouched` | passed | 20.01 s |
| `hardware_tests/test_config_storage.py::test_fatal_record_logged_next_boot` | passed | 10.32 s |
| `hardware_tests/test_config_storage.py::test_watchdog_record_and_warning` | passed | 16.02 s |
| `hardware_tests/test_config_storage.py::test_soft_key_pins` | passed | 3.61 s |
| `hardware_tests/test_config_storage.py::test_real_soft_keys` | skipped | 0.00 s |
| `hardware_tests/test_display.py::test_tft_spi_setup` | passed | 10.06 s |
| `hardware_tests/test_display.py::test_backlight_pwm` | passed | 5.75 s |
| `hardware_tests/test_display.py::test_backlight_brightness_param` | passed | 11.70 s |
| `hardware_tests/test_display.py::test_frames_flushed_by_dma` | passed | 3.56 s |
| `hardware_tests/test_display.py::test_ui_survives_update_storm` | passed | 33.41 s |
| `hardware_tests/test_display.py::test_startup_screen` | passed | 8.60 s |
| `hardware_tests/test_display.py::test_colours` | passed | 5.97 s |
| `hardware_tests/test_display.py::test_blank_prompt_on_lcd` | passed | 11.21 s |
| `hardware_tests/test_display.py::test_corrupt_prompt_on_lcd` | passed | 9.80 s |
| `hardware_tests/test_display.py::test_factory_reset_on_lcd` | passed | 5.09 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[running]` | passed | 25.67 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[during-flush]` | passed | 22.54 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[config-load]` | passed | 42.30 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[stack-overflow]` | passed | 21.18 s |
| `hardware_tests/test_display.py::test_fatal_error_screen[ninth-warning]` | passed | 29.02 s |
| `hardware_tests/test_display.py::test_fatal_restart[running]` | passed | 7.77 s |
| `hardware_tests/test_display.py::test_fatal_restart[config-load]` | passed | 11.83 s |
| `hardware_tests/test_display.py::test_fatal_restart_blocked` | passed | 16.73 s |
| `hardware_tests/test_framework.py::test_initialise_order` | passed | 2.42 s |
| `hardware_tests/test_framework.py::test_tick_periods` | passed | 14.38 s |
| `hardware_tests/test_framework.py::test_application_base` | passed | 2.67 s |
| `hardware_tests/test_framework.py::test_config_printed_at_boot` | passed | 2.12 s |
| `hardware_tests/test_framework.py::test_config_update_path` | passed | 2.23 s |
| `hardware_tests/test_framework.py::test_status_values` | passed | 4.25 s |
| `hardware_tests/test_framework.py::test_log_line_format` | passed | 2.62 s |
| `hardware_tests/test_framework.py::test_log_levels` | passed | 6.47 s |
| `hardware_tests/test_framework.py::test_time_from_boot` | passed | 13.12 s |
| `hardware_tests/test_framework.py::test_error_code_numbering` | passed | 2.52 s |
| `hardware_tests/test_framework.py::test_warning_raise` | failed | 3.98 s |
| `hardware_tests/test_framework.py::test_warning_update_in_place` | passed | 3.28 s |
| `hardware_tests/test_framework.py::test_warning_clear` | passed | 4.86 s |
| `hardware_tests/test_framework.py::test_nine_warnings_fatal` | passed | 3.51 s |
| `hardware_tests/test_framework.py::test_fatal_error` | failed | 13.83 s |
| `hardware_tests/test_framework.py::test_stack_overflow_fatal` | passed | 3.18 s |
| `hardware_tests/test_framework.py::test_watchdog_quiet_when_healthy` | passed | 23.82 s |
| `hardware_tests/test_framework.py::test_watchdog_resets_hung_task` | passed | 11.06 s |
| `hardware_tests/test_framework.py::test_watchdog_frozen_under_debugger` | passed | 14.41 s |
| `hardware_tests/test_harness.py::test_report_contents` | passed | 0.20 s |
| `hardware_tests/test_harness.py::test_hook_never_blocks` | passed | 0.24 s |
| `hardware_tests/test_harness.py::test_hook_skips_docs_only` | passed | 0.28 s |
| `hardware_tests/test_harness.py::test_hook_no_hardware` | passed | 0.06 s |
| `hardware_tests/test_harness.py::test_hook_skip_env` | passed | 0.06 s |
| `hardware_tests/test_harness.py::test_hook_waits_for_bench` | passed | 6.96 s |
| `hardware_tests/test_harness.py::test_spikes_not_collected` | passed | 0.30 s |
| `hardware_tests/test_harness.py::test_python_style` | passed | 3.63 s |
| `hardware_tests/test_harness.py::test_cpp_style` | passed | 1.99 s |
| `hardware_tests/test_harness.py::test_build_ignores_outer_git` | passed | 0.00 s |
| `hardware_tests/test_navigation.py::test_page_order` | passed | 16.67 s |
| `hardware_tests/test_navigation.py::test_service_page_rows` | passed | 21.37 s |
| `hardware_tests/test_navigation.py::test_page_values_live` | passed | 14.02 s |
| `hardware_tests/test_navigation.py::test_scroll_keys_only_on_long_pages` | passed | 45.64 s |
| `hardware_tests/test_navigation.py::test_select_mode` | passed | 35.01 s |
| `hardware_tests/test_navigation.py::test_application_pages` | passed | 9.19 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_app]` | passed | 10.52 s |
| `hardware_tests/test_navigation.py::test_no_app_pages[no_pages]` | passed | 9.63 s |
| `hardware_tests/test_navigation.py::test_legend_always_visible_on_core_screens` | passed | 46.65 s |
| `hardware_tests/test_navigation.py::test_legend_hides_on_application_screen` | failed | 22.03 s |
| `hardware_tests/test_navigation.py::test_legend_overlays_page` | passed | 15.42 s |
| `hardware_tests/test_navigation.py::test_hold_fires_once` | passed | 23.64 s |
| `hardware_tests/test_navigation.py::test_warning_popup` | passed | 9.02 s |
| `hardware_tests/test_navigation.py::test_warning_popups_queue` | passed | 12.52 s |
| `hardware_tests/test_navigation.py::test_warning_update_no_popup` | passed | 16.98 s |
| `hardware_tests/test_navigation.py::test_warning_indicator` | passed | 18.34 s |
| `hardware_tests/test_navigation.py::test_warnings_page_list` | passed | 19.06 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_one` | passed | 18.88 s |
| `hardware_tests/test_navigation.py::test_warnings_clear_all` | passed | 23.36 s |
| `hardware_tests/test_navigation.py::test_cleared_condition_reraised` | passed | 16.25 s |
| `hardware_tests/test_navigation.py::test_manual_display_looks_right` | skipped | 0.00 s |
| `hardware_tests/test_navigation.py::test_manual_real_keys_navigate` | skipped | 0.00 s |
| `hardware_tests/test_oss_licences.py::test_service_registered` | passed | 44.02 s |
| `hardware_tests/test_oss_licences.py::test_firmware_and_source` | passed | 3.45 s |
| `hardware_tests/test_oss_licences.py::test_core_rows` | passed | 3.13 s |
| `hardware_tests/test_oss_licences.py::test_every_linked_component_listed` | passed | 3.09 s |
| `hardware_tests/test_oss_licences.py::test_licence_values` | passed | 2.90 s |
| `hardware_tests/test_oss_licences.py::test_application_acknowledgements` | passed | 2.82 s |
| `hardware_tests/test_scpi_application.py::test_application_commands` | error | 27.43 s |
| `hardware_tests/test_scpi_application.py::test_numeric_suffix` | error | 16.53 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_table_full-SCPI command table full: TFULl:N\\d+]` | passed | 1.45 s |
| `hardware_tests/test_scpi_application.py::test_command_table_limits[scpi_collision-SCPI command hash collision or duplicate: TCOLlisionA:]` | passed | 2.27 s |
| `hardware_tests/test_scpi_common.py::test_idn` | error | 25.68 s |
| `hardware_tests/test_scpi_common.py::test_rst` | error | 28.72 s |
| `hardware_tests/test_scpi_common.py::test_cls` | error | 16.82 s |
| `hardware_tests/test_scpi_common.py::test_esr_ese` | error | 23.11 s |
| `hardware_tests/test_scpi_common.py::test_stb_sre` | error | 18.26 s |
| `hardware_tests/test_scpi_common.py::test_opc_wai` | error | 17.26 s |
| `hardware_tests/test_scpi_common.py::test_tst` | error | 17.61 s |
| `hardware_tests/test_scpi_common.py::test_pyvisa_asrl` | error | 18.84 s |
| `hardware_tests/test_scpi_diag.py::test_diag_locked` | error | 20.03 s |
| `hardware_tests/test_scpi_diag.py::test_diag_warning` | error | 18.81 s |
| `hardware_tests/test_scpi_diag.py::test_diag_fatal` | error | 17.03 s |
| `hardware_tests/test_scpi_diag.py::test_diag_hang_watchdog` | failed | 24.35 s |
| `hardware_tests/test_scpi_docs.py::test_every_command_documented` | failed | 18.12 s |
| `hardware_tests/test_scpi_docs.py::test_application_commands_documented` | error | 26.03 s |
| `hardware_tests/test_scpi_docs.py::test_worked_examples_accepted` | failed | 38.02 s |
| `hardware_tests/test_scpi_gte.py::test_service_catalog` | error | 28.82 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_catalog` | error | 20.25 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_read` | error | 16.86 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_set` | error | 20.41 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-105--222]` | error | 16.44 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-12--224]` | error | 16.61 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[gain-9.0--221]` | error | 17.50 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-abc--104]` | error | 16.38 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[count-"20"--104]` | error | 16.43 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-GTE2--104]` | error | 17.27 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[name-"xxxxxxxxxxxxxxxxx"--222]` | error | 16.45 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-BOGUS--224]` | error | 17.08 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[mode-MIN--224]` | error | 16.52 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_errors[nope-1--224]` | error | 16.74 s |
| `hardware_tests/test_scpi_gte.py::test_unknown_service` | error | 16.69 s |
| `hardware_tests/test_scpi_gte.py::test_secret_parameter` | error | 17.05 s |
| `hardware_tests/test_scpi_gte.py::test_parameter_defaults` | error | 17.70 s |
| `hardware_tests/test_scpi_gte.py::test_restart_required` | error | 16.52 s |
| `hardware_tests/test_scpi_gte.py::test_status_values` | error | 16.51 s |
| `hardware_tests/test_scpi_gte.py::test_log_level_over_scpi` | error | 16.65 s |
| `hardware_tests/test_scpi_parser.py::test_long_short_case` | error | 17.53 s |
| `hardware_tests/test_scpi_parser.py::test_compound_commands` | error | 16.42 s |
| `hardware_tests/test_scpi_parser.py::test_quoted_strings` | error | 16.37 s |
| `hardware_tests/test_scpi_parser.py::test_terminators` | error | 16.55 s |
| `hardware_tests/test_scpi_parser.py::test_pipelined_lines` | error | 19.30 s |
| `hardware_tests/test_scpi_parser.py::test_split_line` | error | 16.48 s |
| `hardware_tests/test_scpi_parser.py::test_undefined_header` | error | 17.79 s |
| `hardware_tests/test_scpi_parser.py::test_overlong_line` | error | 16.72 s |
| `hardware_tests/test_scpi_session.py::test_needs_dtr` | error | 16.87 s |
| `hardware_tests/test_scpi_session.py::test_release_and_reopen` | error | 16.46 s |
| `hardware_tests/test_scpi_system.py::test_syst_vers` | error | 16.60 s |
| `hardware_tests/test_scpi_system.py::test_error_queue` | error | 16.83 s |
| `hardware_tests/test_scpi_system.py::test_error_queue_overflow` | error | 17.30 s |
| `hardware_tests/test_scpi_system.py::test_warning_in_error_queue` | error | 16.53 s |
| `hardware_tests/test_scpi_system.py::test_ques_warning_bit` | error | 16.51 s |
| `hardware_tests/test_scpi_system.py::test_oper_register` | error | 17.62 s |
| `hardware_tests/test_scpi_system.py::test_enable_queries` | error | 16.79 s |
| `hardware_tests/test_scpi_system.py::test_stat_pres` | error | 16.41 s |
| `hardware_tests/test_scpi_system.py::test_syst_reboot` | failed | 24.71 s |
| `hardware_tests/test_scpi_system.py::test_factory_reset` | failed | 17.31 s |
| `hardware_tests/test_usb_device.py::test_enumerates_core` | failed | 26.81 s |
| `hardware_tests/test_usb_device.py::test_enumerates_application` | error | 36.61 s |
| `hardware_tests/test_usb_device.py::test_reenumerates_after_reset` | failed | 15.42 s |
| `hardware_tests/test_usb_device.py::test_cdc_soak` | error | 16.64 s |
