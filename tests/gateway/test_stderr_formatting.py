"""Regression tests for operator-visible gateway stderr formatting."""

from __future__ import annotations

import logging
import re

from gateway.run import _gateway_stderr_formatter


def test_gateway_stderr_formatter_includes_timestamp() -> None:
    record = logging.LogRecord(
        name="gateway.run",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="delivery failed",
        args=(),
        exc_info=None,
    )

    rendered = _gateway_stderr_formatter().format(record)

    assert re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", rendered), rendered
    assert "delivery failed" in rendered


def test_gateway_run_without_v_keeps_the_configured_stderr_level(monkeypatch) -> None:
    """`gateway run` with no -v/-q must not lower the handler setup_logging installed.

    With ``logging.file_enabled: false`` (the container default) that handler is the
    only sink, so lowering it to WARNING drops every INFO record the gateway writes.
    -q (verbosity None) still silences it; -v still raises it.
    """
    import gateway.run_bootstrap as gateway_run
    import hermes_cli.security_audit_startup as security_audit
    import hermes_logging
    from tools import skills_sync

    monkeypatch.setattr(skills_sync, "sync_skills", lambda **kwargs: None)
    monkeypatch.setattr(security_audit, "log_startup_security_warnings", lambda **kwargs: None)
    monkeypatch.setattr(hermes_logging, "setup_logging", lambda **kwargs: None)

    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO)
    monkeypatch.setattr(hermes_logging, "get_stream_handler", lambda: handler)

    gateway_run._start_gateway_configure_logging(0)
    assert handler.level == logging.INFO

    gateway_run._start_gateway_configure_logging(1)
    assert handler.level == logging.INFO

    gateway_run._start_gateway_configure_logging(None)
    assert handler.level == logging.CRITICAL + 1
