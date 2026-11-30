"""Home Assistant test fixtures."""

from __future__ import annotations

import pytest


pytest_plugins = "pytest_homeassistant_custom_component"


def pytest_configure(config: pytest.Config) -> None:
    """Start the pycares shutdown thread before the per-test thread baseline.

    ``pytest-homeassistant-custom-component`` fails a test when it leaves a new
    thread behind.  ``aiohttp``/``pycares`` starts a daemon shutdown thread
    lazily on the first DNS lookup, which happens inside the websocket client
    test.  Starting it here makes it part of the baseline instead of a leak.
    """

    try:
        import pycares

        pycares._shutdown_manager.start()
    except Exception:  # pragma: no cover - best effort, optional dependency
        pass


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Make the local custom component visible to Home Assistant tests."""

    yield
