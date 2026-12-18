"""The pages in a real browser (issue #49): headless Firefox on this PC, driven with
Selenium, against the real Instrument."""

import contextlib
import json
import re
import shutil
import time

import pytest
from selenium import webdriver
from selenium.common.exceptions import (
    NoAlertPresentException,
    StaleElementReferenceException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service as GeckoService
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from gte_fixtures import APP, BOOT_RE, ENUM_TIMEOUT, TEST_NOPAGE_ENV, product
from lcd import CHANNEL_COLOURS
from net_common import needs_network, wait_address, wait_for
from storage_common import SD, Vol, each_volume, storage
from test_web_files import FOLDER, put_files
from web_common import PASSWORD, Web, answers, start_web, web, web_new

__all__ = ["storage", "web", "web_new"]  # fixtures
GECKODRIVER = shutil.which("geckodriver") or "/snap/bin/geckodriver"
needs_firefox = pytest.mark.skipif(
    not shutil.which("firefox") or not shutil.which(GECKODRIVER),
    reason="this PC has no Firefox or no geckodriver",
)
pytestmark = [pytest.mark.hardware, pytest.mark.web1, needs_network, needs_firefox]

APP_TAB, AUX_TAB, WEB_TAB, NETWORK_TAB = (
    "service-13",
    "service-14",
    "service-2",
    "service-1",
)
# Records script errors, console errors and every request, from before any script runs.
SPY = """
window.seen = {errors: [], requests: []};
addEventListener("error", (e) => seen.errors.push(
    String(e.message || (e.target && (e.target.src || e.target.href)))), true);
addEventListener("unhandledrejection", (e) => seen.errors.push(String(e.reason)));
const error = console.error;
console.error = (...a) => { seen.errors.push(a.join(" ")); error(...a); };
const fetched = window.fetch;
window.fetch = (path, options) => {
  seen.requests.push({path: String(path), method: (options && options.method) || "GET",
                      at: performance.now()});
  return fetched(path, options);
};
"""


@pytest.fixture(scope="session")
def firefox():
    options = Options()
    options.add_argument("-headless")
    options.set_preference("network.proxy.type", 0)
    options.set_preference("browser.cache.disk.enable", False)
    options.enable_bidi = True
    options.unhandled_prompt_behavior = "ignore"  # the tests answer them
    driver = webdriver.Firefox(options=options, service=GeckoService(GECKODRIVER))
    driver.script.pin(f"() => {{ {SPY} }}")
    yield driver
    driver.quit()


class Browser:
    """A page on the Instrument."""

    def __init__(self, driver, w: Web):
        self.d, self.web = driver, w
        # Whatever an earlier test left open
        with contextlib.suppress(NoAlertPresentException):
            driver.switch_to.alert.dismiss()
        first, *others = driver.window_handles
        for handle in others:
            driver.switch_to.window(handle)
            driver.close()
        driver.switch_to.window(first)
        driver.set_window_size(1200, 900)
        driver.get(f"http://{w.ip}/gte.js")  # any page, to clear its cookies
        driver.delete_all_cookies()

    def use_session(self):
        """Log in, with the test's own session."""
        name, _, value = self.web.http.cookie.partition("=")
        self.d.add_cookie({"name": name, "value": value, "path": "/"})

    def open(self, path: str):
        self.d.get(f"http://{self.web.ip}{path}")

    def open_config(self, tab: str = ""):
        self.d.get("about:blank")  # so a changed fragment loads the page afresh
        self.open("/config" + (f"#{tab}" if tab else ""))
        wait_for("the tabs", lambda: self.all(".tab"), 15)
        if tab:
            wait_for(tab, lambda: self.active_tab() == tab, 5)

    def all(self, css: str) -> list[WebElement]:
        return self.d.find_elements(By.CSS_SELECTOR, css)

    def one(self, css: str) -> WebElement:
        found = wait_for(css, lambda: self.all(css), 5)
        return found[0]

    def text(self, css: str) -> str:
        """The element's text, "" if it isn't there or is being redrawn."""
        try:
            found = self.all(css)
            return found[0].text if found else ""
        except StaleElementReferenceException:
            return ""

    def wait_text(self, css: str, pattern: str, timeout: float = 5):
        wait_for(
            f"{css} reading {pattern}",
            lambda: re.search(pattern, self.text(css)),
            timeout,
        )

    def click(self, css: str):
        self.one(css).click()

    def active_tab(self) -> str:
        found = self.all(".tab.active")
        return (found[0].get_attribute("data-key") or "") if found else ""

    def choose(self, tab: str):
        self.click(f'.tab[data-key="{tab}"]')
        wait_for(tab, lambda: self.active_tab() == tab, 5)

    def path(self) -> str:
        return self.d.execute_script("return location.pathname")

    def wait_path(self, path: str, timeout: float = 10):
        wait_for(path, lambda: self.path() == path, timeout)

    def errors(self) -> list[str]:
        return self.d.execute_script("return window.seen.errors")

    def requests(self) -> list[dict]:
        return self.d.execute_script("return window.seen.requests")

    def forget_requests(self):
        self.d.execute_script("window.seen.requests = []")

    def alert(self):
        def get():
            try:
                return self.d.switch_to.alert
            except NoAlertPresentException:
                return None

        return wait_for("a question", get, 3)

    def row(self, name: str) -> str:
        return f'.config-column tr[data-id="{name}"]'

    def status_row(self, name: str) -> str:
        return f'.status-column tr[data-id="{name}"]'

    def type_into(self, css: str, text: str):
        e = self.one(css)
        e.clear()
        e.send_keys(text)

    def update(self, name: str):
        self.click(self.row(name) + " button.update")

    @contextlib.contextmanager
    def framed(self, width: int, height: int):
        """The open page again, in a frame of this size, for the duration."""
        self.d.execute_script(
            "const [width, height] = arguments;"
            "const f = document.createElement('iframe'); f.id = 'framed';"
            "f.style.width = width + 'px'; f.style.height = height + 'px';"
            "f.style.border = '0'; f.src = location.href;"
            "document.body.replaceChildren(f)",
            width,
            height,
        )
        self.d.switch_to.frame(self.one("#framed"))
        try:
            yield
        finally:
            self.d.switch_to.default_content()


@pytest.fixture
def page(web, firefox) -> Browser:
    """Logged in, with /config not yet open."""
    b = Browser(firefox, web)
    b.use_session()
    return b


# ------------------------------------------------------------------ whole pages


def test_no_errors(page):
    """Opens every tab of /config, then / and /login, in headless Firefox: there is no
    script error or failed request, and nothing is asked of any other host.

    The web pages are from issue #49."""
    page.open_config()
    tabs = [t.get_attribute("data-key") for t in page.all(".tab")]
    assert len(tabs) > 10
    for tab in tabs:
        page.choose(tab)
        time.sleep(1.3)
    assert page.errors() == []
    entries = page.d.execute_script(
        "return performance.getEntriesByType('resource').map("
        "(e) => [e.name, e.responseStatus])"
    )
    ours = f"http://{page.web.ip}/"
    assert entries and not [e for e in entries if not e[0].startswith(ours)], entries
    assert {e[1] for e in entries} <= {200, 304}, entries
    for path in ("/", "/login"):
        page.open(path)
        time.sleep(1.5)
        assert page.errors() == [], path


@pytest.mark.test_app
def test_tabs(page):
    """Opens /config in Firefox: there is one tab per Service in ServiceId order, by
    display name, then Warnings, Files and System, and the chosen tab survives a reload.
    """
    page.open_config()
    services = page.web.http.read("/api/services")["services"]
    want = [s["label"] for s in services] + ["Warnings", "Files", "System"]
    assert [t.text for t in page.all(".tab")] == want
    assert page.active_tab() == f"service-{services[0]['service']}"
    page.choose(APP_TAB)
    page.d.refresh()
    wait_for("the same tab", lambda: page.active_tab() == APP_TAB, 10)


def test_narrow_screen(page):
    """Shows every tab of /config in a 400 px wide frame: no page scrolls sideways."""
    page.d.set_window_size(500, 800)
    page.open_config()
    with page.framed(400, 800):
        wait_for("the tabs", lambda: page.all(".tab"), 15)
        for t in [t.get_attribute("data-key") or "" for t in page.all(".tab")]:
            page.choose(t)
            time.sleep(1.2)
            wide, room = page.d.execute_script(
                "const e = document.documentElement;"
                "return [e.scrollWidth, e.clientWidth]"
            )
            assert wide <= room, (t, wide, room)


# --------------------------------------------------------------- configuration


@pytest.mark.test_app
@pytest.mark.parametrize(
    "name, typed, scpi, current",
    [
        ("count", "25", "25", "25"),
        ("gain", "3.5", "3.5", "3.5 dB"),
        ("name", "From web", '"From web"', "From web"),
        ("address", "10.9.8.7", "10.9.8.7", "10.9.8.7"),
    ],
    ids=["count", "gain", "name", "address"],
)
def test_edit_typed(page, name, typed, scpi, current):
    """Types a new value for the test Application's Config Parameter below in /config
    and presses Update: the page says "Applied", SCPI reads the new value, and the page
    shows it as current.

    | Case | Parameter | Typed | SCPI reads | Shown as |
    |---|---|---|---|---|
    | count | count (integer) | 25 | 25 | 25 |
    | gain | gain (float) | 3.5 | 3.5 | 3.5 dB |
    | name | name (text) | From web | "From web" | From web |
    | address | address (IP address) | 10.9.8.7 | 10.9.8.7 | 10.9.8.7 |
    """
    page.open_config(APP_TAB)
    page.type_into(page.row(name) + " input", typed)
    page.update(name)
    page.wait_text(page.row(name) + " .note", "^Applied$")
    assert page.web.usb.parameter(APP, name) == scpi
    assert page.text(page.row(name) + " .current") == current


@pytest.mark.test_app
def test_edit_chosen(page):
    """Changes Enabled with its checkbox and Mode with its list (OFF, SLOW, FAST) in
    /config, pressing Update: both are saved, as SCPI reads, and shown as current."""
    page.open_config(APP_TAB)
    page.click(page.row("enabled") + " input[type=checkbox]")
    page.update("enabled")
    page.wait_text(page.row("enabled") + " .current", "^OFF$")
    assert page.web.usb.parameter(APP, "enabled") == "0"
    choice = Select(page.one(page.row("mode") + " select"))
    assert [o.text for o in choice.options] == ["OFF", "SLOW", "FAST"]
    choice.select_by_visible_text("FAST")
    page.update("mode")
    page.wait_text(page.row("mode") + " .current", "^FAST$")
    assert page.web.usb.parameter(APP, "mode") == "FAST"


@pytest.mark.test_app
def test_edit_colour(page):
    """Chooses the swatch Colour 8 beside the test Application's Colour picker in
    /config and presses Update: the swatches are Colour 1 to Colour 8, and SCPI reads
    and the page shows #3F51B5.

    The swatches are the Channel Colours (issue #90)."""
    page.open_config(APP_TAB)
    row = page.row("colour")
    assert page.one(row + " input").get_attribute("type") == "color"
    swatches = page.all(row + " .swatch")
    assert [s.get_attribute("title") for s in swatches] == [
        f"Colour {n}" for n in range(1, 9)
    ]
    swatches[7].click()
    page.update("colour")
    page.wait_text(row + " .current", "^#3F51B5$")
    assert page.web.usb.parameter(APP, "colour") == '"#3F51B5"'


@pytest.mark.test_app
def test_edit_colour_custom(page):
    """Picks a colour that isn't a Channel Colour, #123456, in the test Application's
    Colour picker in /config and presses Update: SCPI reads "#123456" and the page shows
    it as current.

    The browser's own colour dialog can't be driven, so the test sets the picker's value
    as the dialog would, firing its input event."""
    page.open_config(APP_TAB)
    row = page.row("colour")
    page.d.execute_script(
        "const e = arguments[0]; e.value = '#123456';"
        "e.dispatchEvent(new Event('input', {bubbles: true}))",
        page.one(row + " input"),
    )
    page.update("colour")
    page.wait_text(row + " .current", "^#123456$")
    assert page.web.usb.parameter(APP, "colour") == '"#123456"'


@pytest.mark.test_app
def test_current_follows_scpi(page):
    """Sets a Config Parameter over SCPI while another tab is shown in /config: the new
    value is there when its tab is shown again."""
    page.open_config(APP_TAB)
    page.choose(AUX_TAB)
    page.web.usb.set_parameter(APP, "count", "65")
    page.choose(APP_TAB)
    page.wait_text(page.row("count") + " .current", "^65$")


@pytest.mark.test_app
def test_limits_shown(page):
    """Opens the test Application's tab in /config: each parameter shows its limits,
    step, unit, or "needs a restart", as declared."""
    page.open_config(APP_TAB)
    want = {
        "count": "0 to 100, step 5",
        "gain": "0.0 to 10.0 dB, step 0.5",
        "name": "up to 16 characters",
        "channels": "1 to 8, needs a restart",
    }
    for name, text in want.items():
        assert page.text(page.row(name) + " .limits") == text


@pytest.mark.test_app
def test_edit_refused(page):
    """Enters values the Instrument refuses in /config (Gain 9.0 with Enabled ON, Count
    12): the reason shows beside the row, what was typed stays in the field, and nothing
    changes."""
    page.open_config(APP_TAB)
    page.type_into(page.row("gain") + " input", "9.0")
    page.update("gain")
    page.wait_text(page.row("gain") + " .note", "Gain above 8 dB needs Enabled OFF")
    field = page.one(page.row("gain") + " input")
    assert field.get_property("value") == "9.0"
    assert page.web.usb.parameter(APP, "gain") == "1.5"
    page.type_into(page.row("count") + " input", "12")
    page.update("count")
    page.wait_text(page.row("count") + " .note", "Must be a multiple of 5 from 0")


@pytest.mark.test_app
def test_secret_row(page):
    """Clears the test Application's secret in /config with an empty Update, then sets
    it: the row shows only Not set, then Set, and the secret itself is never shown (a
    password field, empty at first and once saved)."""
    page.open_config(APP_TAB)
    row = page.row("password")
    assert page.text(row + " .current") == "Set"
    field = page.one(row + " input")
    assert field.get_attribute("type") == "password"
    assert field.get_property("value") == ""
    page.update("password")  # empty: clears it
    page.wait_text(row + " .current", "^Not set$")
    page.type_into(row + " input", "typed-secret")
    page.update("password")
    page.wait_text(row + " .current", "^Set$")
    assert page.one(row + " input").get_property("value") == ""
    assert "typed-secret" not in page.d.page_source


@pytest.mark.test_app
def test_web_password_not_cleared(page):
    """Presses Update on the web password in /config with its field empty: unlike other
    secrets it isn't cleared; the row asks for the new password, and the old one stays
    set."""
    page.open_config(WEB_TAB)
    page.update("password")
    page.wait_text(page.row("password") + " .note", "Type the new password")
    assert page.web.usb.status("WEB", "passwordSet") == "1"


@pytest.mark.test_app
def test_defaults_button(page):
    """Presses "Reset to defaults" in /config, first cancelling the question, then
    accepting it: Cancel does nothing, and OK resets the Service, as SCPI and the page
    both show."""
    page.web.usb.set_parameter(APP, "count", "50")
    page.open_config(APP_TAB)
    assert page.text(page.row("count") + " .current") == "50"
    page.click("button.defaults")
    page.alert().dismiss()
    assert page.web.usb.parameter(APP, "count") == "50"
    page.click("button.defaults")
    page.alert().accept()
    page.wait_text(page.row("count") + " .current", "^10$")
    assert page.web.usb.parameter(APP, "count") == "10"


HOSTILE = "<img src=x onerror=boom()>"


@pytest.mark.test_app
def test_hostile_text(page):
    """Raises a Warning whose text holds HTML and script, and tries to set a Config
    Parameter to HTML (refused over SCPI): every tab of /config and the Application page
    show the text as text, and nothing runs.

    "<" and ">" aren't in the editable character list (#51)."""
    page.web.usb.write(f'SYST:GTE:PAR "{APP}","name","<b id=evil>x</b>"')
    page.web.usb.expect_error(-224)
    page.web.usb.write(f'TEST:WARN 1,"{HOSTILE}"')
    page.web.usb.errors()
    page.open_config(APP_TAB)
    assert "evil" not in page.text(page.row("name") + " .current")
    page.choose("warnings")
    page.wait_text("#warnings", re.escape(HOSTILE))
    for tab in [t.get_attribute("data-key") or "" for t in page.all(".tab")]:
        page.choose(tab)
        time.sleep(0.5)
        assert page.all("#evil") == [] and page.all("body img") == [], tab
    assert page.errors() == []
    page.open("/")
    page.wait_text("#gte-warnings", "^1 Warning$", 10)
    assert page.all("#evil") == [] and page.all("body img") == []
    assert page.errors() == []
    page.web.usb.write("TEST:WARN:CLE 1")


# --------------------------------------------------------------- Status Values


@pytest.mark.test_app
def test_only_visible_tab_polled(page):
    """Watches what /config requests over several seconds: only the visible tab's status
    and the summary, about once a second each; changing tab changes which; and nothing
    at all while the page is hidden."""
    page.open_config(APP_TAB)
    time.sleep(2)

    def asked(wait: float) -> list[str]:
        page.forget_requests()
        time.sleep(wait)
        return [r["path"] for r in page.requests()]

    got = asked(6)
    assert set(got) == {"/api/summary", "/api/status?service=13"}
    for path in set(got):
        assert 4 <= got.count(path) <= 7, got
    page.choose(AUX_TAB)
    time.sleep(1.5)
    assert set(asked(3)) == {"/api/summary", "/api/status?service=14"}
    page.choose("warnings")
    time.sleep(1.5)
    assert set(asked(3)) == {"/api/summary", "/api/warnings"}
    page.d.execute_script(
        "Object.defineProperty(document, 'hidden', {get: () => true})"
    )
    time.sleep(1.5)
    assert asked(3) == []


@pytest.mark.test_app
def test_status_updates(page):
    """Changes the test Application's counter over SCPI while its tab is shown in
    /config: the new value shows within 2 s."""
    page.open_config(APP_TAB)
    for n in (3, 12345):
        page.web.usb.ok(f"TEST:COUN {n}")
        page.wait_text(page.status_row("counter") + " .current", f"^{n}$", 2)


@pytest.mark.test_app
def test_status_display_text(page):
    """Opens the test Application's tab in /config: Status Values show their display
    text, such as "1.2 GiB", "23.5 °C" and "Yes"."""
    page.open_config(APP_TAB)
    want = {
        "dataUsed": "1.2 GiB",
        "temperature": "23.5 °C",
        "ready": "Yes",
        "label": "TEST",
    }
    for name, text in want.items():
        page.wait_text(page.status_row(name) + " .current", f"^{re.escape(text)}$")


def points(page: Browser, name: str) -> int:
    e = page.one(page.status_row(name) + " .chart")
    return int(e.get_attribute("data-points") or 0)


@pytest.mark.test_app
def test_charts(page):
    """Watches the test Application's tab in /config: each numeric Status Value has a
    chart and the others don't; a chart gains a point a second, keeps its history while
    another tab is shown, and starts again after a reload."""
    page.open_config(APP_TAB)
    page.one(page.status_row("stormB") + " .chart canvas")
    with_chart = {
        e.get_attribute("data-id")
        for e in page.all(".status-column tr")
        if e.find_elements(By.CSS_SELECTOR, ".chart canvas")
    }
    assert with_chart == {"dataUsed", "temperature", "counter", "stormA", "stormB"}
    before = points(page, "counter")
    time.sleep(5)
    assert 3 <= points(page, "counter") - before <= 7
    kept = points(page, "counter")
    page.choose(AUX_TAB)
    time.sleep(3)
    page.choose(APP_TAB)
    wait_for("the chart", lambda: page.all(page.status_row("counter") + " canvas"), 5)
    assert kept <= points(page, "counter") <= kept + 3
    page.d.refresh()
    wait_for("the chart", lambda: page.all(page.status_row("counter") + " canvas"), 15)
    assert points(page, "counter") <= 3


@pytest.mark.test_app
def test_chart_gap(page):
    """Makes the temperature not a number (NaN) over SCPI, then a number again, with its
    chart shown: the page shows nan, then the value, with no script error."""
    page.open_config(APP_TAB)
    page.web.usb.ok("TEST:NAN 1")
    page.wait_text(page.status_row("temperature") + " .current", "(?i)nan", 3)
    page.web.usb.ok("TEST:NAN 0")
    page.wait_text(page.status_row("temperature") + " .current", "23.5", 3)
    assert page.errors() == []


# --------------------------------------------------------------------- top bar


@pytest.mark.test_app
@pytest.mark.parametrize("path", ["/config", "/"])
def test_top_bar(page, path):
    """Opens the page below and raises a Warning and sets a Reset-mode parameter over
    SCPI: the top bar shows the Instrument's name, the Warning count (a link to
    Warnings), Settings, and the restart banner once a restart is needed.

    | Case | Page |
    |---|---|
    | /config | the settings |
    | / | the test Application's page |
    """
    page.open(path)
    page.wait_text("#gte-name", f"^{product()}$", 15)
    page.wait_text("#gte-warnings", "^0 Warnings$")
    assert (page.one("#gte-settings").get_attribute("href") or "").endswith("/config")
    assert not page.one("#gte-restart").is_displayed()
    page.web.usb.warn(1)
    page.wait_text("#gte-warnings", "^1 Warning$")
    page.web.usb.set_parameter(APP, "channels", "5")
    wait_for("the banner", lambda: page.one("#gte-restart").is_displayed(), 3)
    page.click("#gte-warnings")
    wait_for("Warnings", lambda: page.active_tab() == "warnings", 10)
    page.web.usb.write("TEST:WARN:CLE 1")


@pytest.mark.parametrize(
    "width, beside", [(1200, True), (250, False)], ids=["wide", "narrow"]
)
def test_top_bar_layout(page, width, beside):
    """Shows /config in a frame of the width below: Warnings and Settings stay together
    on one line at the right of the top bar, beside the name if all fit, otherwise on
    the line below it, with the name kept on one line.

    | Case | Width | Expected |
    |---|---|---|
    | wide | 1200 px | the name, Warnings and Settings on one line |
    | narrow | 250 px | the name on its own line, Warnings and Settings below it |

    The layout is from issue #91."""
    page.d.set_window_size(1300, 900)
    page.open("/config")
    with page.framed(width, 400):
        page.wait_text("#gte-name", f"^{product()}$", 15)
        page.wait_text("#gte-warnings", "^0 Warnings$")
        layout = page.d.execute_script(
            "const box = (css) => {"
            " const r = document.querySelector(css).getBoundingClientRect();"
            " return {top: r.top, bottom: r.bottom, right: r.right,"
            " height: r.height}; };"
            "const style = (css) => getComputedStyle(document.querySelector(css));"
            "return {name: box('#gte-name'), warnings: box('#gte-warnings'),"
            " settings: box('#gte-settings'), bar: box('.gte-bar'),"
            " padding: parseFloat(style('.gte-bar').paddingRight),"
            " font: parseFloat(style('#gte-name').fontSize)}"
        )
    name, warnings, settings = layout["name"], layout["warnings"], layout["settings"]
    assert abs(warnings["top"] - settings["top"]) < 1, layout
    assert warnings["right"] < settings["right"], layout
    assert (
        abs(layout["bar"]["right"] - layout["padding"] - settings["right"]) < 1
    ), layout
    assert name["height"] < 2 * layout["font"], layout  # one line
    middle = (warnings["top"] + warnings["bottom"]) / 2
    if beside:
        assert name["top"] < middle < name["bottom"], layout
    else:
        assert warnings["top"] >= name["bottom"], layout


@pytest.mark.test_app
def test_banner_reboot(page, uart):
    """Presses Reboot on the restart banner in /config, first cancelling, then
    accepting: Cancel does nothing, and OK restarts the board."""
    page.open_config(APP_TAB)
    page.web.usb.set_parameter(APP, "channels", "5")
    wait_for("the banner", lambda: page.one("#gte-restart").is_displayed(), 3)
    uart.clear()
    page.click("#gte-restart button")
    page.alert().dismiss()
    time.sleep(1)
    assert "Restarting" not in uart.text
    page.click("#gte-restart button")
    page.web.usb.check_queue_at_end = False
    page.alert().accept()
    uart.wait_for(r"Restarting from the web page", 5)
    uart.wait_for(BOOT_RE, ENUM_TIMEOUT)
    page.web.usb.close()


@pytest.mark.test_app
def test_application_page(web_new, firefox):
    """Opens the test Application's page with no password set and changes its counter
    over SCPI: the page shows live data and the top bar without a login, and its
    Settings link leads to the password page."""
    b = Browser(firefox, web_new)
    b.open("/")
    web_new.usb.ok("TEST:COUN 31")
    b.wait_text("#counter", "^Counter 31$")
    assert b.errors() == []
    b.click("#gte-settings")
    b.wait_path("/login")


def test_channel_colours(page):
    """Opens the test Application's page and reads the Channel Colours from /gte.js:
    Channels 1 to 8, from its function and its CSS variables, are the LCD's eight
    colours (#e1970c to #3f51b5), and 0 and 9 wrap round to 8 and 1."""
    page.open("/")
    wait_for("/gte.js", lambda: page.d.execute_script("return !!window.GTE"), 15)
    got = page.d.execute_script(
        """const css = getComputedStyle(document.documentElement);
        const n = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];
        return {js: n.map((i) => GTE.channelColour(i)),
                css: n.slice(1, 9).map((i) =>
                    css.getPropertyValue(`--gte-channel-${i}`).trim())};"""
    )
    want = [f"#{c:06x}" for c in CHANNEL_COLOURS]
    assert got["js"] == [want[7], *want, want[0]], got["js"]
    assert got["css"] == want, got["css"]
    assert page.errors() == []


# ------------------------------------------------------- Warnings, System, login


@pytest.mark.test_app
def test_warnings_page(page):
    """Raises Warnings over SCPI and clears them from the Warnings tab: they come and go
    without a reload, and Clear and Clear all work."""
    page.open_config("warnings")
    assert page.one("#no-warnings").is_displayed()
    page.web.usb.warn(1, 2, 3)
    wait_for("3 Warnings", lambda: len(page.all("#warnings tr")) == 3, 3)
    assert "Test warning 2: bench" in page.text('#warnings tr[data-code="1402"]')
    page.click('#warnings tr[data-code="1402"] button')
    wait_for("2 Warnings", lambda: len(page.all("#warnings tr")) == 2, 3)
    assert page.all('#warnings tr[data-code="1402"]') == []
    page.web.usb.write("TEST:WARN:CLE 1")
    wait_for("1 Warning", lambda: len(page.all("#warnings tr")) == 1, 3)
    page.click("#clear-all")
    wait_for("none", lambda: page.one("#no-warnings").is_displayed(), 3)
    assert not page.web.usb.warnings_active()


def test_system_page(page, uart):
    """Opens the System tab: versions, identity and the Boards are as CORE reports them;
    Reboot and Factory Reset ask first and Cancel does nothing; Reboot then restarts the
    board."""
    page.open_config("system")
    want = page.web.http.read("/api/system")
    for name, value in want.items():
        page.wait_text(f'#system tr[data-id="{name}"]', re.escape(value))
    for name in ("lcdBoard", "ioBoard", "ioBoardSerial", "instrumentBoard"):
        value = page.web.usb.status("CORE", name).strip('"')
        page.wait_text(f'#system tr[data-id="{name}"]', re.escape(value))
    uart.clear()
    for button in ("#reboot", "#factory-reset"):
        page.click(button)
        page.alert().dismiss()
    time.sleep(1)
    assert "Restart" not in uart.text and "Factory Reset" not in uart.text
    page.web.usb.check_queue_at_end = False
    page.click("#reboot")
    page.alert().accept()
    uart.wait_for(r"Restarting from the web page", 5)
    uart.wait_for(BOOT_RE, ENUM_TIMEOUT)
    page.web.usb.close()


# ----------------------------------------------------------------------- Files


def section(v: Vol) -> str:
    return f'section.volume[data-volume="{v.spec.prefix}"]'


@pytest.mark.test_app
@each_volume
def test_files_page(page, storage, spec):
    """Writes files to the Volume below as a PC and browses it on the Files tab: it
    shows the space used, folders open and go back up, files show their sizes, and
    download links give the right content.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec, s=page.web.usb)
    put_files(v, {"a #1.txt": b"x" * 2048, "sub/in &amp; it.txt": b"inner"})
    page.open_config("files")
    here = section(v)
    page.wait_text(here + " .state", "^Ready$")
    page.wait_text(here + " .space", r"^[\d.]+ \w+ used of [\d.]+ \w+$")
    page.click(f'{here} tr[data-name="{FOLDER}"] button')
    page.wait_text(f'{here} tr[data-name="a #1.txt"]', "2.0 KiB")
    link = page.one(f'{here} tr[data-name="a #1.txt"] a').get_attribute("href") or ""
    got = page.web.http.get(link.removeprefix(f"http://{page.web.ip}"))
    assert got.body == b"x" * 2048
    page.click(f'{here} tr[data-name="sub"] button')
    page.wait_text(f"{here} .path", f"^/{FOLDER}/sub$")
    page.wait_text(f'{here} tr[data-name="in &amp; it.txt"]', "5 B")
    page.click(f'{here} tr[data-name=".."] button')
    page.wait_text(f"{here} .path", f"^/{FOLDER}$")
    assert page.errors() == []


@pytest.mark.test_app
def test_files_page_pc_access(page, storage):
    """Turns PC Access on for the SD card from the Files tab, cancelling first, then
    off: it warns first and Cancel does nothing; while on, the page says the card is
    with the PC and offers no Format; off brings its files back."""
    v = storage(SD, s=page.web.usb)
    page.open_config("files")
    here = section(v)
    page.wait_text(here + " .state", "^Ready$")
    page.click(here + " .pc-access")
    question = page.alert()
    assert "nothing is logged to it" in question.text
    question.dismiss()
    assert v.status("PcAccessActive") == "0"
    page.click(here + " .pc-access")
    page.alert().accept()
    page.wait_text(here + " .state", "^Passed through to the PC$", 10)
    page.wait_text(here + " .files", "isn't available while it is passed through")
    assert not page.one(here + " .format").is_displayed()
    page.click(here + " .pc-access")
    page.wait_text(here + " .state", "^Ready$", 20)
    page.wait_text(here + " .path", "^/$")


@pytest.mark.test_app
def test_files_page_format(page, storage):
    """Formats the SD card from the Files tab, cancelling first: Cancel does nothing;
    then a progress bar shows, and it ends with "Formatted"."""
    v = storage(SD, s=page.web.usb)
    v.require_test_media()
    page.open_config("files")
    here = section(v)
    page.wait_text(here + " .state", "^Ready$")
    page.click(here + " .format")
    page.alert().dismiss()
    assert v.progress()[0] == "IDLE"
    page.click(here + " .format")
    page.alert().accept()
    wait_for(
        "the progress bar", lambda: page.one(here + " progress").is_displayed(), 5, 0.02
    )
    page.wait_text(here + " .note", "^Formatted$", 120)
    page.wait_text(here + " .state", "^Ready$", 20)


def test_first_password_page(web_new, firefox):
    """Opens /config with no password set: it asks for one; two that differ, or too
    short, are refused; a good one is set and the settings open."""
    b = Browser(firefox, web_new)
    b.open("/config")
    b.wait_path("/login")
    b.wait_text("#intro", "Set a password.*at least 8 characters")
    b.type_into("#password", PASSWORD)
    b.type_into("#again", "something else")
    b.click("#form button")
    b.wait_text("#message", "The two passwords differ")
    b.type_into("#password", "short")
    b.type_into("#again", "short")
    b.click("#form button")
    time.sleep(0.5)
    assert web_new.usb.status("WEB", "passwordSet") == "0"
    for field in ("#password", "#again"):
        b.type_into(field, PASSWORD)
    b.click("#form button")
    b.wait_path("/config")
    wait_for("the tabs", lambda: b.all(".tab"), 15)
    assert web_new.usb.status("WEB", "passwordSet") == "1"


def test_login_page(page):
    """Logs out from /config, then logs in with a wrong and then the right password: the
    login page says "Wrong password" for the first, and the second opens the settings.
    """
    page.open_config("system")
    page.click("#logout")
    page.wait_path("/login")
    page.wait_text("#intro", "Log in")
    page.type_into("#password", "not-the-password")
    page.click("#form button")
    page.wait_text("#message", "^Wrong password$")
    page.type_into("#password", PASSWORD)
    page.click("#form button")
    page.wait_path("/config")


@pytest.mark.test_app
def test_session_ends_on_page(page):
    """Changes the web password over SCPI while /config is open: the page goes to the
    login page."""
    page.open_config(APP_TAB)
    page.web.usb.set_parameter("WEB", "password", '"changed-elsewhere"')
    page.wait_path("/login", 5)


@pytest.mark.test_app
def test_device_gone(page):
    """Takes the Ethernet link down while /config is open, then brings it back: the page
    says it has lost contact, then recovers by itself and shows new values."""
    page.open_config(APP_TAB)
    time.sleep(2)
    page.web.usb.ok("DIAG:NETW:LINK 0")
    try:
        wait_for("lost", lambda: page.one("#gte-lost").is_displayed(), 40)
    finally:
        page.web.usb.ok("DIAG:NETW:LINK 1")
    wait_for("found", lambda: not page.one("#gte-lost").is_displayed(), 60)
    page.web.usb.ok("TEST:COUN 77")
    page.wait_text(page.status_row("counter") + " .current", "^77$", 5)


@pytest.mark.test_app
def test_device_fatal(page):
    """Causes a Fatal Error while /config is open: the page says it has lost contact."""
    page.open_config(APP_TAB)
    time.sleep(2)
    page.web.usb.check_queue_at_end = False
    page.web.usb.write('DIAG:FAT "web page test"')
    wait_for("lost", lambda: page.one("#gte-lost").is_displayed(), 40)
    page.web.usb.close()


@pytest.mark.test_app
def test_recovers_after_restart(page, uart):
    """Restarts the board while /config is open: the page finds the Instrument again and
    asks for the password, which is lost as the config is in RAM."""
    page.open_config(APP_TAB)
    uart.clear()
    page.web.usb.check_queue_at_end = False
    page.web.usb.write("SYST:REB")
    uart.wait_for(BOOT_RE, ENUM_TIMEOUT)
    page.web.usb.close()
    assert wait_address(uart, ENUM_TIMEOUT) == page.web.ip
    wait_for("the web server", lambda: answers(page.web.http), 10)
    page.wait_path("/login", 30)


@pytest.mark.test_app
def test_two_pages_at_once(page):
    """Opens /config and the Application's page in two tabs, and sends six requests at
    once from one: all get through, with no script error."""
    page.open_config(APP_TAB)
    first = page.d.current_window_handle
    page.d.switch_to.new_window("tab")
    try:
        page.open("/")
        result = page.d.execute_async_script(
            "const done = arguments[0];"
            "Promise.all([1,2,3,4,5,6].map(() => GTE.api('/api/services')))"
            ".then((r) => done(r.map((x) => x.services.length)), "
            "(e) => done(String(e)));"
        )
        assert isinstance(result, list) and len(set(result)) == 1, json.dumps(result)
    finally:
        page.d.close()
        page.d.switch_to.window(first)
    assert page.errors() == []


@pytest.mark.test_app
def test_no_application_page(scpi_board, uart, firefox):
    """With a test Application that has no web page of its own, opens /: it leads to the
    settings, which work and show the Instrument's name, "GTE Test"."""
    w = start_web(scpi_board, uart, env=TEST_NOPAGE_ENV)
    b = Browser(firefox, w)
    b.use_session()
    b.open("/")
    b.wait_path("/config")
    b.wait_text("#gte-name", f"^{product()}$", 15)
    assert b.errors() == []
