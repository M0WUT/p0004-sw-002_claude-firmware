"""An Update's Trial and Rollback (issue #94; the map is #92): what rolls back, what
the old firmware then shows, and what doesn't roll back. The board and its images are
in update_bench.py."""

import re
import time

import pytest

from gte_fixtures import TEST_ENV, build_cached, openocd
from storage_common import USB, storage
from update_bench import (
    OFFER_B,
    APP,
    CORE,
    HANG,
    HANG_ADDR,
    MIGRATED_RE,
    WARNING_RE,
    banks,
    banks_swapped,
    bench,
    image,
    version,
)
from update_common import UPDATE_ENV, UPDATE_V2_ENV, UPDATE_VERSION

__all__ = ["banks", "bench", "storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.core2, pytest.mark.test_app]


def install_b(bench, env: str = UPDATE_ENV):
    """A, with fresh config, then v99.0.0 from the USB stick, into its Trial."""
    bench.start()
    bench.put(USB, {"T-B.bin": image(env)})
    bench.wait_offer(OFFER_B)
    s = bench.install()
    assert bench.boot_version() == UPDATE_VERSION
    return s


def assert_rolled_back(bench, why: str):
    """A runs again from bank 1, with Warning 109 naming v99.0.0 and why, and doesn't
    offer v99.0.0 any more."""
    assert bench.boot_version() == version(TEST_ENV)
    assert not banks_swapped()
    assert bench.uart.lines_matching(WARNING_RE + re.escape(f"{UPDATE_VERSION}: {why}"))
    assert bench.rollback_errors == [
        (109, f"Update failed its Trial and was rolled back: {UPDATE_VERSION}: {why}")
    ]
    assert bench.s.status(CORE, "rolledBackVersion") == f'"{UPDATE_VERSION}"'
    assert bench.s.status(CORE, "activeWarnings") == "1"
    time.sleep(2)
    assert bench.offered() == "None"


def test_refused_during_trial(bench):
    """Installs v99.0.0, then asks to install it again during its Trial: refused until
    the Trial ends."""
    install_b(bench)
    bench.refused("SYST:UPD:INST", "Trial")


def test_fatal_error_rolls_back(bench):
    """Raises a Fatal Error during v99.0.0's Trial: after 10 s on the Fatal Error
    screen GTE rolls back to the old firmware, which raises Warning 109 naming v99.0.0
    and Fatal Error 107, and no longer offers v99.0.0."""
    s = install_b(bench)
    s.write('DIAG:FAT "during the Trial"')
    s.check_queue_at_end = False
    bench.uart.wait_for(r"Fatal Error during the Trial", 10)
    bench.uart.wait_for(r"Rolling back", 30)
    [(raised, _)] = bench.uart.lines_matching(r"Fatal Error during the Trial")[-1:]
    [(rolling, _)] = bench.uart.lines_matching(r"Rolling back")[-1:]
    assert rolling - raised >= 9.5, "the Fatal Error was up for 10 s first"
    bench.rolled_back(r"Rolling back", 1)
    assert_rolled_back(bench, "Fatal Error 107")


@pytest.mark.watchdog_miss
def test_hang_rolls_back(bench):
    """Makes the SCPI task hang during v99.0.0's Trial: the watchdog resets the board,
    and GTE rolls back to the old firmware, with Warning 109 naming the watchdog
    reset."""
    s = install_b(bench)
    s.write("DIAG:HANG")
    s.check_queue_at_end = False
    bench.rolled_back(r"Watchdog reset during the Trial: rolling back", 30)
    assert_rolled_back(bench, "watchdog reset")


@pytest.mark.watchdog_miss
def test_hang_before_services_start(bench):
    """Has v99.0.0 hang in its Application's Initialise, before the usual watchdog
    starts: the start-up watchdog resets it within about 32 s, and GTE rolls back to
    the old firmware."""
    bench.start()
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    openocd(f"init; mww {HANG_ADDR:#x} {HANG:#x}; shutdown")
    bench.uart.clear()
    bench.s.check_queue_at_end = False
    bench.s.ok("SYST:UPD:INST")
    bench.uart.wait_for(r"Hanging in Initialise on purpose", 60)
    bench.rolled_back(r"Watchdog reset during the Trial: rolling back", 45)
    assert_rolled_back(bench, "watchdog reset")


def test_three_restarts_roll_back(bench):
    """Restarts v99.0.0 twice during its Trial, and it carries on; the third restart
    rolls back to the old firmware, with Warning 109 naming the restarts."""
    s = install_b(bench)
    for start in (2, 3):
        bench.uart.clear()
        s.write("SYST:REB")
        s = bench.restarted()
        assert bench.boot_version() == UPDATE_VERSION
        assert bench.uart.lines_matching(rf"Trial of {UPDATE_VERSION}: start {start} ")
        assert bench.state().startswith("Trial: ")
    bench.uart.clear()
    s.write("SYST:REB")
    s.check_queue_at_end = False
    bench.rolled_back(r"Restarted 3 times during the Trial: rolling back", 30)
    assert_rolled_back(bench, "restarted 3 times")


def test_migration_rolled_back(bench):
    """Sets the count to 35, installs v99.0.0 with config version 2, which migrates
    the config, and raises a Fatal Error in its Trial: the old firmware loads its own
    version 1 config with no Fatal Error, and the count is still 35."""
    bench.start()
    bench.s.set_parameter(APP, "count", "35")
    bench.put(USB, {"T-B.bin": image(UPDATE_V2_ENV)})
    bench.wait_offer(OFFER_B)
    s = bench.install()
    assert bench.uart.lines_matching(MIGRATED_RE)
    s.write('DIAG:FAT "during the Trial"')
    s.check_queue_at_end = False
    bench.rolled_back(r"Rolling back", 30)
    assert not bench.uart.lines_matching(r"No config migration")
    assert bench.s.parameter(APP, "count") == "35"
    assert_rolled_back(bench, "Fatal Error 107")


def test_fatal_error_after_trial(bench):
    """Lets v99.0.0's Trial pass, then raises a Fatal Error: it stays on the Fatal
    Error screen for 15 s with no Rollback, and after a reset GTE starts v99.0.0
    again."""
    s = install_b(bench)
    bench.trial_passes()
    bench.uart.clear()
    s.write('DIAG:FAT "after the Trial"')
    s.check_queue_at_end = False
    bench.uart.wait_for(r"Engineering test Fatal Error", 5)
    time.sleep(15)
    assert not bench.uart.lines_matching(r"Rolling back|GTE boot env=")
    s = bench.reset()
    assert bench.boot_version() == UPDATE_VERSION
    assert bench.state() == "None"
    assert s.status(CORE, "rolledBackVersion") == '"None"'


@pytest.mark.parametrize("env", [TEST_ENV, UPDATE_ENV], ids=["old", "same"])
def test_flashing_is_not_an_update(bench, env):
    """Flashes an ELF over the STLINK during v99.0.0's Trial: it starts with no Trial
    and no Warning, and a count set then survives a restart, as the config is saved
    at once.

    | Case | Flashed |
    |---|---|
    | old | the old firmware |
    | same | v99.0.0 itself |

    An ELF has no CRC in its image details (only the .bin is stamped), which is how
    GTE tells v99.0.0 flashed from v99.0.0 installed."""
    install_b(bench)
    bench.uart.clear()
    bench.s.check_queue_at_end = False
    out = openocd(
        f"init; program {build_cached(env).elf} verify reset exit", timeout=180
    )
    assert "Verified OK" in out
    s = bench.restarted()
    assert bench.boot_version() == version(env)
    assert bench.uart.lines_matching(r"Another image was flashed during a Trial")
    assert bench.state() == "None"
    assert s.status(CORE, "activeWarnings") == "0"
    s.set_parameter(APP, "count", "10")
    bench.uart.clear()
    s.write("SYST:REB")
    s = bench.restarted()
    assert s.parameter(APP, "count") == "10"


def test_power_lost_during_trial(bench):
    """Resets the board 30 s into v99.0.0's Trial: it starts again as start 2 of 3,
    a count of 45 set then is saved once the Trial passes, and it survives a
    restart."""
    install_b(bench)
    time.sleep(30)
    s = bench.reset()
    assert bench.boot_version() == UPDATE_VERSION
    assert bench.uart.lines_matching(rf"Trial of {UPDATE_VERSION}: start 2 of 3")
    s.set_parameter(APP, "count", "45")
    bench.trial_passes()
    bench.uart.clear()
    s.write("SYST:REB")
    s = bench.restarted()
    assert bench.boot_version() == UPDATE_VERSION
    assert s.parameter(APP, "count") == "45"
