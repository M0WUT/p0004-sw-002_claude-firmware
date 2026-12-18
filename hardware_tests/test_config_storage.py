"""Config storage (Build: config storage, issue #43): sw-001's EEPROM format,
migrations, the blank/corrupt prompts, Factory Reset and the last-reset record.

The tests run on the real EEPROM. Writes are kept to a few bytes: the firmware
writes only bytes that change, and pytest damages or resets the store through
"config actions" that the test Application applies before config loads. pytest
reads the firmware's RAM copy of the config area over SWD to check the format.
Values are set and read back over SCPI; the prompts, the power-on keys and the
boot-time Fatal Errors come before SCPI, so they are read from the UART.
"""

import re
import time

import pytest

from gte_fixtures import (
    APP as APP_NAME,
    BOOT_RE,
    PROMPT_RE,
    SCENARIOS,
    TEST_ENV,
    TEST_RAM_ENV,
    TEST_V2_ENV,
    TEST_V3GAP_ENV,
    build_cached,
    hold_keys,
    openocd,
    read_config_image,
    reset_with,
)

pytestmark = [pytest.mark.hardware, pytest.mark.core1, pytest.mark.test_app]

CORE, NETWORK, DISPLAY, UI, USB_DEVICE, SCPI = 0, 1, 3, 4, 8, 10
WEB, THERMAL, POWER, STORAGE, USB_HOST = 2, 5, 6, 7, 9
HOME_ASSISTANT, APP, AUX, OSS_LICENCES = 11, 13, 14, 16
KEY1, KEY4 = 1 << 0, 1 << 3


# --------------------------------------------- independent model of the format


def crc8(data: bytes) -> int:
    """sw-001's CRC8 (RobTillaart CRC8(7, 0, 0x55))."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc ^ 0x55


def le16(b: bytes, at: int) -> int:
    return b[at] | (b[at + 1] << 8)


def parse(img: bytes) -> dict[int, tuple[int, int, bytes]]:
    """{service id: (base address, version, data)}, checking every CRC."""
    assert img[:3] == b"LID", f"no LID header: {img[:4].hex()}"
    n = img[3]
    end = 4 + 2 * n
    assert crc8(img[:end]) == img[end], "allocation table CRC"
    blocks = {}
    for sid in range(n):
        base = le16(img, 4 + 2 * sid)
        if base == 0xFFFF:
            continue
        total = le16(img, base)
        crc_at = base + total - 1
        data_at = base + 3
        assert crc8(img[base:crc_at]) == img[crc_at], f"block CRC, Service {sid}"
        blocks[sid] = (base, img[base + 2], img[data_at:crc_at])
    return blocks


def image(env: str = TEST_ENV) -> bytes:
    return read_config_image(build_cached(env))


def set_values(scpi_board, env: str = TEST_ENV, config: str | None = "fresh") -> None:
    """Set some values over SCPI, in two Services, and end the session."""
    s = scpi_board(env=env, config=config)
    s.set_parameter(APP_NAME, "count", "20")
    s.set_parameter(APP_NAME, "gain", "3.0")
    s.set_parameter(APP_NAME, "name", '"PERSIST"')
    s.set_parameter("TEST_AUX", "rate", "9")
    s.set_parameter("TEST_AUX", "logLevel", "WARNING")
    s.finish()


def count(s) -> str:
    return s.parameter(APP_NAME, "count")


def wait_started(u):
    u.wait_for(r"starting the scheduler$", 5)


# ------------------------------------------------------------------- storage


def test_values_persist(scpi_board):
    """With the real EEPROM, sets values in two Services over SCPI (including a log
    level) and resets the board: every value reads back the same, through config blocks
    that span EEPROM pages and start mid-page.

    Config storage is from issue #43."""
    set_values(scpi_board)
    s = scpi_board(env=TEST_ENV, config=None)
    assert count(s) == "20"
    assert s.parameter(APP_NAME, "gain") == "3.0"
    assert s.parameter(APP_NAME, "name") == '"PERSIST"'
    assert s.parameter("TEST_AUX", "rate") == "9"
    assert s.parameter("TEST_AUX", "logLevel") == "WARNING"


def test_format_matches_sw001(scpi_board):
    """Sets values, resets, and reads the stored config over SWD (as re-read from the
    chip at boot): its layout follows docs/eeprom.md, checked by a separate model in the
    test, with every CRC right and the values where they should be."""
    set_values(scpi_board)
    scpi_board(env=TEST_ENV, config=None)
    blocks = parse(image())
    assert {CORE, APP, AUX} <= set(blocks)
    _, version, data = blocks[APP]
    assert version == 1
    assert data[0] == 1, "base header format byte"
    assert data[1] == 1, "Log level INFO"
    assert int.from_bytes(data[2:6], "little") == 20, "count"
    _, _, aux = blocks[AUX]
    assert aux[1] == 2, "TEST_AUX Log level WARNING"
    assert int.from_bytes(aux[2:6], "little") == 9, "rate"


def test_block_grows_and_shifts(scpi_board):
    """Stores values, then boots firmware whose TEST_AUX block is 40 bytes bigger: the
    block grows, a block after it moves up by 40 bytes, and every value reads back the
    same."""
    set_values(scpi_board)
    before = parse(image())
    s = scpi_board(env=TEST_V2_ENV, config=None)
    after = parse(image(TEST_V2_ENV))
    assert len(after[AUX][2]) == len(before[AUX][2]) + 40, "TEST_AUX did not grow"
    if before[APP][0] > before[AUX][0]:
        assert after[APP][0] == before[APP][0] + 40, "APPLICATION_TEST not shifted"
    assert count(s) == "20"
    assert s.parameter("TEST_AUX", "rate") == "9"


def test_eeprom_full_fatal(run_scenario, uart):
    """Boots a test scenario whose config is too big for the EEPROM: the board stops
    with Fatal Error 20 "Config EEPROM full", naming the Service (TEST_BIG)."""
    with pytest.raises(pytest.fail.Exception):
        run_scenario("eeprom_full")  # never reaches "Test scenario"
    uart.wait_for(r"\[ConfigStorage\]\s*\tERROR\t20\tConfig EEPROM full: TEST_BIG$", 2)


def test_stale_block_ignored(scpi_board, run_scenario):
    """Stores values, then boots the test Application without its TEST_AUX Service:
    TEST_AUX's block stays in the EEPROM, ignored.

    Until #99 this booted with no Application at all, leaving the Application's block
    stale too; there is no firmware without an Application now."""
    set_values(scpi_board)
    u = run_scenario("no_aux", config=None)
    wait_started(u)
    blocks = parse(image())
    assert AUX in blocks, "the stale block was removed"


# ----------------------------------------------------------------- migration


def test_migration_chain(scpi_board):
    """Stores version 1 config, then boots firmware whose blocks are version 2: each
    block goes through its 1 to 2 migration step (offset becomes 2 x count, a tag is
    set) and is saved as version 2."""
    set_values(scpi_board)
    s = scpi_board(env=TEST_V2_ENV, config=None)
    assert s.parameter(APP_NAME, "offset") == "40", "1->2 hook sets 2 x count"
    assert s.parameter("TEST_AUX", "tag") == '"MIGRATED"', "TEST_AUX 1->2 hook"
    assert parse(image(TEST_V2_ENV))[APP][1] == 2, "migrated block saved at v2"


def test_missing_migration_fatal(run_scenario, uart):
    """Stores version 1 config, then boots firmware with no 1 to 2 migration step: the
    board stops with Fatal Error 21, naming the Service and how to fix it (hold Soft
    Keys 1 and 4 at power-on to Factory Reset)."""
    u = run_scenario("normal")
    wait_started(u)
    with pytest.raises(pytest.fail.Exception):
        run_scenario("normal", env=TEST_V3GAP_ENV, config=None)
    uart.wait_for(
        r"\[APPLICATION_TEST\]\s*\tERROR\t21\tNo config migration \(hold Soft Keys "
        r"1\+4 for 5 s at power-on to Factory Reset\): APPLICATION_TEST v1->v2$",
        3,
    )


def test_downgrade_fatal(run_scenario, uart):
    """Stores version 2 config, then boots version 1 firmware: the board stops with
    Fatal Error 21 saying the stored version is 2 and the firmware's 1."""
    u = run_scenario("normal", env=TEST_V2_ENV)
    wait_started(u)
    with pytest.raises(pytest.fail.Exception):
        run_scenario("normal", config=None)
    uart.wait_for(
        r"\tERROR\t21\tNo config migration .*: \w+ stored v2, firmware v1$", 3
    )


# ------------------------------------------------------ blank and corrupt data


def boot_to_prompt(scpi_board, uart, action: str) -> None:
    """Store values (set_values), then reset with the store damaged, into the
    prompt."""
    set_values(scpi_board)
    uart.clear()
    reset_with(SCENARIOS["normal"], config_action=action)
    uart.wait_for(BOOT_RE, 5)
    uart.wait_for(PROMPT_RE, 3)


def test_blank_prompt(scpi_board, uart):
    """Boots with a blank EEPROM and watches the UART for 10 s: the boot stops before
    any Service, the "Blank EEPROM detected" prompt repeats every 2 s, and the board
    doesn't reset; holding Soft Key 4 for 3 s carries on."""
    boot_to_prompt(scpi_board, uart, "blank")
    time.sleep(10)
    prompts = uart.lines_matching(
        r"\[ConfigStorage\]\s*\tERROR\t\tBlank EEPROM detected\. Initialise with "
        r"defaults\? Hold Soft Key 4 for 3 s to confirm\.$"
    )
    assert 5 <= len(prompts) <= 7, f"{len(prompts)} prompts in ~10 s"
    gaps = [b[0] - a[0] for a, b in zip(prompts, prompts[1:])]
    assert all(1.8 < g < 2.3 for g in gaps), gaps
    assert not uart.lines_matching(r"starting the scheduler")
    assert len(uart.lines_matching(BOOT_RE)) == 1, "the board reset"
    hold_keys(KEY4)  # leave the board initialised for the next test
    uart.wait_for(r"Soft Key 4 held for 3 s: re-initialising$", 6)
    hold_keys(0)


def test_corrupt_block_prompt(scpi_board, uart):
    """Boots with TEST_AUX's block corrupted: the prompt says TEST_AUX's config is
    corrupt (CRC failed) and how to reset it, and holding Soft Key 4 for 3 s does so."""
    boot_to_prompt(scpi_board, uart, "corrupt_aux")
    uart.wait_for(
        r"\[ConfigStorage\]\s*\tERROR\t\tConfig for TEST_AUX corrupt \(CRC failed\)\. "
        r"Hold Soft Key 4 for 3 s to reset TEST_AUX to defaults\.$",
        2,
    )
    hold_keys(KEY4)
    uart.wait_for(r"Soft Key 4 held for 3 s: re-initialising$", 6)
    hold_keys(0)


def test_corrupt_table_prompt(scpi_board, uart):
    """Boots with the allocation table corrupted: the prompt says the table is corrupt
    (CRC failed), and holding Soft Key 4 for 3 s re-initialises."""
    boot_to_prompt(scpi_board, uart, "corrupt_table")
    uart.wait_for(r"\tConfig allocation table corrupt \(CRC failed\)\.", 2)
    hold_keys(KEY4)
    uart.wait_for(r"Soft Key 4 held for 3 s: re-initialising$", 6)
    hold_keys(0)


def test_hold_key4_reinitialises(scpi_board, scpi_attach, uart):
    """Boots with TEST_AUX's block corrupted and holds Soft Key 4, first for 1.5 s, then
    3 s: the short hold does nothing; the long one resets TEST_AUX alone to its
    defaults, and the Application keeps its stored values."""
    boot_to_prompt(scpi_board, uart, "corrupt_aux")
    hold_keys(KEY4)
    time.sleep(1.5)
    hold_keys(0)
    time.sleep(2.5)
    assert not uart.lines_matching(r"re-initialising"), "a 1.5 s hold re-initialised"
    hold_keys(KEY4)
    uart.wait_for(r"Soft Key 4 held for 3 s: re-initialising$", 6)
    hold_keys(0)
    uart.wait_for(r"\[TEST_AUX\].*\tConfig reset to defaults$", 3)
    s = scpi_attach()
    assert s.parameter("TEST_AUX", "rate") == "5"
    assert s.parameter("TEST_AUX", "logLevel") == "INFO"
    assert count(s) == "20"


# ------------------------------------------------------------- Factory Reset


def test_factory_reset_cancelled(scpi_board, scpi_attach, uart):
    """Stores values, then holds Soft Keys 1 and 4 at reset for only 3 s: the UART says
    to keep holding for 5 s, then that the Factory Reset is cancelled, and the board
    starts with its stored values."""
    set_values(scpi_board)
    uart.clear()
    reset_with(SCENARIOS["normal"], keys=KEY1 | KEY4)
    uart.wait_for(r"keep holding for 5 s to Factory Reset$", 3)
    time.sleep(3)
    hold_keys(0)
    uart.wait_for(r"Factory Reset cancelled \(keys released\)$", 2)
    assert count(scpi_attach()) == "20"


def test_factory_reset_keys_at_power_on(scpi_board, uart):
    """Stores values, then holds Soft Keys 1 and 4 at reset for 5 s, booting without
    the TEST_AUX Service: the Factory Reset sets everything to defaults, removes the
    block of TEST_AUX, no longer registered, and restarts."""
    set_values(scpi_board)

    # Without TEST_AUX, afterwards only Core's own Services (CORE, NETWORK, WEB,
    # DISPLAY, UI, THERMAL, POWER, STORAGE, USB_HOST, USB_DEVICE, SCPI,
    # HOME_ASSISTANT, OSS_LICENCES) and the Application have blocks, so TEST_AUX's
    # block was reclaimed.
    uart.clear()
    reset_with(SCENARIOS["no_aux"], keys=KEY1 | KEY4)
    uart.wait_for(r"Factory Reset done; restarting$", 8)
    hold_keys(0)
    uart.wait_for(rf"(?s)Factory Reset done.*Test scenario {SCENARIOS['no_aux']}\b", 5)
    uart.wait_for(r"(?s)Factory Reset done.*starting the scheduler", 5)
    blocks = parse(image())
    assert set(blocks) == {
        CORE,
        DISPLAY,
        UI,
        THERMAL,
        POWER,
        NETWORK,
        STORAGE,
        USB_HOST,
        WEB,
        USB_DEVICE,
        SCPI,
        HOME_ASSISTANT,
        OSS_LICENCES,
        APP,
    }, f"blocks after Factory Reset: {sorted(blocks)}"

    assert count(scpi_board(env=TEST_ENV, config=None)) == "10"


def test_factory_reset_before_config_load(run_scenario, uart):
    """Boots firmware whose missing migration stops the boot with Fatal Error 21, then
    holds Soft Keys 1 and 4 at reset: the Factory Reset still works, and the board then
    boots without the error."""
    u = run_scenario("normal")
    wait_started(u)
    with pytest.raises(pytest.fail.Exception):
        run_scenario("normal", env=TEST_V3GAP_ENV, config=None)
    uart.wait_for(r"\tERROR\t21\t", 3)
    uart.clear()
    reset_with(SCENARIOS["normal"], keys=KEY1 | KEY4)
    uart.wait_for(r"Factory Reset done; restarting$", 8)
    hold_keys(0)
    uart.wait_for(r"(?s)Factory Reset done.*starting the scheduler", 8)
    assert not uart.lines_matching(r"\tERROR\t21\t")


# ------------------------------------------- RAM-only build, MAC, last-reset record


def test_debug_eeprom_is_ram_only(scpi_board, uart):
    """Boots the DEBUG_EEPROM build, sets values and resets: the boot says the config is
    in RAM only, there is no prompt on a fresh board, and the values are lost at the
    reset."""
    set_values(scpi_board, env=TEST_RAM_ENV, config=None)
    uart.wait_for(r"DEBUG_EEPROM: config is in RAM only, lost at every reset$", 2)
    s = scpi_board(env=TEST_RAM_ENV, config=None)
    assert count(s) == "10"
    assert not uart.lines_matching(PROMPT_RE)


def test_mac_untouched(scpi_board, scpi_attach, uart):
    """Reads the MAC address over SCPI, does a Factory Reset (Soft Keys 1 and 4 at
    reset) and reads it again: it is the same."""
    s = scpi_board(env=TEST_ENV)
    before = s.status("NETWORK", "mac")
    assert re.fullmatch(r'"[0-9A-F]{2}(:[0-9A-F]{2}){5}"', before), before
    s.finish()
    uart.clear()
    reset_with(SCENARIOS["normal"], keys=KEY1 | KEY4)
    uart.wait_for(r"Factory Reset done; restarting$", 8)
    hold_keys(0)
    uart.wait_for(r"(?s)Factory Reset done.*GTE boot env=", 5)
    uart.trim_before_last(BOOT_RE)
    assert scpi_attach().status("NETWORK", "mac") == before


def test_fatal_record_logged_next_boot(scpi_board, run_scenario, uart):
    """Causes a Fatal Error over SCPI (TEST:FAT), then boots twice: the first boot logs
    "Last Fatal Error: 1450 Test fatal error: boom (APPLICATION_TEST)" from CORE, and
    the second doesn't."""
    s = scpi_board(env=TEST_ENV)
    s.check_queue_at_end = False
    s.write("TEST:FAT")
    uart.wait_for(r"\tERROR\t1450\tTest fatal error: boom$", 5)
    time.sleep(0.5)
    expected = (
        r"\[CORE\]\s*\tINFO\t\tLast Fatal Error: 1450 Test fatal error: boom "
        r"\(APPLICATION_TEST\)$"
    )
    u = run_scenario("normal", config=None)
    assert u.lines_matching(expected), "record not logged"
    u = run_scenario("normal", config=None)
    assert not u.lines_matching(expected), "record logged twice"


# ----------------------------------------------------------------- Soft Keys

GPIOE_MODER, GPIOE_PUPDR = 0x58021000, 0x5802100C
SOFT_KEY_PINS = (10, 12, 9, 14)  # Soft Keys 1-4: PE10, PE12, PE9, PE14


def test_soft_key_pins(run_scenario):
    """Reads GPIOE's registers over SWD: the four Soft Key pins (PE10, PE12, PE9, PE14)
    are inputs with pull-ups."""
    u = run_scenario("normal")
    wait_started(u)
    out = openocd(
        f'init; echo "M=[read_memory {GPIOE_MODER:#x} 32 1] '
        f'P=[read_memory {GPIOE_PUPDR:#x} 32 1]"; shutdown'
    )
    m = re.search(r"M=(\S+) P=(\S+)", out)
    assert m, out
    moder, pupdr = int(m.group(1), 0), int(m.group(2), 0)
    for pin in SOFT_KEY_PINS:
        assert (moder >> (2 * pin)) & 3 == 0, f"PE{pin} not an input"
        assert (pupdr >> (2 * pin)) & 3 == 1, f"PE{pin} has no pull-up"


@pytest.mark.manual
def test_real_soft_keys(run_scenario):
    """A person presses and releases Soft Keys 1 to 4 in turn when asked: each press and
    release is logged on the UART."""
    u = run_scenario("normal")
    wait_started(u)
    for key in range(1, 5):
        print(f"\n>>> Press and release Soft Key {key} (left to right)")
        u.wait_for(rf"\[SoftKeys\].*\tSoft Key {key} pressed$", 30)
        u.wait_for(rf"\[SoftKeys\].*\tSoft Key {key} released$", 30)
