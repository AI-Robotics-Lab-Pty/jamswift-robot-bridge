import itertools
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from robot_bridge import __version__
from robot_bridge.dedup import RequestDeduplicator
from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.logs import log_event
from robot_bridge.protocol.codec import decode_message
from robot_bridge.protocol.constants import PROTOCOL_VERSION
from robot_bridge.protocol.messages import (
    MessageType,
    Request,
    StopReason,
    error_response,
    success_response,
)
from robot_bridge.protocol.validation import MotionLimits, parse_request, peek_ids
from robot_bridge.supervisor import MotionSupervisor

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ConnectionStats:
    active: int
    max: int


@dataclass(slots=True)
class Session:
    session_id: int
    stop_only: bool = False


class RequestDispatcher:
    def __init__(
        self,
        supervisor: MotionSupervisor,
        limits: MotionLimits,
        deduplicator: RequestDeduplicator,
        connection_stats: Callable[[], ConnectionStats],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._supervisor = supervisor
        self._limits = limits
        self._dedup = deduplicator
        self._connection_stats = connection_stats
        self._clock = clock
        self._started_at = clock()
        self._sequence = itertools.count(1)
        self._sequence_lock = threading.Lock()

    def handle_frame(self, body: bytes, session: Session, received_at: float) -> dict[str, object]:
        request_id: str | None = None
        correlation_id: str | None = None
        message_type = "-"
        try:
            raw = decode_message(body)
            request_id, correlation_id = peek_ids(raw)
            request = parse_request(raw, self._limits)
            message_type = request.type.value
            response = self._dispatch(request, session, received_at)
        except BridgeError as error:
            response = error_response(request_id, correlation_id, error)
            code = error.code.value
        except Exception:
            logger.exception("unexpected error while handling request_id=%s", request_id)
            response = error_response(
                request_id, correlation_id, BridgeError(ErrorCode.INTERNAL_ERROR)
            )
            code = ErrorCode.INTERNAL_ERROR.value
        else:
            code = "OK"
        log_event(
            logger,
            logging.INFO,
            "request",
            session=session.session_id,
            request_id=request_id,
            correlation_id=correlation_id,
            type=message_type,
            result=code,
        )
        return response

    def error_for(self, error: BridgeError) -> dict[str, object]:
        return error_response(None, None, error)

    def _dispatch(
        self, request: Request, session: Session, received_at: float
    ) -> dict[str, object]:
        if request.type is MessageType.STOP:
            self._dedup.register(request.request_id)
            return self._ok(request, self._stop())
        if session.stop_only:
            raise BridgeError(ErrorCode.STOP_ONLY_CONNECTION)
        if not self._dedup.register(request.request_id):
            raise BridgeError(ErrorCode.DUPLICATE_REQUEST, details={"field": "request_id"})
        if request.type is MessageType.COMMAND:
            command = request.command
            if command is None:
                raise BridgeError(ErrorCode.INTERNAL_ERROR)
            record = self._supervisor.start(
                command,
                request_id=request.request_id,
                correlation_id=request.correlation_id,
                owner=session,
                received_at=received_at,
                ttl_ms=request.ttl_ms,
            )
            return self._ok(request, {"command": record})
        if request.type is MessageType.STATUS:
            return self._ok(request, self.status_payload())
        if request.type is MessageType.TELEMETRY:
            return self._ok(request, self.telemetry_payload())
        return self._ok(request, {"pong": True})

    def _stop(self) -> dict[str, object]:
        outcome = self._supervisor.stop(StopReason.STOP_COMMAND)
        return {"stopped": outcome.stopped, "motion_state": "idle", "command": outcome.command}

    def status_payload(self) -> dict[str, object]:
        snapshot = self._supervisor.snapshot()
        stats = self._connection_stats()
        adapter = self._supervisor.adapter
        return {
            "bridge_version": __version__,
            "protocol_version": PROTOCOL_VERSION,
            "adapter": adapter.name,
            "adapter_ready": _safe_ready(adapter.is_ready),
            "motion_state": snapshot.motion_state.value,
            "active_command": snapshot.active_command,
            "last_command": snapshot.last_command,
            "limits": self._limits.to_dict(),
            "connections": {"active": stats.active, "max": stats.max},
            "uptime_ms": self._uptime_ms(),
        }

    def telemetry_payload(self) -> dict[str, object]:
        snapshot = self._supervisor.snapshot()
        adapter = self._supervisor.adapter
        try:
            odometry = adapter.read_odometry().to_dict()
        except Exception:
            logger.exception("adapter read_odometry failed")
            raise BridgeError(ErrorCode.ADAPTER_FAILURE) from None
        with self._sequence_lock:
            sequence = next(self._sequence)
        return {
            "source": adapter.name,
            "simulated": True,
            "sequence": sequence,
            "motion_state": snapshot.motion_state.value,
            "active_command": snapshot.active_command,
            "last_command": snapshot.last_command,
            "last_stop_reason": snapshot.last_stop_reason,
            "odometry": odometry,
            "uptime_ms": self._uptime_ms(),
        }

    def _uptime_ms(self) -> int:
        return max(0, round((self._clock() - self._started_at) * 1000))

    def _ok(self, request: Request, payload: dict[str, object]) -> dict[str, object]:
        return success_response(request.request_id, request.correlation_id, payload)


def _safe_ready(is_ready: Callable[[], bool]) -> bool:
    try:
        return bool(is_ready())
    except Exception:
        logger.exception("adapter is_ready failed")
        return False
