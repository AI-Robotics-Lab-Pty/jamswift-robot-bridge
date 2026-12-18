import json
import socket
import struct
from pathlib import Path

from robot_bridge.adapters.base import AdapterError, Odometry, RobotAdapter
from robot_bridge.adapters.mock import MockAdapter
from robot_bridge.config import BridgeConfig
from robot_bridge.protocol.validation import MotionLimits

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples" / "messages"
LIMITS = MotionLimits(max_linear_speed_mps=0.10, max_angular_speed_radps=1.0, max_duration_ms=3000)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RecordingAdapter(RobotAdapter):
    def __init__(self, clock: FakeClock | None = None) -> None:
        self._inner = MockAdapter(clock=clock) if clock is not None else MockAdapter()
        self.ready = True
        self.fail_start = False
        self.fail_stop = False
        self.fail_odometry = False
        self.starts: list[tuple[float, float]] = []
        self.stop_calls = 0

    @property
    def name(self) -> str:
        return "mock"

    def is_ready(self) -> bool:
        return self.ready

    def start_motion(self, linear_mps: float, angular_radps: float) -> None:
        if self.fail_start:
            raise AdapterError("start failed")
        self.starts.append((linear_mps, angular_radps))
        self._inner.start_motion(linear_mps, angular_radps)

    def stop(self) -> None:
        self.stop_calls += 1
        if self.fail_stop:
            raise AdapterError("stop failed")
        self._inner.stop()

    def read_odometry(self) -> Odometry:
        if self.fail_odometry:
            raise AdapterError("odometry failed")
        return self._inner.read_odometry()


def envelope(
    message_type: str = "ping",
    payload: object | None = None,
    *,
    request_id: str = "req-1",
    correlation_id: str = "corr-1",
    ttl_ms: object = 2000,
) -> dict[str, object]:
    return {
        "protocol": "jamswift.robot-bridge",
        "version": "0.1",
        "type": message_type,
        "request_id": request_id,
        "correlation_id": correlation_id,
        "ttl_ms": ttl_ms,
        "payload": {} if payload is None else payload,
    }


def forward(
    speed: object = 0.05, duration: object = 1000, *, request_id: str = "req-cmd"
) -> dict[str, object]:
    return envelope(
        "command",
        {"action": "forward", "linear_speed_mps": speed, "duration_ms": duration},
        request_id=request_id,
    )


def frame(message: dict[str, object] | bytes) -> bytes:
    body = message if isinstance(message, bytes) else json.dumps(message).encode("utf-8")
    return struct.pack(">I", len(body)) + body


def load_example(name: str) -> dict[str, object]:
    return json.loads((EXAMPLES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def config(**overrides: object) -> BridgeConfig:
    values: dict[str, object] = {
        "host": "127.0.0.1",
        "port": 8765,
        "adapter": "mock",
        "max_connections": 4,
        "idle_timeout_s": 30.0,
        "frame_timeout_s": 5.0,
        "max_linear_speed_mps": 0.10,
        "max_angular_speed_radps": 1.0,
        "max_duration_ms": 3000,
        "watchdog_grace_ms": 250,
        "dedup_capacity": 1024,
        "log_level": "INFO",
    }
    values.update(overrides)
    return BridgeConfig(**values)


class FrameClient:
    def __init__(self, address: tuple[str, int], timeout_s: float = 2.0) -> None:
        self.sock = socket.create_connection(address, timeout=timeout_s)
        self._buffer = b""

    def send(self, message: dict[str, object] | bytes) -> None:
        self.sock.sendall(frame(message))

    def send_raw(self, data: bytes) -> None:
        self.sock.sendall(data)

    def receive(self) -> dict[str, object]:
        header = self._read_exact(4)
        (length,) = struct.unpack(">I", header)
        return json.loads(self._read_exact(length).decode("utf-8"))

    def request(self, message: dict[str, object]) -> dict[str, object]:
        self.send(message)
        return self.receive()

    def is_closed_by_peer(self) -> bool:
        try:
            return self.sock.recv(1) == b""
        except ConnectionError:
            return True

    def close(self) -> None:
        self.sock.close()

    def _read_exact(self, size: int) -> bytes:
        while len(self._buffer) < size:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self._buffer += chunk
        data, self._buffer = self._buffer[:size], self._buffer[size:]
        return data
