from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class ErrorCode(StrEnum):
    INVALID_CONFIG = "INVALID_CONFIG"
    INVALID_FRAME_LENGTH = "INVALID_FRAME_LENGTH"
    FRAME_TOO_LARGE = "FRAME_TOO_LARGE"
    INVALID_ENCODING = "INVALID_ENCODING"
    INVALID_JSON = "INVALID_JSON"
    INVALID_MESSAGE = "INVALID_MESSAGE"
    UNSUPPORTED_PROTOCOL = "UNSUPPORTED_PROTOCOL"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"
    UNKNOWN_MESSAGE_TYPE = "UNKNOWN_MESSAGE_TYPE"
    UNKNOWN_ACTION = "UNKNOWN_ACTION"
    INVALID_VALUE = "INVALID_VALUE"
    DUPLICATE_REQUEST = "DUPLICATE_REQUEST"
    STALE_COMMAND = "STALE_COMMAND"
    ROBOT_BUSY = "ROBOT_BUSY"
    STOP_ONLY_CONNECTION = "STOP_ONLY_CONNECTION"
    SERVER_BUSY = "SERVER_BUSY"
    ADAPTER_UNAVAILABLE = "ADAPTER_UNAVAILABLE"
    ADAPTER_FAILURE = "ADAPTER_FAILURE"
    SHUTTING_DOWN = "SHUTTING_DOWN"
    INTERNAL_ERROR = "INTERNAL_ERROR"


DEFAULT_MESSAGES: Final[Mapping[ErrorCode, str]] = MappingProxyType(
    {
        ErrorCode.INVALID_CONFIG: "Invalid bridge configuration.",
        ErrorCode.INVALID_FRAME_LENGTH: "The frame length must be at least 1 byte.",
        ErrorCode.FRAME_TOO_LARGE: "The frame length exceeds the maximum frame size.",
        ErrorCode.INVALID_ENCODING: "The frame body is not valid UTF-8.",
        ErrorCode.INVALID_JSON: "The frame body is not a valid JSON object.",
        ErrorCode.INVALID_MESSAGE: "The message does not match the protocol schema.",
        ErrorCode.UNSUPPORTED_PROTOCOL: "The protocol name is not supported.",
        ErrorCode.UNSUPPORTED_VERSION: "The protocol version is not supported.",
        ErrorCode.UNKNOWN_MESSAGE_TYPE: "The message type is not supported.",
        ErrorCode.UNKNOWN_ACTION: "The command action is not supported.",
        ErrorCode.INVALID_VALUE: "A field value is outside the allowed range.",
        ErrorCode.DUPLICATE_REQUEST: "The request_id was already processed.",
        ErrorCode.STALE_COMMAND: "The command could not be dispatched before its ttl expired.",
        ErrorCode.ROBOT_BUSY: "A motion command is already active; send stop first.",
        ErrorCode.STOP_ONLY_CONNECTION: "This connection only accepts a stop message.",
        ErrorCode.SERVER_BUSY: "No connection slot is available.",
        ErrorCode.ADAPTER_UNAVAILABLE: "The robot adapter is not ready.",
        ErrorCode.ADAPTER_FAILURE: "The robot adapter failed to execute the request.",
        ErrorCode.SHUTTING_DOWN: "The bridge is shutting down.",
        ErrorCode.INTERNAL_ERROR: "An unexpected internal error occurred.",
    }
)

CONNECTION_CLOSING_CODES: Final = frozenset(
    {
        ErrorCode.INVALID_FRAME_LENGTH,
        ErrorCode.FRAME_TOO_LARGE,
        ErrorCode.STOP_ONLY_CONNECTION,
        ErrorCode.SERVER_BUSY,
        ErrorCode.SHUTTING_DOWN,
    }
)


class BridgeError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: str | None = None,
        *,
        details: Mapping[str, object] | None = None,
    ) -> None:
        self.code: ErrorCode = code
        self.message: str = message if message else DEFAULT_MESSAGES[code]
        self.details: dict[str, object] = dict(details) if details else {}
        super().__init__(self.message)

    @property
    def closes_connection(self) -> bool:
        return self.code in CONNECTION_CLOSING_CODES

    def to_dict(self) -> dict[str, object]:
        return {"code": str(self.code), "message": self.message, "details": dict(self.details)}

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


class ConfigError(BridgeError):
    def __init__(self, message: str, *, details: Mapping[str, object] | None = None) -> None:
        super().__init__(ErrorCode.INVALID_CONFIG, message, details=details)
