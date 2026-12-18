from abc import ABC, abstractmethod
from dataclasses import dataclass


class AdapterError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Odometry:
    x_m: float
    y_m: float
    theta_rad: float
    linear_mps: float
    angular_radps: float

    def to_dict(self) -> dict[str, object]:
        return {
            "x_m": self.x_m,
            "y_m": self.y_m,
            "theta_rad": self.theta_rad,
            "linear_mps": self.linear_mps,
            "angular_radps": self.angular_radps,
        }


class RobotAdapter(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def is_ready(self) -> bool: ...

    @abstractmethod
    def start_motion(self, linear_mps: float, angular_radps: float) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def read_odometry(self) -> Odometry: ...
