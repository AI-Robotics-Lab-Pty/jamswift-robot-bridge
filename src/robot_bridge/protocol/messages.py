from dataclasses import dataclass
from enum import StrEnum

from robot_bridge.errors import BridgeError
from robot_bridge.protocol.constants import PROTOCOL_NAME, PROTOCOL_VERSION, RESPONSE_TYPE


class MessageType(StrEnum):
    COMMAND = "command"
    STOP = "stop"
    STATUS = "status"
    TELEMETRY = "telemetry"
    PING = "ping"


class Action(StrEnum):
    FORWARD = "forward"
    BACKWARD = "backward"
    LEFT = "left"
    RIGHT = "right"


class CommandState(StrEnum):
    ACCEPTED = "accepted"
    DISPATCHED = "dispatched"
    EXECUTING = "executing"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


class StopReason(StrEnum):
    STOP_COMMAND = "stop_command"
    DURATION_ELAPSED = "duration_elapsed"
    CLIENT_DISCONNECTED = "client_disconnected"
    WATCHDOG = "watchdog"
    SHUTDOWN = "shutdown"
    ADAPTER_FAILURE = "adapter_failure"


class MotionState(StrEnum):
    IDLE = "idle"
    MOVING = "moving"


LINEAR_ACTIONS = frozenset({Action.FORWARD, Action.BACKWARD})
ANGULAR_ACTIONS = frozenset({Action.LEFT, Action.RIGHT})


@dataclass(frozen=True, slots=True)
class MotionCommand:
    action: Action
    linear_speed_mps: float
    angular_speed_radps: float
    duration_ms: int

    def velocities(self) -> tuple[float, float]:
        if self.action is Action.FORWARD:
            return self.linear_speed_mps, 0.0
        if self.action is Action.BACKWARD:
            return -self.linear_speed_mps, 0.0
        if self.action is Action.LEFT:
            return 0.0, self.angular_speed_radps
        return 0.0, -self.angular_speed_radps


@dataclass(frozen=True, slots=True)
class Request:
    type: MessageType
    request_id: str
    correlation_id: str
    ttl_ms: int
    command: MotionCommand | None = None


def success_response(
    request_id: str | None, correlation_id: str | None, payload: dict[str, object]
) -> dict[str, object]:
    return {
        "protocol": PROTOCOL_NAME,
        "version": PROTOCOL_VERSION,
        "type": RESPONSE_TYPE,
        "request_id": request_id,
        "correlation_id": correlation_id,
        "ok": True,
        "payload": payload,
        "error": None,
    }


def error_response(
    request_id: str | None, correlation_id: str | None, error: BridgeError
) -> dict[str, object]:
    return {
        "protocol": PROTOCOL_NAME,
        "version": PROTOCOL_VERSION,
        "type": RESPONSE_TYPE,
        "request_id": request_id,
        "correlation_id": correlation_id,
        "ok": False,
        "payload": None,
        "error": error.to_dict(),
    }
