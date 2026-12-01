"""Test-wide fixtures."""

import logging
import signal

import pytest
import structlog


@pytest.fixture(autouse=True)
def _restore_global_state():
    """Commands configure logging and install signal handlers; undo both after each test."""
    was_configured = structlog.is_configured()
    saved = structlog.get_config()
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    signals = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    yield
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()
    if was_configured:
        structlog.configure(**saved)
    root.handlers[:], root.level = handlers, level
    for sig, handler in signals.items():
        signal.signal(sig, handler)
