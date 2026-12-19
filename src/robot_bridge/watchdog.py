import logging
import time
from collections.abc import Callable

from robot_bridge.adapters.base import RobotAdapter
from robot_bridge.logs import log_event
from robot_bridge.supervisor import MotionSupervisor

logger = logging.getLogger(__name__)


class MotionWatchdog:
    def __init__(
        self,
        supervisor: MotionSupervisor,
        adapter: RobotAdapter,
        *,
        grace_ms: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._supervisor = supervisor
        self._adapter = adapter
        self._grace_s = grace_ms / 1000.0
        self._clock = clock

    def check(self) -> bool:
        motion = self._supervisor.active_motion()
        if motion is None or self._clock() <= motion.deadline + self._grace_s:
            return False
        try:
            self._adapter.stop()
        except Exception:
            logger.exception("watchdog adapter stop failed")
            return False
        recorded = self._supervisor.record_watchdog_stop(motion)
        log_event(
            logger,
            logging.WARNING,
            "watchdog_stop",
            request_id=motion.record.request_id,
            correlation_id=motion.record.correlation_id,
            recorded=recorded,
        )
        return True
