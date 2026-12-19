import math

import pytest

from helpers import LIMITS, envelope, forward
from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.protocol.messages import Action, MessageType, MotionCommand
from robot_bridge.protocol.validation import parse_request, peek_ids, validate_response


def _error(raw: dict[str, object]) -> BridgeError:
    with pytest.raises(BridgeError) as excinfo:
        parse_request(raw, LIMITS)
    return excinfo.value


def test_parses_forward_command() -> None:
    request = parse_request(forward(0.05, 1000), LIMITS)
    assert request.type is MessageType.COMMAND
    assert request.command == MotionCommand(Action.FORWARD, 0.05, 0.0, 1000)
    assert request.ttl_ms == 2000


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("forward", (0.05, 0.0)),
        ("backward", (-0.05, 0.0)),
        ("left", (0.0, 0.5)),
        ("right", (0.0, -0.5)),
    ],
)
def test_velocity_sign_convention(action: str, expected: tuple[float, float]) -> None:
    payload: dict[str, object] = {"action": action, "duration_ms": 500}
    if action in ("left", "right"):
        payload["angular_speed_radps"] = 0.5
    else:
        payload["linear_speed_mps"] = 0.05
    request = parse_request(envelope("command", payload), LIMITS)
    assert request.command is not None
    assert request.command.velocities() == expected


def test_integer_speed_is_accepted() -> None:
    raw = envelope("command", {"action": "left", "angular_speed_radps": 1, "duration_ms": 10})
    request = parse_request(raw, LIMITS)
    assert request.command is not None
    assert request.command.angular_speed_radps == 1.0


@pytest.mark.parametrize("message_type", ["stop", "status", "telemetry", "ping"])
def test_parses_empty_payload_types(message_type: str) -> None:
    request = parse_request(envelope(message_type), LIMITS)
    assert request.type.value == message_type
    assert request.command is None


@pytest.mark.parametrize(
    "field", ["protocol", "version", "type", "request_id", "correlation_id", "ttl_ms", "payload"]
)
def test_missing_envelope_field(field: str) -> None:
    raw = envelope()
    del raw[field]
    error = _error(raw)
    assert error.code is ErrorCode.INVALID_MESSAGE
    assert error.details == {"field": field}


def test_unknown_envelope_field() -> None:
    raw = envelope()
    raw["extra"] = 1
    error = _error(raw)
    assert error.code is ErrorCode.INVALID_MESSAGE
    assert error.details == {"field": "extra"}


def test_unsupported_protocol_and_version() -> None:
    raw = envelope()
    raw["protocol"] = "other"
    assert _error(raw).code is ErrorCode.UNSUPPORTED_PROTOCOL
    raw = envelope()
    raw["version"] = "1.0"
    assert _error(raw).code is ErrorCode.UNSUPPORTED_VERSION
    raw = envelope()
    raw["version"] = 0.1
    assert _error(raw).code is ErrorCode.UNSUPPORTED_VERSION


def test_unknown_and_invalid_type() -> None:
    assert _error(envelope("dance")).code is ErrorCode.UNKNOWN_MESSAGE_TYPE
    raw = envelope()
    raw["type"] = 3
    assert _error(raw).code is ErrorCode.INVALID_MESSAGE


@pytest.mark.parametrize("value", ["", "a" * 65, "with space", "semi;colon", 12, None, True])
def test_invalid_identifiers(value: object) -> None:
    for field in ("request_id", "correlation_id"):
        raw = envelope()
        raw[field] = value
        error = _error(raw)
        assert error.code is ErrorCode.INVALID_MESSAGE
        assert error.details == {"field": field}


@pytest.mark.parametrize(
    ("value", "code"),
    [
        (True, ErrorCode.INVALID_MESSAGE),
        (1.5, ErrorCode.INVALID_MESSAGE),
        ("100", ErrorCode.INVALID_MESSAGE),
        (0, ErrorCode.INVALID_VALUE),
        (10001, ErrorCode.INVALID_VALUE),
        (-1, ErrorCode.INVALID_VALUE),
    ],
)
def test_invalid_ttl(value: object, code: ErrorCode) -> None:
    assert _error(envelope(ttl_ms=value)).code is code


def test_payload_must_be_object_and_empty_for_non_commands() -> None:
    assert _error(envelope("ping", payload=[])).code is ErrorCode.INVALID_MESSAGE
    error = _error(envelope("stop", payload={"reason": "x"}))
    assert error.code is ErrorCode.INVALID_MESSAGE
    assert error.details == {"field": "payload.reason"}


def test_unknown_and_missing_action() -> None:
    raw = envelope("command", {"action": "jump", "duration_ms": 10})
    assert _error(raw).code is ErrorCode.UNKNOWN_ACTION
    raw = envelope("command", {"linear_speed_mps": 0.05, "duration_ms": 10})
    assert _error(raw).details == {"field": "payload.action"}
    raw = envelope("command", {"action": 1, "duration_ms": 10})
    assert _error(raw).code is ErrorCode.INVALID_MESSAGE


def test_command_requires_exact_fields_for_action() -> None:
    raw = envelope("command", {"action": "left", "linear_speed_mps": 0.05, "duration_ms": 10})
    error = _error(raw)
    assert error.code is ErrorCode.INVALID_MESSAGE
    assert error.details == {"field": "payload.linear_speed_mps"}
    raw = envelope("command", {"action": "forward", "duration_ms": 10})
    assert _error(raw).details == {"field": "payload.linear_speed_mps"}
    raw = forward()
    payload = raw["payload"]
    assert isinstance(payload, dict)
    payload["extra"] = True
    assert _error(raw).details == {"field": "payload.extra"}


@pytest.mark.parametrize(
    "speed", [0, 0.0, -0.01, 0.1000001, 1, True, "0.05", None, math.inf, math.nan]
)
def test_invalid_linear_speed(speed: object) -> None:
    error = _error(forward(speed))
    assert error.code is ErrorCode.INVALID_VALUE
    assert error.details["field"] == "payload.linear_speed_mps"


def test_linear_speed_at_limit_is_accepted() -> None:
    request = parse_request(forward(0.10), LIMITS)
    assert request.command is not None
    assert request.command.linear_speed_mps == 0.10


@pytest.mark.parametrize("speed", [0, 1.01, -0.5, False])
def test_invalid_angular_speed(speed: object) -> None:
    raw = envelope("command", {"action": "right", "angular_speed_radps": speed, "duration_ms": 1})
    assert _error(raw).code is ErrorCode.INVALID_VALUE


@pytest.mark.parametrize("duration", [0, -1, 3001, 1.5, True, "100", None])
def test_invalid_duration(duration: object) -> None:
    error = _error(forward(0.05, duration))
    assert error.code is ErrorCode.INVALID_VALUE
    assert error.details["field"] == "payload.duration_ms"


def test_configured_limits_are_stricter_than_caps() -> None:
    from robot_bridge.protocol.validation import MotionLimits

    strict = MotionLimits(0.05, 0.5, 1000)
    with pytest.raises(BridgeError):
        parse_request(forward(0.06), strict)
    with pytest.raises(BridgeError):
        parse_request(forward(0.05, 1001), strict)


def test_peek_ids_only_returns_valid_identifiers() -> None:
    assert peek_ids({"request_id": "a", "correlation_id": "b"}) == ("a", "b")
    assert peek_ids({"request_id": "bad id", "correlation_id": 3}) == (None, None)


def test_validate_response_rejects_inconsistent_envelopes() -> None:
    good = {
        "protocol": "jamswift.robot-bridge",
        "version": "0.1",
        "type": "response",
        "request_id": "a",
        "correlation_id": None,
        "ok": True,
        "payload": {},
        "error": None,
    }
    validate_response(good)
    for change in (
        {"ok": "yes"},
        {"payload": None},
        {"type": "command"},
        {"ok": False},
        {"request_id": "bad id"},
    ):
        with pytest.raises(BridgeError):
            validate_response({**good, **change})
    bad_error = {**good, "ok": False, "payload": None}
    bad_error["error"] = {"code": "NOPE", "message": "", "details": {}}
    with pytest.raises(BridgeError):
        validate_response(bad_error)
