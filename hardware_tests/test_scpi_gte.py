"""The generic tree SYSTem:GTE (issue #44): Services, Config Parameters and Status
Values over SCPI, through the same checks as every other interface."""

import re
import time

import pytest

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1]

APP = '"APPLICATION_TEST"'


def par(s, name: str, extra: str = "") -> str:
    return s.query(f'SYST:GTE:PAR? {APP},"{name}"{extra}')


@pytest.mark.test_app
def test_service_catalog(scpi):
    """Sends SYST:GTE:CAT?: it lists exactly the registered Services, quoted and in
    upper case, in ServiceId order.

    The SYSTem:GTE tree is from issue #44."""
    assert scpi.query("SYST:GTE:CAT?") == (
        '"CORE","NETWORK","WEB","DISPLAY","UI","THERMAL","POWER",'
        '"STORAGE","USB_DEVICE","USB_HOST","SCPI","HOME_ASSISTANT",'
        '"APPLICATION_TEST","TEST_AUX","OSS_LICENCES"'
    )


@pytest.mark.test_app
def test_parameter_catalog(scpi):
    """Lists Config Parameters over SCPI (SYST:GTE:PAR:CAT?): CORE has "logLevel",
    "powerOnCount" and the Primary clock's two, the test Application has its ten in
    order, and an unknown Service gets no reply and error -224."""
    assert scpi.query('SYST:GTE:PAR:CAT? "CORE"') == (
        '"logLevel","powerOnCount","primaryUtcOffset","primaryAutoBst"'
    )
    assert scpi.query(f"SYST:GTE:PAR:CAT? {APP}") == (
        '"logLevel","count","gain","enabled","name","mode","password",'
        '"channels","address","colour"'
    )
    scpi.write('SYST:GTE:PAR:CAT? "NOPE"')
    assert scpi.no_reply()
    assert scpi.expect_error(-224)[1].startswith("Illegal parameter value")


@pytest.mark.test_app
def test_parameter_read(scpi):
    """Reads one test Application Config Parameter of each type over SCPI, and the
    minimum, maximum and default of the numeric ones: each reads its default (count 10,
    gain 1.5, enabled 1, name "GTE", mode SLOW, address 192.168.1.10, colour
    "#03A9F4", Channel Colour 2; count 0 to 100, gain 0.0 to 10.0), and CORE's logLevel
    reads INFO."""
    assert par(scpi, "count") == "10"
    assert par(scpi, "gain") == "1.5"
    assert par(scpi, "enabled") == "1"
    assert par(scpi, "name") == '"GTE"'
    assert par(scpi, "mode") == "SLOW"
    assert par(scpi, "address") == "192.168.1.10"
    assert par(scpi, "colour") == '"#03A9F4"'
    assert [par(scpi, "count", f",{x}") for x in ("MIN", "MAX", "DEF")] == [
        "0",
        "100",
        "10",
    ]
    assert [par(scpi, "gain", f",{x}") for x in ("MIN", "MAX", "DEF")] == [
        "0.0",
        "10.0",
        "1.5",
    ]
    assert scpi.query('SYST:GTE:PAR? "CORE","logLevel"') == "INFO"


@pytest.mark.test_app
def test_parameter_set(scpi, uart):
    """Sets test Application Config Parameters over SCPI: a valid value applies at once
    (its side effect logged on the UART), choices take any case, booleans take ON, OFF,
    1 and 0, numbers take MIN, MAX and DEF, an IP address is accepted, and a colour
    "#3f51b5" in lower case reads back "#3F51B5"."""
    scpi.ok(f'SYST:GTE:PAR {APP},"count",20')
    uart.wait_for(r"\[APPLICATION_TEST\].*Config count = 20: accepted", 2)
    uart.wait_for(r"\[APPLICATION_TEST\].*Side effect for count", 2)
    assert par(scpi, "count") == "20"
    scpi.ok(f'SYST:GTE:PAR {APP},"mode",fast')
    assert par(scpi, "mode") == "FAST"
    for value, want in (("OFF", "0"), ("ON", "1"), ("0", "0"), ("1", "1")):
        scpi.ok(f'SYST:GTE:PAR {APP},"enabled",{value}')
        assert par(scpi, "enabled") == want, value
    for value, want in (("MIN", "0"), ("MAX", "100"), ("DEF", "10")):
        scpi.ok(f'SYST:GTE:PAR {APP},"count",{value}')
        assert par(scpi, "count") == want, value
    scpi.ok(f'SYST:GTE:PAR {APP},"address",10.0.0.2')
    assert par(scpi, "address") == "10.0.0.2"
    scpi.ok(f'SYST:GTE:PAR {APP},"colour","#3f51b5"')
    assert par(scpi, "colour") == '"#3F51B5"'


@pytest.mark.test_app
@pytest.mark.parametrize(
    "name, value, code, info",
    [
        ("count", "105", -222, "Out of range 0 to 100"),
        ("count", "12", -224, "Must be a multiple of 5 from 0"),
        # the Service's own rule (Enabled is ON)
        ("gain", "9.0", -221, "Gain above 8 dB needs Enabled OFF"),
        ("count", "abc", -104, None),  # wrong type
        ("count", '"20"', -104, None),  # a number must not be quoted
        ("name", "GTE2", -104, None),  # text must be quoted
        ("name", '"' + "x" * 17 + '"', -222, None),  # text too long (16 max)
        ("mode", "BOGUS", -224, None),  # not an allowed name
        ("mode", "MIN", -224, None),  # MIN on a non-numeric parameter
        ("nope", "1", -224, None),  # unknown parameter
    ],
    ids=[
        "count-high",
        "count-step",
        "gain-high",
        "count-text",
        "count-quoted",
        "name-unquoted",
        "name-17",
        "mode-bad",
        "mode-min",
        "unknown",
    ],
)
def test_parameter_errors(scpi, name, value, code, info):
    """Sets a test Application Config Parameter to a bad value over SCPI: the error
    queue gets the error below, with the reason where there is one, and no parameter
    changes.

    | Case | Parameter | Value sent | Error | Why it is bad |
    |---|---|---|---|---|
    | count-high | count | 105 | -222 Out of range 0 to 100 | count runs 0 to 100 |
    | count-step | count | 12 | -224 Must be a multiple of 5 from 0 | step is 5 |
    | gain-high | gain | 9.0 | -221 Gain above 8 dB needs Enabled OFF | enabled is ON |
    | count-text | count | abc | -104 | not a number |
    | count-quoted | count | "20" | -104 | a number must not be quoted |
    | name-unquoted | name | GTE2 | -104 | text must be quoted |
    | name-17 | name | 17 letters, quoted | -222 | name holds 16 at most |
    | mode-bad | mode | BOGUS | -224 | not one of mode's choices |
    | mode-min | mode | MIN | -224 | MIN is only for numbers |
    | unknown | nope | 1 | -224 | no such parameter |

    The errors are those agreed in open question 7."""
    before = scpi.query(f"SYST:GTE:PAR:CAT? {APP}")
    values = {p.strip('"'): par(scpi, p.strip('"')) for p in before.split(",")[:6]}
    scpi.write(f'SYST:GTE:PAR {APP},"{name}",{value}')
    err = scpi.expect_error(code)
    if info:
        assert err[1].endswith(f"; {info}"), err
    assert {p: par(scpi, p) for p in values} == values


def colour_refused(scpi, value: str, code: int = -224):
    """Sets the test Application's colour to `value`: refused with `code`, and the
    colour unchanged."""
    before = par(scpi, "colour")
    scpi.write(f'SYST:GTE:PAR {APP},"colour",{value}')
    err = scpi.expect_error(code)
    if code == -224:
        assert err[1].endswith("; Not a colour: #RRGGBB in hex"), err
    assert par(scpi, "colour") == before


@pytest.mark.test_app
@pytest.mark.parametrize(
    "value",
    ['"#E1970Z"', '"#G1970C"', '"#E1 70C"', '"#-1970C"', '"#E197.C"'],
    ids=["z", "g", "space", "minus", "point"],
)
def test_colour_invalid_characters(scpi, value):
    """Sets the test Application's colour Config Parameter over SCPI to a quoted string
    of the right shape, # and six characters, one of which isn't a hex digit: it gives
    -224 "Not a colour: #RRGGBB in hex" and the colour doesn't change.

    | Case | Value sent | The character that isn't hex |
    |---|---|---|
    | z | "#E1970Z" | Z, last |
    | g | "#G1970C" | G, first |
    | space | "#E1 70C" | a space |
    | minus | "#-1970C" | a minus sign |
    | point | "#E197.C" | a full stop |

    Issue #90 asked for this explicitly: a colour checked only as text would take
    "#E1970Z"."""
    colour_refused(scpi, value)


@pytest.mark.test_app
@pytest.mark.parametrize(
    "value, code",
    [
        ('"#FFF"', -224),
        ('"#E1970C0"', -224),
        ('"E1970C"', -224),
        ('"orange"', -224),
        ('""', -224),
        ("ORANGE", -104),
    ],
    ids=["short", "long", "no-hash", "name", "empty", "unquoted"],
)
def test_colour_wrong_format(scpi, value, code):
    """Sets the test Application's colour Config Parameter over SCPI to something that
    isn't "#RRGGBB": it gives the error below and the colour doesn't change.

    | Case | Value sent | Error | Why it is bad |
    |---|---|---|---|
    | short | "#FFF" | -224 | three hex digits, not six |
    | long | "#E1970C0" | -224 | seven hex digits |
    | no-hash | "E1970C" | -224 | no # |
    | name | "orange" | -224 | a colour name, not hex |
    | empty | "" | -224 | nothing |
    | unquoted | ORANGE | -104 | a colour must be quoted, as text is |"""
    colour_refused(scpi, value, code)


def test_unknown_service(scpi):
    """Sets a Config Parameter of a Service that doesn't exist over SCPI: it gives -224,
    naming the Service."""
    scpi.write('SYST:GTE:PAR "NOPE","count",1')
    assert scpi.expect_error(-224)[1] == "Illegal parameter value; Unknown Service NOPE"


@pytest.mark.test_app
def test_secret_parameter(scpi, uart):
    """Sets the test Application's secret Config Parameter over SCPI, then tries to read
    it: the read is refused with -221 and no reply, and the value appears in no
    response, error or UART line (the UART shows ****)."""
    scpi.ok(f'SYST:GTE:PAR {APP},"password","s3cretValue"')
    scpi.write(f'SYST:GTE:PAR? {APP},"password"')
    assert scpi.no_reply()
    assert scpi.expect_error(-221)[0] == -221
    uart.wait_for(r"Config password = \*\*\*\*: accepted", 2)
    replies = [
        scpi.query(f"SYST:GTE:PAR:CAT? {APP}"),
        scpi.query(f"SYST:GTE:STAT:CAT? {APP}"),
    ]
    scpi.write(f'SYST:GTE:PAR? {APP},"password",DEF')  # not numeric: -224
    replies += [f"{c},{m}" for c, m in scpi.errors()]
    for secret in ("s3cretValue", "hunter2"):
        assert not [r for r in replies if secret in r], "secret in a response"
        assert secret not in uart.text, "secret on the UART"


@pytest.mark.test_app
def test_parameter_defaults(scpi):
    """Changes three of the test Application's Config Parameters (including its log
    level) and one of TEST_AUX's, then sends SYST:GTE:PAR:DEF for the Application: its
    parameters go back to their defaults, and TEST_AUX's stays changed."""
    scpi.ok(f'SYST:GTE:PAR {APP},"count",20')
    scpi.ok(f'SYST:GTE:PAR {APP},"name","CHANGED"')
    scpi.ok(f'SYST:GTE:PAR {APP},"logLevel",WARNING')
    scpi.ok('SYST:GTE:PAR "TEST_AUX","rate",9')
    scpi.ok(f"SYST:GTE:PAR:DEF {APP}")
    assert par(scpi, "count") == "10"
    assert par(scpi, "name") == '"GTE"'
    assert par(scpi, "logLevel") == "INFO"
    assert scpi.query('SYST:GTE:PAR? "TEST_AUX","rate"') == "9"


@pytest.mark.test_app
def test_restart_required(scpi, uart):
    """Sets a Reset-mode Config Parameter (channels) over SCPI: SYST:GTE:RES:REQ? goes
    from 0 to 1, the new value is saved and reads back, and it isn't applied yet (no
    side effect)."""
    assert scpi.query("SYST:GTE:RES:REQ?") == "0"
    scpi.ok(f'SYST:GTE:PAR {APP},"channels",6')
    assert scpi.query("SYST:GTE:RES:REQ?") == "1"
    assert par(scpi, "channels") == "6"
    uart.wait_for(r"Config channels = 6: accepted \(restart required\)", 2)
    assert "Side effect for channels" not in uart.text


@pytest.mark.test_app
def test_status_values(scpi):
    """Lists and reads Status Values over SCPI: the test Application's and CORE's lists
    are as expected, values read exactly (integer bytes, float, 1/0 and quoted text), UI
    has none, and an unknown id gets no reply and -224."""
    assert scpi.query(f"SYST:GTE:STAT:CAT? {APP}") == (
        '"dataUsed","temperature","ready","label","counter","stormA","stormB"'
    )
    q = [f'SYST:GTE:STAT? {APP},"{v}"' for v in ("dataUsed", "temperature")]
    q += [f'SYST:GTE:STAT? {APP},"{v}"' for v in ("ready", "label")]
    assert scpi.query(";".join(q)) == '1288490188;23.5;1;"TEST"'
    assert scpi.query('SYST:GTE:STAT:CAT? "CORE"') == (
        '"instrumentVersion","coreVersion","built","lcdBoard","ioBoard",'
        '"ioBoardRevision","ioBoardSerial","ioBoardFirmware","instrumentBoard",'
        '"instrumentBoardRevision","instrumentBoardSerial","i2cInternal","i2cCn7",'
        '"i2cCn8","heapFree","heapLowest","activeWarnings","timeSource",'
        '"lastTimeSet","primaryOffset","updateState","updateFile",'
        '"rolledBackVersion"'
    )
    assert scpi.query('SYST:GTE:STAT:CAT? "UI"') == '""'
    scpi.write(f'SYST:GTE:STAT? {APP},"nope"')
    assert scpi.no_reply()
    scpi.expect_error(-224)


# Service name -> its keyword in SYST:GTE:<service>:...:LABel? (long form, short form)
KEYWORDS = {
    "CORE": ("CORE", "CORE"),
    "NETWORK": ("NETWork", "NETW"),
    "WEB": ("WEB", "WEB"),
    "DISPLAY": ("DISPlay", "DISP"),
    "UI": ("UI", "UI"),
    "THERMAL": ("THERmal", "THER"),
    "POWER": ("POWer", "POW"),
    "STORAGE": ("STORage", "STOR"),
    "USB_DEVICE": ("USBDevice", "USBD"),
    "USB_HOST": ("USBHost", "USBH"),
    "SCPI": ("SCPI", "SCPI"),
    "HOME_ASSISTANT": ("HOMEassistant", "HOME"),
    "APPLICATION_TEST": ("APPLication", "APPL"),
    "TEST_AUX": ("AUXiliary", "AUX"),
    "OSS_LICENCES": ("OSSlicences", "OSS"),
}


def quoted(reply: str) -> list[str]:
    return re.findall(r'"([^"]*)"', reply)


@pytest.mark.test_app
@pytest.mark.parametrize("tree", ["STAT", "PAR"])
def test_labels_per_service(scpi, tree):
    """Asks each Service for its labels as below by its long and short keyword
    (SYST:GTE:<service>:...:LAB?): both forms give the same list, one label per id in
    the catalogue's order, "" for a Service with none, and the test Application's labels
    are as expected.

    | Case | Labels of |
    |---|---|
    | STAT | Status Values |
    | PAR | Config Parameters |
    """
    services = quoted(scpi.query("SYST:GTE:CAT?"))
    assert services == list(KEYWORDS)
    for service, (long_form, short_form) in KEYWORDS.items():
        reply = scpi.query(f"SYST:GTE:{short_form}:{tree}:LAB?")
        assert scpi.query(f"SYST:GTE:{long_form}:{tree}:LABel?") == reply
        ids = scpi.query(f'SYST:GTE:{tree}:CAT? "{service}"')
        assert len(quoted(reply)) == len(quoted(ids)), service
    assert scpi.query("SYST:GTE:UI:STAT:LAB?") == '""'
    want = {
        "PAR": "Log level,Count,Gain,Enabled,Name,Mode,Password,Channels,Address,"
        "Colour",
        "STAT": "Data used,Temperature,Ready,Label,Counter,Storm A,Storm B",
    }
    got = quoted(scpi.query(f"SYST:GTE:APPL:{tree}:LAB?"))
    assert ",".join(got) == want[tree]


@pytest.mark.test_app
@pytest.mark.parametrize("tree", ["STAT", "PAR"])
def test_labels_all(scpi, tree):
    """Asks for every Service's labels as below at once (SYST:GTE:...:LAB?): the list is
    each Service's own list in turn, in SYST:GTE:CAT?'s order, skipping those with none.

    | Case | Labels of |
    |---|---|
    | STAT | Status Values |
    | PAR | Config Parameters |
    """
    each = [
        scpi.query(f"SYST:GTE:{short_form}:{tree}:LAB?")
        for _, short_form in KEYWORDS.values()
    ]
    want = ",".join(r for r in each if r != '""')
    assert scpi.query(f"SYST:GTE:{tree}:LAB?") == want


def test_label_errors(scpi):
    """Asks for labels of Services the Instrument doesn't have, and with a parameter
    added: the unknown Services give -113 and the parameters -108, with no reply."""
    for cmd, code in (
        ("SYST:GTE:BIG:STAT:LAB?", -113),  # TEST_BIG: other scenarios only
        ("SYST:GTE:NOPE:PAR:LAB?", -113),
        ('SYST:GTE:STAT:LAB? "CORE"', -108),
        ('SYST:GTE:CORE:PAR:LAB? "logLevel"', -108),
    ):
        scpi.write(cmd)
        assert scpi.no_reply(0.3), cmd
        scpi.expect_error(code)


def test_log_level_over_scpi(scpi, uart):
    """Sets CORE's log level to DEBUG over SCPI: CORE's debug lines, absent before,
    appear on the UART at once, and the level reads back as DEBUG."""
    debug = r"\[CORE\]\s*\tDEBUG\t"
    time.sleep(1.5)
    assert not uart.lines_matching(debug), "CORE debug lines before the change"
    scpi.ok('SYST:GTE:PAR "CORE","logLevel",DEBUG')
    uart.wait_for(debug, 1.5)
    assert scpi.query('SYST:GTE:PAR? "CORE","logLevel"') == "DEBUG"
