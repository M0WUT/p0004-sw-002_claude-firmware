"""Pending Operations on the web page (issue #72): /api/summary lists them, POST
/api/abort (login needed) tears down those that can be cancelled, and the top bar of
every page shows them in a strip with an Abort button."""

import time

import pytest

from gte_fixtures import product
from net_common import needs_network, wait_for
from storage_common import USB, erasable, storage
from test_operations import TORN_DOWN, op_state
from test_web_pages import Browser, firefox, needs_firefox
from web_common import Web, web

__all__ = ["erasable", "firefox", "storage", "web"]  # fixtures
pytestmark = [
    pytest.mark.hardware,
    pytest.mark.web1,
    needs_network,
    pytest.mark.test_app,
]


def operations(w: Web) -> list[dict]:
    return w.http.read("/api/summary")["operations"]


def test_summary_lists_operations(web, erasable):
    """Starts a 20 s test operation, then Formats the USB stick, reading /api/summary:
    it lists "Test operation" (abortable) with a progress that rises, then "Formatting
    USB stick" (not abortable) after it, and nothing once both have ended. The stick is
    erased."""
    assert operations(web) == []
    web.usb.ok("TEST:OPER:STAR 20")
    first = operations(web)
    time.sleep(2)
    later = operations(web)
    assert len(first) == 1
    assert [(o["name"], o["abortable"]) for o in later] == [("Test operation", True)]
    assert 0 <= first[0]["progress"] < later[0]["progress"] < 100
    v = erasable(USB, web.usb)
    v.start_format()
    ops = operations(web)
    assert [(o["name"], o["abortable"]) for o in ops] == [
        ("Test operation", True),
        ("Formatting USB stick", False),
    ]
    assert isinstance(ops[1]["progress"], int)
    assert web.usb.query("*OPC?", timeout=120) == "1"
    assert operations(web) == []
    v.restore_marker()


def test_abort_needs_login(web, uart):
    """Starts a 30 s test operation and posts /api/abort with no login: 401, and the
    operation carries on with no teardown."""
    web.usb.ok("TEST:OPER:STAR 30")
    uart.clear()
    r = web.client().post("/api/abort", {})
    assert r.status == 401, r
    time.sleep(0.5)
    assert op_state(web.usb)[0] == "RUNNING"
    assert TORN_DOWN not in uart.text
    web.usb.ok("ABOR")


def test_abort_in_remote(web, uart):
    """In remote operation, starts a 30 s test operation and posts /api/abort, logged
    in: the reply is ok, the teardown's UART line and the INFO line "Test operation
    aborted from web" appear, *OPC? answers 1 at once, and the error queue is empty."""
    assert web.usb.status("SCPI", "remote") == "1"
    web.usb.ok("TEST:OPER:STAR 30")
    uart.clear()
    assert web.http.write("/api/abort", {}) == {"ok": True}
    uart.wait_for(TORN_DOWN, 2)
    uart.wait_for(r"\[WEB\].*INFO.*Test operation aborted from web", 2)
    assert web.usb.query("*OPC?") == "1"
    assert op_state(web.usb)[0] == "ABORTED"
    assert web.usb.errors() == []


@needs_firefox
@pytest.mark.parametrize("path", ["/config", "/"])
def test_strip_and_abort(web, firefox, uart, path):
    """Opens the page below, logged in, and starts a 60 s test operation over SCPI: the
    top bar's strip shows "Test operation" with its percentage and an Abort button;
    pressing it and confirming ends the operation (its teardown runs) and the strip
    goes.

    | Case | Page |
    |---|---|
    | /config | the settings |
    | / | the test Application's page |
    """
    page = Browser(firefox, web)
    page.use_session()
    page.open(path)
    page.wait_text("#gte-name", f"^{product()}$", 15)
    assert not page.one("#gte-operations").is_displayed()
    web.usb.ok("TEST:OPER:STAR 60")
    page.wait_text("#gte-operations", r"Test operation \d+ %")
    assert page.one("#gte-abort").is_displayed()
    uart.clear()
    page.click("#gte-abort")
    page.alert().accept()
    uart.wait_for(TORN_DOWN, 5)
    wait_for(
        "the strip going", lambda: not page.one("#gte-operations").is_displayed(), 5
    )
    assert op_state(web.usb)[0] == "ABORTED"
    assert page.errors() == []
