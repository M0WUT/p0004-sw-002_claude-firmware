"""The Service framework (Build: Service framework, issue #42), driven through the test
Application.

The tests drive it over SCPI (see conftest.scpi_board). What the firmware logs, what it
does during boot and what it does once a Fatal Error has stopped SCPI is read from the
debug UART, and the LED from GPIO registers over SWD.
"""

import re
import time

import pytest

from conftest import (
    BOOT_RE,
    TEST_ENV,
    TEST_RAM_ENV,
    disturb_cycle_counter,
    openocd,
    reopen,
)
from test_scpi_diag import check_stacks

pytestmark = [pytest.mark.hardware, pytest.mark.basic1]

LOG_RE = re.compile(
    r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3})\t\[([A-Za-z_]+)\]\s*\t"
    r"(DEBUG|INFO|WARNING|ERROR|CRITICAL)\t(\d*)\t(.*)$"
)
GPIOA_ODR = 0x58020014


def log_lines(uart):
    """[(host_time, timestamp, source, level, code, message)] for every log-format
    line."""
    out = []
    for t, line in list(uart.lines):
        m = LOG_RE.match(line)
        if m:
            out.append((t, m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)))
    return out


def ts_ms(ts: str) -> int:
    """Milliseconds since 1970-01-01T00:00:00.000 for a timestamp from the first day
    after boot."""
    m = re.match(r"1970-01-01T(\d\d):(\d\d):(\d\d)\.(\d{3})$", ts)
    assert m, f"unexpected timestamp {ts}"
    h, mi, s, ms = map(int, m.groups())
    return ((h * 60 + mi) * 60 + s) * 1000 + ms


def slope(xs, ys):
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum(
        (x - mx) ** 2 for x in xs
    )


def led() -> tuple[bool, bool, bool]:
    """(red, green, blue) as driven on PA10/PA8/PA9 (active low), read over SWD."""
    out = openocd(f'init; echo "ODR=[read_memory {GPIOA_ODR:#x} 32 1]"; shutdown')
    m = re.search(r"ODR=(\S+)", out)
    assert m, f"GPIOA ODR not read over SWD:\n{out[-1000:]}"
    odr = int(m.group(1), 0)
    return not odr & (1 << 10), not odr & (1 << 8), not odr & (1 << 9)


def led_samples(
    count: int, interval_ms: int
) -> list[tuple[float, tuple[bool, bool, bool]]]:
    out = openocd(
        f"init; for {{set i 0}} {{$i < {count}}} {{incr i}} {{ "
        f'echo "ODR=[read_memory {GPIOA_ODR:#x} 32 1] T=[clock milliseconds]"; '
        f"sleep {interval_ms} }}; shutdown",
        timeout=count * interval_ms / 1000 + 30,
    )
    res = []
    for m in re.finditer(r"ODR=(\S+) T=(\d+)", out):
        odr = int(m.group(1), 0)
        res.append(
            (
                int(m.group(2)) / 1000,
                (not odr & (1 << 10), not odr & (1 << 8), not odr & (1 << 9)),
            )
        )
    return res


# ---------------------------------------------------------------------------- lifecycle


def test_initialise_order(run_scenario):
    """Every Service initialises in registration order before the scheduler starts; no
    tick before."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"\[APPLICATION_TEST\].*\ttick 2$", 3)
    lines = [m for _, m in [(t, line) for t, line in list(u.lines)]]
    idx = {}
    for i, line in enumerate(lines):
        for name in ("CORE", "TEST_AUX", "APPLICATION_TEST"):
            if re.search(rf"\[{name}\]\s*\tINFO\t\tInitialising$", line):
                idx[name] = i
        if line.endswith("starting the scheduler"):
            idx["scheduler"] = i
        if "first_tick" not in idx and re.search(r"\t(aux )?tick 1$", line):
            idx["first_tick"] = i
    assert (
        idx["CORE"]
        < idx["TEST_AUX"]
        < idx["APPLICATION_TEST"]
        < idx["scheduler"]
        < idx["first_tick"]
    ), idx


def test_tick_periods(run_scenario):
    """Services tick at their declared periods (100 ms and 250 ms) within ±1 %, by the
    host clock."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"\ttick 2$", 3)
    time.sleep(10.5)
    for regex, period in (
        (r"\[APPLICATION_TEST\].*\ttick (\d+)$", 0.100),
        (r"\[TEST_AUX\].*\taux tick (\d+)$", 0.250),
    ):
        hits = u.lines_matching(regex)
        ns = [int(m.group(1)) for _, m in hits]
        assert len(ns) > 10.0 / period * 0.9, f"too few ticks for {regex}"
        assert ns == list(range(ns[0], ns[0] + len(ns))), "ticks not consecutive"
        s = slope(ns, [t for t, _ in hits])
        assert (
            abs(s - period) / period < 0.01
        ), f"{regex}: period {s * 1000:.2f} ms, expected {period * 1000:.0f} ms"


def test_application_base(run_scenario):
    """The Application derives from ApplicationService and is registered. With no
    Instrument Board fitted there is nothing to validate, so its
    validate_instrument_board() is not called (issue #45)."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"\[ServiceHelper\].*\tApplication: APPLICATION_TEST$", 3)
    u.wait_for(r"starting the scheduler$", 5)
    assert "validate_instrument_board called" not in u.text
    assert "Instrument Board accepted" not in u.text


# ------------------------------------------------------------------ Config Parameters


def test_config_printed_at_boot(run_scenario):
    """Each Service prints its Config Parameters at boot, with units; secrets are
    masked."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"starting the scheduler$", 3)
    app = [m for _, _, src, _, _, m in log_lines(u) if src == "APPLICATION_TEST"]
    for expected in [
        "  Log level (logLevel): INFO",
        "  Count (count): 10",
        "  Gain (gain): 1.5 dB",
        "  Enabled (enabled): ON",
        "  Name (name): GTE",
        "  Mode (mode): SLOW",
        "  Password (password): ****",
        "  Channels (channels): 4 [reset]",
    ]:
        assert expected in app, f'missing "{expected}" in {app}'
    assert any(
        m == "  Log level (logLevel): INFO"
        for _, _, src, _, _, m in log_lines(u)
        if src == "CORE"
    )
    assert "hunter2" not in u.text, "a secret was printed"


def test_too_many_config_params_fatal(run_scenario, uart):
    """A Service declaring more Config Parameters than the limit (32, issue #75)
    is a Fatal Error at boot naming it, rather than a parameter silently
    dropped."""
    with pytest.raises(pytest.fail.Exception):
        run_scenario("too_many_params")  # stops before APPLICATION_TEST starts
    uart.wait_for(
        r"\[ServiceHelper\]\s*\tERROR\t40\tToo many Config Parameters: "
        r"TEST_PARAMS declares 33, the limit is 32$",
        2,
    )


# --------------------------------------------------------------------- logging and time


def test_log_line_format(run_scenario):
    """Every log line is: timestamp, [Service], severity, Error Code (or blank),
    message."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"\ttick 5$", 3)
    raw = [line for _, line in list(u.lines) if line.strip()]
    boot = next(i for i, line in enumerate(raw) if re.match(BOOT_RE, line))
    body = [line for line in raw[boot:] if not line.startswith("GTE ")]
    assert len(body) > 20
    bad = [line for line in body if not LOG_RE.match(line)]
    assert not bad, f"lines not in log format: {bad[:5]}"


def test_log_levels(scpi, uart):
    """Per-Service Log levels, set over SCPI, filter messages on the UART; Helpers
    follow CORE; changes apply at once."""
    time.sleep(1)
    scpi.set_parameter("CORE", "logLevel", "DEBUG")
    time.sleep(1.5)
    scpi.set_parameter("TEST_AUX", "logLevel", "WARNING")
    time.sleep(1.5)
    # TEST_AUX's own confirmation is INFO, which its new level hides, so CORE's next
    # change marks the place.
    scpi.set_parameter("CORE", "logLevel", "INFO")
    uart.wait_for(r"\[CORE\].*\tConfig logLevel = INFO: accepted$", 2)
    time.sleep(1.5)
    lines = log_lines(uart)

    def core_change(level: str) -> int:
        want = f"Config logLevel = {level}: accepted"
        return next(
            i for i, ln in enumerate(lines) if ln[2] == "CORE" and ln[5] == want
        )

    to_debug, to_info = core_change("DEBUG"), core_change("INFO")
    helper_debug = [
        i for i, ln in enumerate(lines) if ln[2] == "Watchdog" and ln[3] == "DEBUG"
    ]
    assert helper_debug, "Helper DEBUG lines never appeared after CORE went to DEBUG"
    assert min(helper_debug) > to_debug, "Helper DEBUG lines while CORE was at INFO"
    assert max(helper_debug) < to_info, "Helper DEBUG lines after CORE went to INFO"
    assert not [
        ln for ln in lines if ln[2] == "TEST_AUX" and ln[3] == "DEBUG"
    ], "TEST_AUX DEBUG lines at level INFO"
    aux_ticks = [
        i
        for i, ln in enumerate(lines)
        if ln[2] == "TEST_AUX" and ln[5].startswith("aux tick")
    ]
    assert min(aux_ticks) < to_debug
    assert (
        max(aux_ticks) < to_info
    ), "TEST_AUX INFO lines after its level went to WARNING"
    last_tick = lines[max(aux_ticks)][0]
    assert lines[to_info][0] - last_tick > 1, "its level didn't apply at once"


def test_time_from_boot(run_scenario):
    """Timestamps start at 1970-01-01T00:00:00 at boot and track real time within 0.5
    %."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"\ttick 2$", 3)
    time.sleep(10)
    lines = [
        (t, ts)
        for t, ts, src, _, _, m in log_lines(u)
        if src == "APPLICATION_TEST" and m.startswith("tick ")
    ]
    assert (
        ts_ms(lines[0][1]) < 3000
    ), f"first tick at {lines[0][1]}, expected within 3 s of boot"
    s = slope([ts_ms(ts) / 1000 for _, ts in lines], [t for t, _ in lines])
    assert abs(s - 1) < 0.005, f"device clock runs at {s:.4f} x real time"


# ------------------------------------------------------------- Warnings and Error Codes


def test_error_code_numbering(scpi, uart):
    """Codes are 100 x (ServiceId + 1) + n with the header's message and severity, in
    the error queue and on the UART."""
    scpi.write('TEST:WARN 1,"first"')
    assert scpi.errors() == [(100 * (13 + 1) + 1, "Test warning 1: first")]
    uart.wait_for(r"\[APPLICATION_TEST\]\s*\tWARNING\t1401\tTest warning 1: first$", 2)


def test_warning_raise(scpi, uart):
    """A raise logs code, message and supplementary text, sets QUEStionable bit 9, and
    turns the LED amber."""
    assert not scpi.warnings_active()
    assert led() == (False, False, False), "LED not off before any Warning"
    scpi.warn(1)
    uart.wait_for(r"\[APPLICATION_TEST\]\s*\tWARNING\t1401\tTest warning 1: bench$", 2)
    assert scpi.warnings_active()
    assert led() == (True, True, False), "LED not amber with a Warning active"


def test_warning_update_in_place(scpi, uart):
    """Raising an active code again updates it, with no new entry: one clear leaves
    none active."""
    scpi.warn(1, text="first")
    scpi.warn(1, text="second")
    uart.wait_for(r"\tINFO\t1401\tWarning updated \(already active\)$", 2)
    scpi.ok("TEST:WARN:CLE 1")
    assert not scpi.warnings_active(), "a second entry for the same code"


def test_warning_clear(scpi, uart):
    """Clearing by code removes only that one; with none left the LED goes off."""
    scpi.warn(1, 2)
    scpi.ok("TEST:WARN:CLE 1")
    uart.wait_for(r"\tINFO\t1401\tWarning cleared$", 2)
    assert scpi.warnings_active()
    assert led() == (True, True, False), "LED not amber with a Warning still active"
    scpi.ok("TEST:WARN:CLE 2")
    uart.wait_for(r"\tINFO\t1402\tWarning cleared$", 2)
    assert not scpi.warnings_active()
    assert led() == (False, False, False), "LED not off once all Warnings cleared"


def stop(scpi, command: str):
    """Send a command that ends in a Fatal Error or a hang: SCPI stops answering."""
    scpi.check_queue_at_end = False
    scpi.write(command)


def test_nine_warnings_fatal(scpi, uart):
    """A 9th active Warning is a Fatal Error."""
    scpi.warn(*range(1, 9))
    stop(scpi, 'TEST:WARN 9,"bench"')
    uart.wait_for(
        r"\[CORE\]\s*\tERROR\t101\tMore than 8 Warnings active: new Warning 1409$", 5
    )


# ------------------------------------------------------------------------- Fatal Errors


def test_fatal_error(scpi, uart):
    """Printed with code and Service, repeated every 2 s, other tasks stop, red LED
    blinks at 0.5 Hz,
    and the board never reboots (10 s > the 4 s IWDG timeout, so the fatal loop feeds
    it).
    """
    u = uart
    stop(scpi, "TEST:FAT")
    u.wait_for(r"\[APPLICATION_TEST\]\s*\tERROR\t1450\tTest fatal error: boom$", 5)
    t0 = time.time()
    samples = led_samples(16, 250)
    time.sleep(max(0, 10.5 - (time.time() - t0)))
    lines = [line for _, line in list(u.lines)]
    fatal_at = next(i for i, ln in enumerate(lines) if "\tTest fatal error: boom" in ln)
    first_after = fatal_at + 1
    after = lines[first_after:]
    assert not [ln for ln in after if re.match(BOOT_RE, ln)], "the board rebooted"
    assert not [
        ln for ln in after if re.search(r"\t(aux )?tick \d+$", ln)
    ], "other tasks kept running"
    repeats = u.lines_matching(r"^FATAL .*\tTest fatal error: boom$")
    assert 4 <= len(repeats) <= 6, f"{len(repeats)} repeats in 10 s"
    gaps = [b[0] - a[0] for a, b in zip(repeats, repeats[1:])]
    assert all(1.8 < g < 2.2 for g in gaps), f"repeat gaps {gaps}"
    assert all(
        not g and not b for _, (r, g, b) in samples
    ), "green or blue lit in the fatal loop"
    reds = [r for _, (r, _, _) in samples]
    assert any(reds) and not all(reds), f"red not blinking: {reds}"
    changes = [
        samples[i][0]
        for i in range(1, len(samples))
        if samples[i][1][0] != samples[i - 1][1][0]
    ]
    gaps = [b - a for a, b in zip(changes, changes[1:])]
    assert gaps and all(
        0.75 < g < 1.25 for g in gaps
    ), f"red toggles every {gaps} s, expected 1 s (0.5 Hz)"


def test_fatal_clock_ignores_debugger(scpi, uart):
    """A debugger that moves, resets and stops the cycle counter doesn't change the
    Fatal Error loop's timing: the UART line still repeats every 2 s."""
    u = uart
    stop(scpi, "TEST:FAT")
    u.wait_for(r"^FATAL .*\tTest fatal error: boom$", 10)
    steps = "; ".join([disturb_cycle_counter(1000)] * 12)
    openocd(f"init; {steps}; shutdown")
    assert not u.lines_matching(BOOT_RE)[1:], "the board rebooted"
    repeats = u.lines_matching(r"^FATAL .*\tTest fatal error: boom$")
    gaps = [b[0] - a[0] for a, b in zip(repeats, repeats[1:])]
    assert len(gaps) >= 5 and all(1.8 < g < 2.2 for g in gaps), f"repeat gaps {gaps}"


def test_stack_overflow_fatal(scpi, uart):
    """An overflowing task is a Fatal Error naming its Service."""
    stop(scpi, "TEST:STAC")
    uart.wait_for(r"\[CORE\]\s*\tERROR\t102\tTask stack overflow: TEST_AUX$", 8)


# ----------------------------------------------------------------------------- watchdog


def test_watchdog_quiet_when_healthy(run_scenario):
    """20 s of normal running, no reset."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    time.sleep(20)
    assert len(u.lines_matching(BOOT_RE)) == 1, "the board reset"
    ticks = u.lines_matching(r"\[APPLICATION_TEST\].*\ttick (\d+)$")
    assert int(ticks[-1][1].group(1)) > 190


MISS_RE = (
    r"\[Watchdog\]\s*\tERROR\t\t{} missed its check-in: (\d+) ms since its last "
    r"\(deadline (\d+) ms\); resetting$"
)
CPU_RE = r"\[Watchdog\]\s*\tERROR\t\tCPU over the last (\d+) ms: (.*)$"


def cpu_shares(text: str) -> list[tuple[str, int]]:
    return [(n, int(p)) for n, p in re.findall(r"(\S+) (\d+)%", text)]


@pytest.mark.watchdog_miss
def test_watchdog_resets_hung_task(scpi_board, uart):
    """Real EEPROM (the record needs it): a task that stops checking in resets the
    board. The supervisor logs how long since its last check-in and which tasks had
    the CPU (issue #60). The next boot reports a watchdog reset and logs the Service
    and how late it was, and raises a Warning naming it, which is first in the error
    queue."""
    s = scpi_board(env=TEST_ENV)
    uart.clear()
    stop(s, "TEST:HANG")
    uart.wait_for(r"\[TEST_AUX\].*\tHanging on purpose$", 5)
    t0 = time.time()
    m = uart.wait_for(MISS_RE.format("TEST_AUX"), 4)
    assert 2000 < int(m.group(1)) < 2600 and m.group(2) == "2000"
    cpu = uart.wait_for(CPU_RE, 1)
    assert 1500 <= int(cpu.group(1)) <= 2100
    assert cpu_shares(cpu.group(2)), cpu.group(0)
    uart.wait_for(BOOT_RE, 8)
    assert time.time() - t0 < 8
    s = reopen(uart, s)
    try:
        uart.wait_for(r"^GTE reset reason=watchdog$", 1)
        uart.wait_for(
            r"\[CORE\]\s*\tINFO\t\tLast reset: watchdog, Service TEST_AUX$", 1
        )
        uart.wait_for(
            r"\[CORE\]\s*\tINFO\t\tLate at the reset \(ms since check-in\): "
            r"TEST_AUX 2\d{3}$",
            1,
        )
        assert s.errors() == [
            (105, "Recovered from a watchdog reset: Service TEST_AUX")
        ]
        assert s.warnings_active()
    finally:
        s.close()


@pytest.mark.watchdog_miss
def test_watchdog_miss_recovers(scpi_board, uart):
    """Issue #60: a priority-2 task that keeps the CPU for 3 s makes the priority-1
    tasks late. The supervisor names each one with how late, and the hog as having
    the CPU; when they all check in again it logs the recovery and doesn't reset, and
    no stack has come near its end. The
    next boot, after an unrelated restart, reports a recovered miss naming them, not a
    watchdog reset, and raises no Warning."""
    s = scpi_board(env=TEST_ENV, unlock=True)
    uart.clear()
    s.ok("TEST:HOG 3000")
    m = uart.wait_for(MISS_RE.format("OSS_LICENCES"), 4)
    assert 2000 < int(m.group(1)) < 2600
    cpu = uart.wait_for(CPU_RE, 1)
    shares = cpu_shares(cpu.group(2))
    assert shares[0][0] == "hog" and shares[0][1] >= 50, shares
    rec = uart.wait_for(
        r"\[Watchdog\]\s*\tWARNING\t\tEvery task checked in again (\d+) ms after "
        r"the first miss; not resetting$",
        3,
    )
    assert int(rec.group(1)) < 1500
    assert not re.search(r"^GTE boot", uart.text, re.M)
    late = [mm.group(1) for _, mm in uart.lines_matching(r"\t(\w+) missed its check")]
    assert "TEST_AUX" not in late and "APPLICATION_TEST" not in late, late
    check_stacks(s)  # the supervisor's, after logging a miss and the CPU shares
    s.write("SYST:REB")
    s = reopen(uart, s)
    try:
        uart.wait_for(r"^GTE reset reason=software$", 1)
        uart.wait_for(
            r"\[CORE\]\s*\tWARNING\t\tBefore the last \(software\) reset, tasks "
            r"were late for the watchdog, then recovered \(ms since check-in\): "
            r".*OSS_LICENCES 2\d{3}(,|$)",
            2,
        )
        assert "Last reset: watchdog" not in uart.text
        assert s.errors() == []
    finally:
        s.close()


@pytest.mark.watchdog_miss
def test_watchdog_miss_open_at_restart(scpi_board, uart):
    """Issue #60's signature: tasks are late when SYST:REB restarts the board, before
    the watchdog would. The next boot says the reset was software and which tasks
    were late, and doesn't raise "Recovered from a watchdog reset"."""
    s = scpi_board(env=TEST_ENV)
    uart.clear()
    s.ok("TEST:HOG 6000")
    uart.wait_for(MISS_RE.format("OSS_LICENCES"), 4)
    s.write("SYST:REB")
    s = reopen(uart, s)
    try:
        uart.wait_for(r"^GTE reset reason=software$", 1)
        uart.wait_for(
            r"\[CORE\]\s*\tWARNING\t\tBefore the last \(software\) reset, tasks "
            r"were late for the watchdog \(ms since check-in\): "
            r".*OSS_LICENCES 2\d{3}(,|$)",
            2,
        )
        assert "Last reset: watchdog" not in uart.text
        assert s.errors() == []
    finally:
        s.close()


def test_watchdog_frozen_under_debugger(run_scenario):
    """Halting the core over SWD for 6 s (longer than the 4 s timeout) causes no
    reset."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"\ttick 5$", 3)
    openocd("init; halt; sleep 6000; resume; shutdown", timeout=30)
    n_before = len(u.lines_matching(r"\ttick \d+$"))
    time.sleep(5)
    assert len(u.lines_matching(BOOT_RE)) == 1, "the board reset while halted"
    assert len(u.lines_matching(r"\ttick \d+$")) > n_before + 20, "ticks did not resume"
