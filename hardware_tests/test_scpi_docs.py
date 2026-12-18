"""Every SCPI command is documented in a /** @scpi */ block, and every block is a
registered command (issue #44). The registered list comes from the firmware itself
(DIAG:COMM:CAT?)."""

import re
from pathlib import Path

import pytest

from conftest import ENV, REPO
from test_scpi_gte import KEYWORDS

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1]

BLOCK = re.compile(r"/\*\*\s*@scpi\b(.*?)\*/", re.S)
KEY = re.compile(r"^\s*\*?\s*([a-z]+):\s*(.*)$")
# Examples that would stop or restart the device.
DESTRUCTIVE = (
    "DIAG:FAT",
    "DIAG:HANG",
    "SYST:REB",
    "SYST:SEC",
    "SYST:GTE:STOR:FORM ",
    "SYST:UPD:INST",
)


def blocks(paths: list[Path]) -> list[dict[str, list[str]]]:
    out = []
    for p in paths:
        for m in BLOCK.finditer(p.read_text()):
            fields: dict[str, list[str]] = {}
            for line in m.group(1).splitlines():
                k = KEY.match(line)
                if k:
                    fields.setdefault(k.group(1), []).append(k.group(2).strip())
            out.append(fields)
    return out


def expand(header: str) -> set[str]:
    """SYSTem:ERRor[:NEXT]? -> {SYSTem:ERRor?, SYSTem:ERRor:NEXT?}"""
    m = re.search(r"\[([^\]]*)\]", header)
    if not m:
        return {header}
    start, end = m.span()
    head, tail = header[:start], header[end:]
    return expand(head + tail) | expand(head + m.group(1) + tail)


def documented(paths: list[Path]) -> set[str]:
    headers: set[str] = set()
    for b in blocks(paths):
        query = b.get("form", ["set"])[0] == "query"
        h = (b.get("syntax") or b["command"])[0].split()[0]
        if query and not h.endswith("?"):
            h += "?"
        headers |= expand(h)
    return headers


def for_services(headers: set[str], s) -> set[str]:
    """A header with <service> in it is registered once for each Service there is."""
    out: set[str] = set()
    for name in re.findall(r'"([^"]*)"', s.query("SYST:GTE:CAT?")):
        out |= {h.replace("<service>", KEYWORDS[name][0]) for h in headers}
    return out


def core_sources() -> list[Path]:
    files = [p for d in ("lib", "src") for p in (REPO / d).rglob("*") if p.is_file()]
    return [p for p in files if p.suffix in (".h", ".hpp", ".c", ".cc", ".cpp")]


def app_sources() -> list[Path]:
    return sorted((REPO / "hardware_tests/apps/test").glob("*.cc"))


def registered(s) -> set[str]:
    reply = s.query("DIAG:COMM:CAT?")
    headers = re.findall(r'"([^"]*)"', reply)
    assert len(headers) == len(set(headers)), "a header registered twice"
    return set(headers)


def test_every_command_documented(scpi_board):
    """Lists every SCPI command the Core firmware registers (DIAG:COMM:CAT?) and every
    /** @scpi */ block in Core's source: each registered command is documented, and each
    documented command is registered."""
    s = scpi_board(env=ENV, unlock=True)
    reg, doc = registered(s), for_services(documented(core_sources()), s)
    assert not reg - doc, f"registered but not documented: {sorted(reg - doc)}"
    assert not doc - reg, f"documented but not registered: {sorted(doc - reg)}"


def test_application_commands_documented(scpi_diag):
    """With the test Application running, lists every SCPI command registered
    (DIAG:COMM:CAT?): they are exactly the commands documented in Core's and the
    Application's /** @scpi */ blocks."""
    reg = registered(scpi_diag)
    doc = documented(core_sources()) | documented(app_sources())
    doc = for_services(doc, scpi_diag)
    assert not reg - doc, f"registered but not documented: {sorted(reg - doc)}"
    assert not doc - reg, f"documented but not registered: {sorted(doc - reg)}"


def test_example_shape():
    """Reads every example in the /** @scpi */ blocks, with no board needed: each is
    "command | explanation", or "query | response | explanation" for a query, as the
    SCPI manual generator needs."""
    for b in blocks(core_sources() + app_sources()):
        for e in b.get("example", []):
            parts = [p.strip() for p in e.split("|")]
            assert len(parts) == (3 if "?" in parts[0] else 2) and all(parts), e


def test_errors_shape():
    """Reads every errors: line in the /** @scpi */ blocks, with no board needed: each
    is a comma-separated list of error codes, none repeated and nothing else, as the
    SCPI manual generator needs.

    When an error happens is said in details: instead."""
    for b in blocks(core_sources() + app_sources()):
        for line in b.get("errors", []):
            codes = [c.strip() for c in line.split(",")]
            assert all(re.fullmatch(r"-?\d+", c) for c in codes), line
            assert len(codes) == len(set(codes)), f"a code listed twice: {line}"


def test_worked_examples_accepted(scpi_board):
    """Sends every example command in Core's /** @scpi */ blocks to the board, except
    those that would stop or restart it: none gives a command error (-100 to -199).
    Responses aren't compared, as the examples describe another Instrument."""
    s = scpi_board(env=ENV, unlock=True)
    examples = [e for b in blocks(core_sources()) for e in b.get("example", [])]
    assert len(examples) > 20
    for e in examples:
        cmd = e.split("|")[0].strip()
        if cmd.startswith(DESTRUCTIVE):
            continue
        if "?" in cmd:
            s.query(cmd)
        else:
            s.write(cmd)
        bad = [x for x in s.errors() if -200 < x[0] <= -100]
        assert not bad, f"{cmd!r}: {bad}"
    s.write('DIAG:WARN:CLE;SYST:GTE:PAR:DEF "CORE";*CLS')
