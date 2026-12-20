from pathlib import Path

import pytest

from helpers import config
from robot_bridge.config import REQUIRED_ENV, BridgeConfig
from robot_bridge.dotenv import parse_dotenv
from robot_bridge.errors import BridgeError, ErrorCode

EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


def test_env_example_is_complete_and_valid() -> None:
    values = parse_dotenv(EXAMPLE.read_text(encoding="utf-8"))
    assert set(values) == set(REQUIRED_ENV)
    loaded = BridgeConfig.from_env(values)
    assert loaded.host == "127.0.0.1"
    assert loaded.port == 8765
    assert loaded.adapter == "mock"
    assert loaded.limits.max_linear_speed_mps == 0.10


def test_missing_file_lists_every_variable(tmp_path: Path) -> None:
    with pytest.raises(BridgeError) as excinfo:
        BridgeConfig.from_env_file(tmp_path / ".env")
    assert excinfo.value.code is ErrorCode.INVALID_CONFIG
    assert excinfo.value.details["missing"] == list(REQUIRED_ENV)


def test_missing_and_empty_variables_are_listed_without_values(tmp_path: Path) -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    text = text.replace("BRIDGE_PORT=8765\n", "").replace(
        "BRIDGE_LOG_LEVEL=INFO", "BRIDGE_LOG_LEVEL="
    )
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BridgeError) as excinfo:
        BridgeConfig.from_env_file(path)
    assert excinfo.value.details["missing"] == ["BRIDGE_PORT", "BRIDGE_LOG_LEVEL"]
    assert "8765" not in str(excinfo.value)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com", ""])
def test_non_loopback_host_is_refused(host: str) -> None:
    with pytest.raises(BridgeError) as excinfo:
        config(host=host)
    assert excinfo.value.code is ErrorCode.INVALID_CONFIG


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_loopback_hosts_are_accepted(host: str) -> None:
    assert config(host=host).host == host


def test_ros2_adapter_is_not_implemented() -> None:
    with pytest.raises(BridgeError, match="not implemented"):
        config(adapter="ros2")
    with pytest.raises(BridgeError, match="must be one of"):
        config(adapter="serial")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_linear_speed_mps", 0.11),
        ("max_linear_speed_mps", 0.0),
        ("max_angular_speed_radps", 1.5),
        ("max_duration_ms", 3001),
        ("max_duration_ms", 0),
        ("port", 0),
        ("port", 70000),
        ("max_connections", 0),
        ("max_connections", 65),
        ("idle_timeout_s", float("inf")),
        ("frame_timeout_s", float("nan")),
        ("frame_timeout_s", 0),
        ("watchdog_grace_ms", 0),
        ("dedup_capacity", 0),
        ("log_level", "TRACE"),
        ("max_duration_ms", True),
    ],
)
def test_invalid_values_are_refused(field: str, value: object) -> None:
    with pytest.raises(BridgeError) as excinfo:
        config(**{field: value})
    assert excinfo.value.code is ErrorCode.INVALID_CONFIG
    assert "variable" in excinfo.value.details


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("BRIDGE_PORT", "abc"),
        ("BRIDGE_MAX_LINEAR_SPEED_MPS", "fast"),
        ("BRIDGE_MAX_LINEAR_SPEED_MPS", "nan"),
        ("BRIDGE_IDLE_TIMEOUT_S", "inf"),
    ],
)
def test_unparseable_values_name_the_variable_only(name: str, raw: str) -> None:
    values = parse_dotenv(EXAMPLE.read_text(encoding="utf-8"))
    values[name] = raw
    with pytest.raises(BridgeError) as excinfo:
        BridgeConfig.from_env(values)
    assert excinfo.value.details == {"variable": name}
    assert raw not in str(excinfo.value)


@pytest.mark.parametrize(
    ("idle_timeout_s", "max_duration_ms", "watchdog_grace_ms"),
    [
        (3.25, 3000, 250),
        (3.0, 3000, 250),
        (1.0, 3000, 250),
        (0.2, 100, 100),
        (5.0, 1, 5000),
    ],
)
def test_idle_timeout_not_above_motion_window_is_refused(
    idle_timeout_s: float, max_duration_ms: int, watchdog_grace_ms: int
) -> None:
    with pytest.raises(BridgeError) as excinfo:
        config(
            idle_timeout_s=idle_timeout_s,
            max_duration_ms=max_duration_ms,
            watchdog_grace_ms=watchdog_grace_ms,
        )
    assert excinfo.value.code is ErrorCode.INVALID_CONFIG
    assert excinfo.value.details == {
        "variable": "BRIDGE_IDLE_TIMEOUT_S",
        "related": ["BRIDGE_MAX_DURATION_MS", "BRIDGE_WATCHDOG_GRACE_MS"],
    }
    message = str(excinfo.value)
    assert "BRIDGE_MAX_DURATION_MS" in message
    assert "BRIDGE_WATCHDOG_GRACE_MS" in message
    assert str(max_duration_ms) not in message


@pytest.mark.parametrize(
    ("idle_timeout_s", "max_duration_ms", "watchdog_grace_ms"),
    [
        (3.251, 3000, 250),
        (30.0, 3000, 250),
        (0.2, 100, 50),
        (5.002, 1, 5000),
    ],
)
def test_idle_timeout_above_motion_window_is_accepted(
    idle_timeout_s: float, max_duration_ms: int, watchdog_grace_ms: int
) -> None:
    loaded = config(
        idle_timeout_s=idle_timeout_s,
        max_duration_ms=max_duration_ms,
        watchdog_grace_ms=watchdog_grace_ms,
    )
    assert loaded.idle_timeout_s == idle_timeout_s
    assert loaded.max_duration_ms == max_duration_ms
    assert loaded.watchdog_grace_ms == watchdog_grace_ms


def test_inconsistent_env_file_is_refused_at_startup(tmp_path: Path) -> None:
    values = parse_dotenv(EXAMPLE.read_text(encoding="utf-8"))
    values["BRIDGE_IDLE_TIMEOUT_S"] = "3"
    path = tmp_path / ".env"
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")
    with pytest.raises(BridgeError) as excinfo:
        BridgeConfig.from_env_file(path)
    assert excinfo.value.code is ErrorCode.INVALID_CONFIG
    assert excinfo.value.details["variable"] == "BRIDGE_IDLE_TIMEOUT_S"


def test_values_are_normalized() -> None:
    values = parse_dotenv(EXAMPLE.read_text(encoding="utf-8"))
    values["BRIDGE_ADAPTER"] = " MOCK "
    values["BRIDGE_LOG_LEVEL"] = "debug"
    loaded = BridgeConfig.from_env(values)
    assert loaded.adapter == "mock"
    assert loaded.log_level == "DEBUG"
