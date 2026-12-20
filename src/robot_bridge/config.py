import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from robot_bridge.dotenv import DEFAULT_ENV_FILE, load_required_env, missing_variables
from robot_bridge.errors import ConfigError
from robot_bridge.network import is_loopback_host
from robot_bridge.protocol.validation import MotionLimits

HARD_MAX_LINEAR_SPEED_MPS: Final = 0.10
HARD_MAX_ANGULAR_SPEED_RADPS: Final = 1.0
HARD_MAX_DURATION_MS: Final = 3000

MAX_CONNECTIONS_LIMIT: Final = 64
MAX_IDLE_TIMEOUT_S: Final = 3600.0
MAX_FRAME_TIMEOUT_S: Final = 60.0
MAX_WATCHDOG_GRACE_MS: Final = 5000
MAX_DEDUP_CAPACITY: Final = 100000

SUPPORTED_ADAPTERS: Final = frozenset({"mock"})
KNOWN_UNIMPLEMENTED_ADAPTERS: Final = frozenset({"ros2"})
LOG_LEVELS: Final = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})

ENV_HOST: Final = "BRIDGE_HOST"
ENV_PORT: Final = "BRIDGE_PORT"
ENV_ADAPTER: Final = "BRIDGE_ADAPTER"
ENV_MAX_CONNECTIONS: Final = "BRIDGE_MAX_CONNECTIONS"
ENV_IDLE_TIMEOUT_S: Final = "BRIDGE_IDLE_TIMEOUT_S"
ENV_FRAME_TIMEOUT_S: Final = "BRIDGE_FRAME_TIMEOUT_S"
ENV_MAX_LINEAR_SPEED_MPS: Final = "BRIDGE_MAX_LINEAR_SPEED_MPS"
ENV_MAX_ANGULAR_SPEED_RADPS: Final = "BRIDGE_MAX_ANGULAR_SPEED_RADPS"
ENV_MAX_DURATION_MS: Final = "BRIDGE_MAX_DURATION_MS"
ENV_WATCHDOG_GRACE_MS: Final = "BRIDGE_WATCHDOG_GRACE_MS"
ENV_DEDUP_CAPACITY: Final = "BRIDGE_DEDUP_CAPACITY"
ENV_LOG_LEVEL: Final = "BRIDGE_LOG_LEVEL"

REQUIRED_ENV: Final = (
    ENV_HOST,
    ENV_PORT,
    ENV_ADAPTER,
    ENV_MAX_CONNECTIONS,
    ENV_IDLE_TIMEOUT_S,
    ENV_FRAME_TIMEOUT_S,
    ENV_MAX_LINEAR_SPEED_MPS,
    ENV_MAX_ANGULAR_SPEED_RADPS,
    ENV_MAX_DURATION_MS,
    ENV_WATCHDOG_GRACE_MS,
    ENV_DEDUP_CAPACITY,
    ENV_LOG_LEVEL,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BridgeConfig:
    host: str
    port: int
    adapter: str
    max_connections: int
    idle_timeout_s: float
    frame_timeout_s: float
    max_linear_speed_mps: float
    max_angular_speed_radps: float
    max_duration_ms: int
    watchdog_grace_ms: int
    dedup_capacity: int
    log_level: str

    def __post_init__(self) -> None:
        if not is_loopback_host(self.host):
            raise ConfigError(
                f"{ENV_HOST} must be a loopback address.", details={"variable": ENV_HOST}
            )
        _check_int(self.port, 1, 65535, ENV_PORT)
        if self.adapter in KNOWN_UNIMPLEMENTED_ADAPTERS:
            raise ConfigError(
                f"{ENV_ADAPTER}: the requested adapter is not implemented in this version.",
                details={"variable": ENV_ADAPTER},
            )
        if self.adapter not in SUPPORTED_ADAPTERS:
            raise ConfigError(
                f"{ENV_ADAPTER} must be one of: {', '.join(sorted(SUPPORTED_ADAPTERS))}.",
                details={"variable": ENV_ADAPTER},
            )
        _check_int(self.max_connections, 1, MAX_CONNECTIONS_LIMIT, ENV_MAX_CONNECTIONS)
        _check_float(self.idle_timeout_s, MAX_IDLE_TIMEOUT_S, ENV_IDLE_TIMEOUT_S)
        _check_float(self.frame_timeout_s, MAX_FRAME_TIMEOUT_S, ENV_FRAME_TIMEOUT_S)
        _check_float(self.max_linear_speed_mps, HARD_MAX_LINEAR_SPEED_MPS, ENV_MAX_LINEAR_SPEED_MPS)
        _check_float(
            self.max_angular_speed_radps,
            HARD_MAX_ANGULAR_SPEED_RADPS,
            ENV_MAX_ANGULAR_SPEED_RADPS,
        )
        _check_int(self.max_duration_ms, 1, HARD_MAX_DURATION_MS, ENV_MAX_DURATION_MS)
        _check_int(self.watchdog_grace_ms, 1, MAX_WATCHDOG_GRACE_MS, ENV_WATCHDOG_GRACE_MS)
        _check_int(self.dedup_capacity, 1, MAX_DEDUP_CAPACITY, ENV_DEDUP_CAPACITY)
        if round(self.idle_timeout_s * 1000, 3) <= self.max_duration_ms + self.watchdog_grace_ms:
            raise ConfigError(
                f"{ENV_IDLE_TIMEOUT_S} in milliseconds must be greater than "
                f"{ENV_MAX_DURATION_MS} plus {ENV_WATCHDOG_GRACE_MS}.",
                details={
                    "variable": ENV_IDLE_TIMEOUT_S,
                    "related": [ENV_MAX_DURATION_MS, ENV_WATCHDOG_GRACE_MS],
                },
            )
        if self.log_level not in LOG_LEVELS:
            raise ConfigError(
                f"{ENV_LOG_LEVEL} must be one of: {', '.join(sorted(LOG_LEVELS))}.",
                details={"variable": ENV_LOG_LEVEL},
            )

    @property
    def limits(self) -> MotionLimits:
        return MotionLimits(
            max_linear_speed_mps=self.max_linear_speed_mps,
            max_angular_speed_radps=self.max_angular_speed_radps,
            max_duration_ms=self.max_duration_ms,
        )

    @classmethod
    def from_env_file(cls, path: str | os.PathLike[str] = DEFAULT_ENV_FILE) -> "BridgeConfig":
        return cls.from_env(load_required_env(path, REQUIRED_ENV))

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "BridgeConfig":
        missing = missing_variables(env, REQUIRED_ENV)
        if missing:
            raise ConfigError(
                "Missing required variables in the .env file: " + ", ".join(missing) + ".",
                details={"missing": missing},
            )
        return cls(
            host=env[ENV_HOST].strip(),
            port=_parse_int(env, ENV_PORT),
            adapter=env[ENV_ADAPTER].strip().lower(),
            max_connections=_parse_int(env, ENV_MAX_CONNECTIONS),
            idle_timeout_s=_parse_float(env, ENV_IDLE_TIMEOUT_S),
            frame_timeout_s=_parse_float(env, ENV_FRAME_TIMEOUT_S),
            max_linear_speed_mps=_parse_float(env, ENV_MAX_LINEAR_SPEED_MPS),
            max_angular_speed_radps=_parse_float(env, ENV_MAX_ANGULAR_SPEED_RADPS),
            max_duration_ms=_parse_int(env, ENV_MAX_DURATION_MS),
            watchdog_grace_ms=_parse_int(env, ENV_WATCHDOG_GRACE_MS),
            dedup_capacity=_parse_int(env, ENV_DEDUP_CAPACITY),
            log_level=env[ENV_LOG_LEVEL].strip().upper(),
        )


def _check_int(value: int, low: int, high: int, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ConfigError(
            f"{name} must be an integer between {low} and {high}.", details={"variable": name}
        )


def _check_float(value: float, high: float, name: str) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not 0 < value <= high
    ):
        raise ConfigError(
            f"{name} must be a finite number greater than 0 and at most {high}.",
            details={"variable": name},
        )


def _parse_int(env: Mapping[str, str], name: str) -> int:
    try:
        return int(env[name].strip())
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer.", details={"variable": name}) from exc


def _parse_float(env: Mapping[str, str], name: str) -> float:
    try:
        value = float(env[name].strip())
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number.", details={"variable": name}) from exc
    if not math.isfinite(value):
        raise ConfigError(f"{name} must be a finite number.", details={"variable": name})
    return value
