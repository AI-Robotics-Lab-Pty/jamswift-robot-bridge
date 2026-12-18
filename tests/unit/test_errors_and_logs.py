import logging

import pytest

from robot_bridge.errors import CONNECTION_CLOSING_CODES, DEFAULT_MESSAGES, BridgeError, ErrorCode
from robot_bridge.logs import format_fields, log_event


def test_every_code_has_a_default_message() -> None:
    assert set(DEFAULT_MESSAGES) == set(ErrorCode)


def test_closing_codes() -> None:
    assert {
        ErrorCode.INVALID_FRAME_LENGTH,
        ErrorCode.FRAME_TOO_LARGE,
        ErrorCode.STOP_ONLY_CONNECTION,
        ErrorCode.SERVER_BUSY,
        ErrorCode.SHUTTING_DOWN,
    } == CONNECTION_CLOSING_CODES
    assert not BridgeError(ErrorCode.INVALID_JSON).closes_connection


def test_error_serialization() -> None:
    error = BridgeError(ErrorCode.ROBOT_BUSY, details={"active_request_id": "x"})
    assert error.to_dict() == {
        "code": "ROBOT_BUSY",
        "message": DEFAULT_MESSAGES[ErrorCode.ROBOT_BUSY],
        "details": {"active_request_id": "x"},
    }
    assert str(error).startswith("[ROBOT_BUSY]")


def test_log_fields_redact_unsafe_values() -> None:
    assert format_fields({"a": "req-1", "b": None, "c": "has space", "d": 3}) == (
        "a=req-1 b=- c=<redacted> d=3"
    )


def test_log_event_emits_key_value(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("robot_bridge.test")
    with caplog.at_level(logging.INFO, logger="robot_bridge.test"):
        log_event(logger, logging.INFO, "request", request_id="r1")
    assert caplog.messages == ["event=request request_id=r1"]
