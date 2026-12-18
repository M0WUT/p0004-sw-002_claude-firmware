"""Installing an Update from a USB stick or SD card (issue #94; the map is #92): what is
offered, the refusals and the second confirmation, and the restart held for Application
Logging or a Pending Operation. The board and its images are in update_bench.py."""

import time

import pytest

import lcd
from gte_fixtures import TEST_ENV
from log_common import Logs
from storage_common import SD, USB, storage
from update_bench import (
    OFFER_B,
    APP,
    CORE,
    MIGRATED_RE,
    banks,
    banks_swapped,
    bench,
    image,
    version,
)
from update_common import (
    UPDATE_ENV,
    UPDATE_V2_ENV,
    UPDATE_VERSION,
    corrupted,
    with_info,
)

__all__ = ["banks", "bench", "storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.core1, pytest.mark.test_app]


def test_good_update(bench):
    """Sets the test Application's count to 35, puts the test Application v99.0.0 on
    the USB stick and installs it: GTE restarts on v99.0.0 from the other bank, its
    Trial passes after 60 s, and the count is still 35 after another restart."""
    s = bench.start()
    s.set_parameter(APP, "count", "35")
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    s = bench.install()
    assert bench.boot_version() == UPDATE_VERSION
    assert banks_swapped()
    assert bench.state().startswith("Trial: ")
    bench.trial_passes()
    assert bench.state() == "None"
    bench.uart.clear()
    s.write("SYST:REB")
    s = bench.restarted()
    assert bench.boot_version() == UPDATE_VERSION
    assert s.parameter(APP, "count") == "35"
    assert s.status(CORE, "rolledBackVersion") == '"None"'


def test_update_from_sd_card(bench):
    """Puts the test Application v99.0.0 on the SD card and installs it: GTE offers
    SD:/T-B.bin, then restarts on v99.0.0 from the other bank, into its Trial."""
    bench.start()
    bench.put(SD, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(f"SD:/T-B.bin {UPDATE_VERSION}")
    bench.install()
    assert bench.boot_version() == UPDATE_VERSION
    assert banks_swapped()
    assert bench.state().startswith("Trial: ")


def test_popup_on_the_lcd(bench):
    """In local operation, puts v99.0.0 on the USB stick: "Update found" pops up on
    the LCD. No closes it and Core's page still offers it; with the stick taken out
    and put back it pops up again, and holding Yes for 3 s installs it."""
    s = bench.start()
    lcd.local_operation(s)
    v = bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    st = lcd.wait_state(lambda st: st.dialog == lcd.CONFIRM, 15, "the pop-up")
    assert st.dialog_text == "Update found"
    assert UPDATE_VERSION in st.dialog_message and "USB stick" in st.dialog_message
    lcd.press(1)  # No
    assert lcd.read_state().dialog == lcd.NO_DIALOG
    assert bench.offered() == OFFER_B
    rows = [r.partition("\t")[0] for r in lcd.goto_page("Core").rows]
    assert f"Install {UPDATE_VERSION}" in rows
    v.detect(False)
    bench.wait_offer("None")
    v.detect(True)
    lcd.wait_state(lambda st: st.dialog == lcd.CONFIRM, 30, "the pop-up again")
    bench.uart.clear()
    lcd.hold_sampling(4, 3400, [3500])  # Yes, held
    bench.restarted()
    assert bench.boot_version() == UPDATE_VERSION


def test_newest_suitable_file_offered(bench):
    """Puts five images on the stick and card: v99.5.0 for another LCD Board, v99.6.0
    for another Instrument, v1.0.0, v99.1.0 and (on the card) v99.2.0: GTE offers
    SD:/T-5.bin, v99.2.0, the newest of those that suit it."""
    b = image(UPDATE_ENV)
    bench.start()
    bench.put(
        USB,
        {
            "T-1.bin": with_info(b, lcd_board="P0004-PCB-001 v2", version="v99.5.0"),
            "T-2.bin": with_info(b, instrument="GTE Other", version="v99.6.0"),
            "T-3.bin": with_info(b, version="v1.0.0"),
            "T-4.bin": with_info(b, version="v99.1.0"),
        },
    )
    bench.wait_offer("USB:/T-4.bin v99.1.0")
    bench.put(SD, {"T-5.bin": with_info(b, version="v99.2.0")})
    bench.wait_offer("SD:/T-5.bin v99.2.0")
    assert bench.s.query("SYST:UPD:FILE?") == '"SD:/T-5.bin","v99.2.0",0'


def test_usable_during_the_copy(bench):
    """Installs v99.0.0 from the USB stick and sends *IDN? throughout the copy: every
    reply comes within 1 s, and the copy's percentage rises."""
    s = bench.start()
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    bench.uart.clear()
    s.ok("SYST:UPD:INST")
    seen, slowest = [], 0.0
    while True:
        t = time.time()
        try:
            state = bench.state()
            assert s.query("*IDN?").startswith("M0WUT,GTE Test,")
        except Exception:  # the restart at the end of the copy
            break
        slowest = max(slowest, time.time() - t)
        if not state.startswith("Copying"):
            if seen:
                break
            continue
        seen.append(int(state.split()[1]))
    assert len(seen) >= 3, f"copy states seen: {seen}"
    assert seen == sorted(seen) and seen[-1] > seen[0]
    assert slowest < 2.0  # one state query and one *IDN?, each well under 1 s
    bench.restarted()
    assert bench.boot_version() == UPDATE_VERSION


def test_migration_saved_only_when_trial_passes(bench):
    """Installs v99.0.0 with config version 2 over version 1, and resets the board
    during the Trial: it migrates the config again, as nothing was saved. Once the
    Trial passes, a restart doesn't migrate it, and the count set first is kept."""
    s = bench.start()
    s.set_parameter(APP, "count", "35")
    bench.put(USB, {"T-B.bin": image(UPDATE_V2_ENV)})
    bench.wait_offer(OFFER_B)
    bench.install()
    assert bench.uart.lines_matching(MIGRATED_RE)
    bench.reset()  # power lost during the Trial
    assert bench.uart.lines_matching(MIGRATED_RE), "migrated again: nothing saved"
    bench.trial_passes()
    bench.uart.clear()
    bench.s.write("SYST:REB")
    s = bench.restarted()
    assert not bench.uart.lines_matching(MIGRATED_RE)
    assert s.parameter(APP, "count") == "35"


def test_change_during_trial_saved(bench):
    """Installs v99.0.0 and sets the count to 45 during its Trial: after the Trial
    passes and GTE restarts, the count is still 45."""
    bench.start()
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    s = bench.install()
    s.set_parameter(APP, "count", "45")
    bench.trial_passes()
    bench.uart.clear()
    s.write("SYST:REB")
    s = bench.restarted()
    assert s.parameter(APP, "count") == "45"


@pytest.mark.parametrize(
    "file_version", ["v98.0.0", UPDATE_VERSION], ids=["older", "same"]
)
def test_second_confirmation(bench, file_version):
    """With v99.0.0 running, puts the version below on the USB stick: it is offered
    as needing confirmation, SYST:UPD:INST alone is refused as a Factory Reset may be
    needed, and with CONFirm it installs and starts that version's Trial.

    The image is v99.0.0's with other image details, so only the Trial line names
    the version on the stick.

    | Case | Version on the stick |
    |---|---|
    | older | v98.0.0 |
    | same | v99.0.0 |"""
    bench.start(UPDATE_ENV)
    bench.put(USB, {"T-O.bin": with_info(image(UPDATE_ENV), version=file_version)})
    bench.wait_offer(f"USB:/T-O.bin {file_version}")
    assert bench.s.query("SYST:UPD:FILE?") == f'"USB:/T-O.bin","{file_version}",1'
    assert lcd.read_state().dialog == lcd.NO_DIALOG  # no pop-up for these
    bench.refused("SYST:UPD:INST", "isn't newer", "Factory Reset")
    bench.install('SYST:UPD:INST "",CONF')
    assert bench.uart.lines_matching(rf"Trial of {file_version}: start 1 of 3")
    assert banks_swapped()


def test_bad_checksum_refused(bench):
    """Puts v99.0.0 with one byte of its code changed on the USB stick and installs
    it: GTE copies it, then refuses it for its checksum (error -200), carries on with
    no restart, and the banks are as they were."""
    bench.start()
    bench.put(USB, {"T-B.bin": corrupted(image(UPDATE_ENV))})
    bench.wait_offer(OFFER_B)
    bench.uart.clear()
    bench.s.ok("SYST:UPD:INST")
    bench.wait_state(lambda st: st.startswith("Refused"), "the refusal")
    assert bench.state() == "Refused: Bad checksum"
    assert bench.s.errors() == [(-200, "Execution error; Update refused: Bad checksum")]
    assert not bench.uart.lines_matching(r"GTE boot env=")
    assert not banks_swapped()


def test_other_board_or_instrument_refused(bench):
    """Puts v99.0.0 made out for LCD Board "P0004-PCB-001 v2", and for Instrument "GTE
    Other", on the USB stick: neither is offered, and naming each to SYST:UPD:INST is
    refused with the reason, even with CONFirm."""
    b = image(UPDATE_ENV)
    bench.start()
    bench.put(
        USB,
        {
            "T-L.bin": with_info(b, lcd_board="P0004-PCB-001 v2"),
            "T-I.bin": with_info(b, instrument="GTE Other"),
        },
    )
    assert bench.offered() == "None"
    bench.refused('SYST:UPD:INST "USB:/T-L.bin"', "another LCD Board")
    bench.refused('SYST:UPD:INST "USB:/T-L.bin",CONF', "another LCD Board")
    bench.refused('SYST:UPD:INST "USB:/T-I.bin",CONF', "another Instrument")
    assert not banks_swapped()


def test_no_suitable_file(bench):
    """Puts a .bin that isn't a GTE image, and one for another LCD Board, on the USB
    stick: nothing is offered, nothing pops up on the LCD, and SYST:UPD:INST is
    refused as there is no Update."""
    s = bench.start()
    lcd.local_operation(s)
    junk = bytes(range(256)) * 3000
    bench.put(
        USB,
        {
            "T-X.bin": junk,
            "T-L.bin": with_info(image(UPDATE_ENV), lcd_board="P0004-PCB-001 v2"),
        },
    )
    assert bench.offered() == "None"
    assert lcd.read_state().dialog == lcd.NO_DIALOG
    bench.refused("SYST:UPD:INST", "No Update found")
    bench.refused('SYST:UPD:INST "USB:/T-X.bin"', "Not a GTE image")


def test_refused_while_logging(bench):
    """Starts Application Logging to the SD card, then asks to install v99.0.0 from
    the USB stick: refused because Application Logging is on."""
    s = bench.start()
    bench.volume(SD)
    logs = Logs(s)
    logs.data_to(SD)
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    logs.start()
    bench.refused("SYST:UPD:INST", "Application Logging is on")
    logs.stop()


def test_refused_during_operation(bench):
    """Starts the test Application's 30 s Pending Operation, then asks to install
    v99.0.0 from the USB stick: refused because a Pending Operation is running."""
    s = bench.start()
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    s.ok("TEST:OPER:STAR 30")
    bench.refused("SYST:UPD:INST", "Pending Operation")
    s.ok("ABOR")


def test_refused_with_pc_access(bench):
    """Puts v99.0.0 on the USB stick, then turns its PC Access on: it is no longer
    offered, and naming it to SYST:UPD:INST is refused because PC Access is on."""
    bench.start()
    v = bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    v.pc_access(True)
    bench.wait_offer("None")
    bench.refused('SYST:UPD:INST "USB:/T-B.bin"', "PC Access is on")


def test_stick_removed_during_copy(bench):
    """Installs v99.0.0 from the USB stick and takes the stick away during the copy:
    the Update is refused with the read error (-200), and GTE carries on with no
    restart."""
    bench.start()
    v = bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    bench.uart.clear()
    bench.s.ok("SYST:UPD:INST")
    bench.wait_state(lambda st: st.startswith("Copying"), "the copy", interval=0.02)
    v.detect(False)
    bench.wait_state(lambda st: st.startswith("Refused"), "the refusal")
    assert bench.state().startswith("Refused: Reading USB:/T-B.bin: ")
    errors = bench.s.errors()
    assert [e[0] for e in errors] == [-200], errors
    assert not bench.uart.lines_matching(r"GTE boot env=")
    assert not banks_swapped()


def test_restart_held_for_logging(bench):
    """Installs v99.0.0 from the USB stick and starts Application Logging during the
    copy: the restart waits ("Held"). When Application Logging stops, "Update ready"
    pops up on the LCD; starting it again before the answer holds the restart again
    and closes the pop-up; when it stops, "Update ready" pops up again, and holding
    Yes installs it."""
    s = bench.start()
    bench.volume(SD)
    logs = Logs(s)
    logs.data_to(SD)
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    lcd.local_operation(s)
    s.ok("SYST:UPD:INST")
    bench.wait_state(lambda st: st.startswith("Copying"), "the copy", interval=0.02)
    logs.start()
    bench.wait_state(lambda st: st.startswith("Held"), "the hold")
    assert bench.state() == "Held: Application Logging is on"
    time.sleep(3)
    assert bench.state() == "Held: Application Logging is on"
    logs.stop()
    st = lcd.wait_state(lambda st: st.dialog == lcd.CONFIRM, 15, "asking again")
    assert st.dialog_text == "Update ready"
    assert bench.state() == f"Ready: {UPDATE_VERSION}"
    logs.start()
    bench.wait_state(lambda st: st.startswith("Held"), "the hold again")
    lcd.wait_state(lambda st: st.dialog == lcd.NO_DIALOG, 5, "the pop-up closed")
    logs.stop()
    st = lcd.wait_state(lambda st: st.dialog == lcd.CONFIRM, 15, "asking again")
    assert st.dialog_text == "Update ready"
    bench.uart.clear()
    lcd.hold_sampling(4, 3400, [3500])  # Yes, held
    bench.restarted()
    assert bench.boot_version() == UPDATE_VERSION


def test_restart_held_for_operation(bench):
    """Installs v99.0.0 from the USB stick and starts a 10 s Pending Operation during
    the copy: the restart waits until it ends, then SYST:UPD:INST installs it."""
    s = bench.start()
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    s.ok("SYST:UPD:INST")
    bench.wait_state(lambda st: st.startswith("Copying"), "the copy", interval=0.02)
    s.ok("TEST:OPER:STAR 10")
    bench.wait_state(lambda st: st.startswith("Held"), "the hold")
    assert bench.state() == "Held: a Pending Operation is running"
    bench.refused("SYST:UPD:INST", "Waiting")
    bench.wait_state(lambda st: st.startswith("Ready"), "the operation's end", 20)
    bench.install()
    assert bench.boot_version() == UPDATE_VERSION


def test_power_lost_during_copy(bench):
    """Installs v99.0.0 from the USB stick and resets the board during the copy: GTE
    starts on the same firmware from the same bank, with no Update and no Warning, and
    installing again works."""
    s = bench.start()
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    s.ok("SYST:UPD:INST")
    bench.wait_state(lambda st: st.startswith("Copying"), "the copy", interval=0.02)
    s = bench.reset()
    assert bench.boot_version() == version(TEST_ENV)
    assert not banks_swapped()
    assert bench.state() == "None"
    assert s.status(CORE, "activeWarnings") == "0"
    bench.wait_offer(OFFER_B)
    bench.install()
    assert bench.boot_version() == UPDATE_VERSION


def test_second_update_from_swapped_bank(bench):
    """Installs v99.0.0, lets its Trial pass, then installs v100.0.0 while running
    from the swapped bank: it copies into the other bank, which runs v100.0.0's
    Trial with the banks as they were at the start.

    v100.0.0 is v99.0.0's image with other image details."""
    bench.start()
    bench.put(USB, {"T-B.bin": image(UPDATE_ENV)})
    bench.wait_offer(OFFER_B)
    bench.install()
    assert banks_swapped()
    bench.trial_passes()
    c = with_info(image(UPDATE_ENV), version="v100.0.0")
    bench.put(USB, {"T-C.bin": c})
    bench.wait_offer("USB:/T-C.bin v100.0.0")
    bench.bank_1_written = True
    bench.install()
    assert bench.uart.lines_matching(r"Trial of v100\.0\.0: start 1 of 3")
    assert not banks_swapped()
