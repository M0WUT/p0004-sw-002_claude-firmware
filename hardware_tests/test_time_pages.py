"""The Primary clock (issue #88) on the LCD: times on Core's pages are in its time of
day."""

import re
import time

import pytest

from lcd import goto_page
from test_navigation import lcd
from time_common import gnss, utc

__all__ = ["lcd"]
pytestmark = [pytest.mark.hardware, pytest.mark.ui1, pytest.mark.test_app]


def test_warnings_page_primary_clock(lcd):
    """Sets the clock to 10:20:30 UTC (stand-in GNSS Receiver) and CORE's
    primaryUtcOffset to 5.5 h, then raises a Warning: the Warnings page shows its time
    as 15:50:3x, the Primary clock's time of day.

    The Primary clock is from issue #88."""
    s = lcd()
    gnss(s, utc(2027, 1, 15, 10, 20, 30) - time.time())
    s.set_parameter("CORE", "primaryUtcOffset", "5.5")
    s.warn(1)
    st = goto_page("Warnings")
    assert re.fullmatch(r"1401 Test warning 1: bench\t15:50:3\d", st.rows[0]), st.rows
