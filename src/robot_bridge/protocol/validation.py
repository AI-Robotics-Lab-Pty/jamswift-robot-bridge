import math
from collections.abc import Mapping
from dataclasses import dataclass

from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.protocol.constants import (
    ID_PATTERN,
    MAX_TTL_MS,
    MIN_TTL_MS,
    PROTOCOL_NAME,
    PROTOCOL_VERSION,
    RESPONSE_TYPE,
)
from robot_bridge.protocol.messages import (
    ANGULAR_ACTIONS,
    Action,
    MessageType,
    MotionCommand,
    Request,
)

REQUEST_FIELDS = frozenset(
    {"protocol", "version", "type", "request_id", "correlation_id", "ttl_ms", "payload"}
)
RESPONSE_FIELDS = frozenset(
    {"protocol", "version", "type", "request_id", "correlation_id", "ok", "payload", "error"}
)
ERROR_FIELDS = frozenset({"code", "message", "details"})
LINEAR_COMMAND_FIELDS = frozenset({"action", "linear_speed_mps", "duration_ms"})
ANGULAR_COMMAND_FIELDS = frozenset({"action", "angular_speed_radps", "duration_ms"})


@dataclass(frozen=True, slots=True)
class MotionLimits:
    max_linear_speed_mps: float
    max_angular_speed_radps: float
    max_duration_ms: int

    def to_dict(self) -> dict[str, object]:
        return {
            "max_linear_speed_mps": self.max_linear_speed_mps,
            "max_angular_speed_radps": self.max_angular_speed_radps,
            "max_duration_ms": self.max_duration_ms,
        }


def is_valid_id(value: object) -> bool:
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def peek_ids(raw: Mapping[str, object]) -> tuple[str | None, str | None]:
    request_id = raw.get("request_id")
    correlation_id = raw.get("correlation_id")
    return (
        request_id if isinstance(request_id, str) and is_valid_id(request_id) else None,
        correlation_id if isinstance(correlation_id, str) and is_valid_id(correlation_id) else None,
    )


def parse_request(raw: Mapping[str, object], limits: MotionLimits) -> Request:
    if "protocol" in raw and raw["protocol"] != PROTOCOL_NAME:
        raise BridgeError(ErrorCode.UNSUPPORTED_PROTOCOL, details={"field": "protocol"})
    if "version" in raw and raw["version"] != PROTOCOL_VERSION:
        raise BridgeError(
            ErrorCode.UNSUPPORTED_VERSION,
            details={"field": "version", "supported": [PROTOCOL_VERSION]},
        )
    _require_exact_fields(raw, REQUEST_FIELDS, None)
    message_type = _parse_type(raw["type"])
    request_id = _parse_id(raw["request_id"], "request_id")
    correlation_id = _parse_id(raw["correlation_id"], "correlation_id")
    ttl_ms = _parse_ttl(raw["ttl_ms"])
    payload = raw["payload"]
    if not isinstance(payload, dict):
        raise _invalid_message("payload", "payload must be a JSON object.")
    command = None
    if message_type is MessageType.COMMAND:
        command = _parse_command(payload, limits)
    elif payload:
        _require_exact_fields(payload, frozenset(), "payload")
    return Request(message_type, request_id, correlation_id, ttl_ms, command)


def validate_response(raw: Mapping[str, object]) -> None:
    _require_exact_fields(raw, RESPONSE_FIELDS, None)
    if raw["protocol"] != PROTOCOL_NAME:
        raise BridgeError(ErrorCode.UNSUPPORTED_PROTOCOL, details={"field": "protocol"})
    if raw["version"] != PROTOCOL_VERSION:
        raise BridgeError(ErrorCode.UNSUPPORTED_VERSION, details={"field": "version"})
    if raw["type"] != RESPONSE_TYPE:
        raise _invalid_message("type", "type must be 'response'.")
    for field in ("request_id", "correlation_id"):
        value = raw[field]
        if value is not None and not is_valid_id(value):
            raise _invalid_message(field, f"{field} must be a valid identifier or null.")
    ok = raw["ok"]
    if not isinstance(ok, bool):
        raise _invalid_message("ok", "ok must be a boolean.")
    payload = raw["payload"]
    error = raw["error"]
    if ok:
        if not isinstance(payload, dict) or error is not None:
            raise _invalid_message("payload", "a successful response needs a payload object.")
        return
    if payload is not None or not isinstance(error, dict):
        raise _invalid_message("error", "an error response needs an error object.")
    _require_exact_fields(error, ERROR_FIELDS, "error")
    if error["code"] not in {code.value for code in ErrorCode}:
        raise _invalid_message("error.code", "error.code is not a known error code.")
    if not isinstance(error["message"], str) or not isinstance(error["details"], dict):
        raise _invalid_message("error", "error.message and error.details have invalid types.")


def _parse_type(value: object) -> MessageType:
    if not isinstance(value, str):
        raise _invalid_message("type", "type must be a string.")
    try:
        return MessageType(value)
    except ValueError:
        raise BridgeError(
            ErrorCode.UNKNOWN_MESSAGE_TYPE,
            details={"field": "type", "allowed": [item.value for item in MessageType]},
        ) from None


def _parse_id(value: object, field: str) -> str:
    if not isinstance(value, str) or not is_valid_id(value):
        raise _invalid_message(field, f"{field} must match [A-Za-z0-9._-]{{1,64}}.")
    return value


def _parse_ttl(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _invalid_message("ttl_ms", "ttl_ms must be an integer.")
    if not MIN_TTL_MS <= value <= MAX_TTL_MS:
        raise BridgeError(
            ErrorCode.INVALID_VALUE,
            f"ttl_ms must be between {MIN_TTL_MS} and {MAX_TTL_MS}.",
            details={"field": "ttl_ms"},
        )
    return value


def _parse_command(payload: Mapping[str, object], limits: MotionLimits) -> MotionCommand:
    if "action" not in payload:
        raise _invalid_message("payload.action", "payload.action is required.")
    raw_action = payload["action"]
    if not isinstance(raw_action, str):
        raise _invalid_message("payload.action", "payload.action must be a string.")
    try:
        action = Action(raw_action)
    except ValueError:
        raise BridgeError(
            ErrorCode.UNKNOWN_ACTION,
            details={"field": "payload.action", "allowed": [item.value for item in Action]},
        ) from None
    if action in ANGULAR_ACTIONS:
        _require_exact_fields(payload, ANGULAR_COMMAND_FIELDS, "payload")
        angular = _parse_speed(
            payload["angular_speed_radps"],
            "payload.angular_speed_radps",
            limits.max_angular_speed_radps,
        )
        linear = 0.0
    else:
        _require_exact_fields(payload, LINEAR_COMMAND_FIELDS, "payload")
        linear = _parse_speed(
            payload["linear_speed_mps"], "payload.linear_speed_mps", limits.max_linear_speed_mps
        )
        angular = 0.0
    duration = _parse_duration(payload["duration_ms"], limits.max_duration_ms)
    return MotionCommand(action, linear, angular, duration)


def _parse_speed(value: object, field: str, maximum: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not 0 < value <= maximum
    ):
        raise BridgeError(
            ErrorCode.INVALID_VALUE,
            f"{field} must be a finite number greater than 0 and at most {maximum}.",
            details={"field": field, "max": maximum},
        )
    return float(value)


def _parse_duration(value: object, maximum: int) -> int:
    field = "payload.duration_ms"
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise BridgeError(
            ErrorCode.INVALID_VALUE,
            f"{field} must be an integer between 1 and {maximum}.",
            details={"field": field, "max": maximum},
        )
    return value


def _require_exact_fields(
    raw: Mapping[str, object], allowed: frozenset[str], prefix: str | None
) -> None:
    location = f"{prefix}." if prefix else ""
    unknown = sorted(str(key) for key in raw if key not in allowed)
    if unknown:
        raise _invalid_message(
            location + unknown[0][:64], f"Unknown field: {location}{unknown[0][:64]}."
        )
    missing = sorted(name for name in allowed if name not in raw)
    if missing:
        raise _invalid_message(location + missing[0], f"Missing field: {location}{missing[0]}.")


def _invalid_message(field: str, message: str) -> BridgeError:
    return BridgeError(ErrorCode.INVALID_MESSAGE, message, details={"field": field})
