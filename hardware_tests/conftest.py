"""Loads Core's hardware test plugins: the fixtures (gte_fixtures.py), the report, the
chunks and the rigs. An Instrument repo's hardware_tests/conftest.py loads the same
list, from core/hardware_tests (APPLICATION_SOFTWARE_GUIDE.md, "Testing on hardware").
"""

from gte_project import PLUGINS

pytest_plugins = PLUGINS
