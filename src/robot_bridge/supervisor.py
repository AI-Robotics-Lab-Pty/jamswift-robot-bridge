import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from robot_bridge.adapters.base import RobotAdapter
from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.logs import log_event
from robot_bridge.protocol.messages import (
    CommandState,
    MotionCommand,
    MotionState,
    StopReason,
)

logger = logging.getLogger(__name__)

WATCHDOG_LOCK_TIMEOUT_S = 0.5


@dataclass(slots=True)
class CommandRecord:
    request_id: str
    correlation_id: str
    command: MotionCommand
    state: CommandState
    started_at: float | None = None
    finished_at: float | None = None
    stop_reason: StopReason | None = None

    def to_dict(self, now: float) -> dict[str, object]:
        elapsed_ms = 0
        if self.started_at is not None:
            end = self.finished_at if self.finished_at is not None else now
            elapsed_ms = max(0, round((end - self.started_at) * 1000))
        return {
            "request_id": self.request_id,
            "correlation_id": self.correlation_id,
            "action": self.command.action.value,
            "linear_speed_mps": self.command.linear_speed_mps,
            "angular_speed_radps": self.command.angular_speed_radps,
            "duration_ms": self.command.duration_ms,
            "state": self.state.value,
            "stop_reason": self.stop_reason.value if self.stop_reason else None,
            "elapsed_ms": elapsed_ms,
        }


@dataclass(frozen=True, slots=True)
class ActiveMotion:
    record: CommandRecord
    owner: object
    deadline: float


@dataclass(frozen=True, slots=True)
class SupervisorSnapshot:
    motion_state: MotionState
    active_command: dict[str, object] | None
    last_command: dict[str, object] | None
    last_stop_reason: str | None


@dataclass(frozen=True, slots=True)
class StopOutcome:
    stopped: bool
    command: dict[str, object] | None


class MotionSupervisor:
    def __init__(
        self,
        adapter: RobotAdapter,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._adapter = adapter
        self._clock = clock
        self._lock = threading.Lock()
        self._active: ActiveMotion | None = None
        self._last: CommandRecord | None = None
        self._last_stop_reason: StopReason | None = None
        self._accepting = True

    @property
    def adapter(self) -> RobotAdapter:
        return self._adapter

    def active_motion(self) -> ActiveMotion | None:
        return self._active

    def start(
        self,
        command: MotionCommand,
        *,
        request_id: str,
        correlation_id: str,
        owner: object,
        received_at: float,
        ttl_ms: int,
    ) -> dict[str, object]:
        with self._lock:
            if not self._accepting:
                raise BridgeError(ErrorCode.SHUTTING_DOWN)
            if self._active is not None:
                raise BridgeError(
                    ErrorCode.ROBOT_BUSY,
                    details={"active_request_id": self._active.record.request_id},
                )
            now = self._clock()
            if now > received_at + ttl_ms / 1000.0:
                raise BridgeError(ErrorCode.STALE_COMMAND, details={"ttl_ms": ttl_ms})
            if not self._adapter.is_ready():
                raise BridgeError(ErrorCode.ADAPTER_UNAVAILABLE)
            record = CommandRecord(request_id, correlation_id, command, CommandState.ACCEPTED)
            record.state = CommandState.DISPATCHED
            linear, angular = command.velocities()
            try:
                self._adapter.start_motion(linear, angular)
            except Exception:
                logger.exception("adapter start_motion failed request_id=%s", request_id)
                self._fail(record, now)
                raise BridgeError(ErrorCode.ADAPTER_FAILURE) from None
            started = self._clock()
            record.state = CommandState.EXECUTING
            record.started_at = started
            self._active = ActiveMotion(record, owner, started + command.duration_ms / 1000.0)
            log_event(
                logger,
                logging.INFO,
                "motion_started",
                request_id=request_id,
                correlation_id=correlation_id,
                action=command.action.value,
                duration_ms=command.duration_ms,
            )
            return record.to_dict(started)

    def stop(self, reason: StopReason) -> StopOutcome:
        with self._lock:
            return self._stop_locked(reason)

    def stop_if_owner(self, owner: object, reason: StopReason) -> bool:
        with self._lock:
            active = self._active
            if active is None or active.owner is not owner:
                return False
            try:
                self._stop_locked(reason)
            except BridgeError:
                return False
            return True

    def tick(self) -> None:
        with self._lock:
            active = self._active
            if active is None or self._clock() < active.deadline:
                return
            try:
                self._stop_locked(StopReason.DURATION_ELAPSED, final_state=CommandState.COMPLETED)
            except BridgeError:
                return

    def record_watchdog_stop(self, motion: ActiveMotion) -> bool:
        if not self._lock.acquire(timeout=WATCHDOG_LOCK_TIMEOUT_S):
            return False
        try:
            if self._active is not motion:
                return False
            self._finish(motion.record, CommandState.STOPPED, StopReason.WATCHDOG, self._clock())
            return True
        finally:
            self._lock.release()

    def shutdown(self) -> StopOutcome:
        with self._lock:
            self._accepting = False
            return self._stop_locked(StopReason.SHUTDOWN)

    def snapshot(self) -> SupervisorSnapshot:
        with self._lock:
            now = self._clock()
            active = self._active
            return SupervisorSnapshot(
                motion_state=MotionState.MOVING if active else MotionState.IDLE,
                active_command=active.record.to_dict(now) if active else None,
                last_command=self._last.to_dict(now) if self._last else None,
                last_stop_reason=self._last_stop_reason.value if self._last_stop_reason else None,
            )

    def _stop_locked(
        self, reason: StopReason, *, final_state: CommandState = CommandState.STOPPED
    ) -> StopOutcome:
        active = self._active
        try:
            self._adapter.stop()
        except Exception:
            logger.exception("adapter stop failed reason=%s", reason.value)
            raise BridgeError(ErrorCode.ADAPTER_FAILURE) from None
        if active is None:
            return StopOutcome(False, None)
        now = self._clock()
        self._finish(active.record, final_state, reason, now)
        return StopOutcome(True, active.record.to_dict(now))

    def _finish(
        self, record: CommandRecord, state: CommandState, reason: StopReason, now: float
    ) -> None:
        record.state = state
        record.stop_reason = reason
        record.finished_at = now
        self._active = None
        self._last = record
        self._last_stop_reason = reason
        log_event(
            logger,
            logging.INFO,
            "motion_finished",
            request_id=record.request_id,
            correlation_id=record.correlation_id,
            state=state.value,
            reason=reason.value,
        )

    def _fail(self, record: CommandRecord, now: float) -> None:
        record.state = CommandState.FAILED
        record.stop_reason = StopReason.ADAPTER_FAILURE
        record.finished_at = now
        self._last = record
        self._last_stop_reason = StopReason.ADAPTER_FAILURE
        try:
            self._adapter.stop()
        except Exception:
            logger.exception("adapter stop after failed start also failed")
