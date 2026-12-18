import math
import threading
import time
from collections.abc import Callable

from robot_bridge.adapters.base import Odometry, RobotAdapter

_ANGULAR_EPSILON = 1e-12


class MockAdapter(RobotAdapter):
    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._x = 0.0
        self._y = 0.0
        self._theta = 0.0
        self._linear = 0.0
        self._angular = 0.0
        self._updated_at = clock()

    @property
    def name(self) -> str:
        return "mock"

    def is_ready(self) -> bool:
        return True

    def start_motion(self, linear_mps: float, angular_radps: float) -> None:
        with self._lock:
            self._integrate()
            self._linear = linear_mps
            self._angular = angular_radps

    def stop(self) -> None:
        with self._lock:
            self._integrate()
            self._linear = 0.0
            self._angular = 0.0

    def read_odometry(self) -> Odometry:
        with self._lock:
            self._integrate()
            return Odometry(self._x, self._y, self._theta, self._linear, self._angular)

    def _integrate(self) -> None:
        now = self._clock()
        dt = max(0.0, now - self._updated_at)
        self._updated_at = now
        if dt == 0.0:
            return
        if abs(self._angular) < _ANGULAR_EPSILON:
            self._x += self._linear * math.cos(self._theta) * dt
            self._y += self._linear * math.sin(self._theta) * dt
            return
        new_theta = self._theta + self._angular * dt
        radius = self._linear / self._angular
        self._x += radius * (math.sin(new_theta) - math.sin(self._theta))
        self._y -= radius * (math.cos(new_theta) - math.cos(self._theta))
        self._theta = math.atan2(math.sin(new_theta), math.cos(new_theta))
