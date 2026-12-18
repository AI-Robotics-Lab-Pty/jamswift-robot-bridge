import time
from collections.abc import Callable
from typing import Final

from robot_bridge.adapters.base import RobotAdapter
from robot_bridge.adapters.mock import MockAdapter
from robot_bridge.config import BridgeConfig
from robot_bridge.dedup import RequestDeduplicator
from robot_bridge.dispatcher import ConnectionStats, RequestDispatcher
from robot_bridge.errors import ConfigError
from robot_bridge.periodic import PeriodicRunner
from robot_bridge.server import BridgeServer, ServerSettings
from robot_bridge.supervisor import MotionSupervisor
from robot_bridge.watchdog import MotionWatchdog

SUPERVISOR_TICK_S: Final = 0.01
WATCHDOG_INTERVAL_S: Final = 0.05


def create_adapter(config: BridgeConfig, clock: Callable[[], float]) -> RobotAdapter:
    if config.adapter == "mock":
        return MockAdapter(clock=clock)
    raise ConfigError("The configured adapter is not implemented in this version.")


class BridgeApplication:
    def __init__(
        self,
        config: BridgeConfig,
        *,
        adapter: RobotAdapter | None = None,
        clock: Callable[[], float] = time.monotonic,
        port: int | None = None,
    ) -> None:
        self.adapter = adapter if adapter is not None else create_adapter(config, clock)
        self.supervisor = MotionSupervisor(self.adapter, clock=clock)
        self.watchdog = MotionWatchdog(
            self.supervisor, self.adapter, grace_ms=config.watchdog_grace_ms, clock=clock
        )
        deduplicator = RequestDeduplicator(config.dedup_capacity)

        def build_dispatcher(stats: Callable[[], ConnectionStats]) -> RequestDispatcher:
            return RequestDispatcher(
                self.supervisor, config.limits, deduplicator, stats, clock=clock
            )

        settings = ServerSettings(
            host=config.host,
            port=config.port if port is None else port,
            max_connections=config.max_connections,
            idle_timeout_s=config.idle_timeout_s,
            frame_timeout_s=config.frame_timeout_s,
        )
        self.server = BridgeServer(settings, self.supervisor, build_dispatcher, clock=clock)
        self._ticker = PeriodicRunner("bridge-supervisor", SUPERVISOR_TICK_S, self.supervisor.tick)
        self._watchdog_runner = PeriodicRunner(
            "bridge-watchdog", WATCHDOG_INTERVAL_S, self.watchdog.check
        )

    def start(self) -> None:
        self._ticker.start()
        self._watchdog_runner.start()
        self.server.start()

    def close(self) -> None:
        self.server.close()
        self._ticker.stop()
        self._watchdog_runner.stop()
