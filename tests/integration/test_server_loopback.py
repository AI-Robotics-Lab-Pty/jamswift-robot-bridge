import socket
import struct
import time
from collections.abc import Callable, Iterator

import pytest

from helpers import FrameClient, config, envelope, forward, frame
from robot_bridge.app import BridgeApplication
from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.protocol.validation import validate_response
from robot_bridge.server import BridgeServer, ServerSettings

AppFactory = Callable[..., BridgeApplication]


def wait_until(condition: Callable[[], bool], timeout_s: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


@pytest.fixture
def make_app() -> Iterator[AppFactory]:
    apps: list[BridgeApplication] = []

    def factory(**overrides: object) -> BridgeApplication:
        app = BridgeApplication(config(**overrides), port=0)
        app.start()
        apps.append(app)
        return app

    yield factory
    for app in apps:
        app.close()


@pytest.fixture
def clients() -> Iterator[Callable[[BridgeApplication], FrameClient]]:
    opened: list[FrameClient] = []

    def connect(app: BridgeApplication) -> FrameClient:
        client = FrameClient(app.server.address)
        opened.append(client)
        return client

    yield connect
    for client in opened:
        client.close()


def code_of(response: dict[str, object]) -> str | None:
    error = response["error"]
    return str(error["code"]) if isinstance(error, dict) else None


def motion_state(app: BridgeApplication) -> str:
    return app.supervisor.snapshot().motion_state.value


def test_ping_round_trip(make_app: AppFactory, clients: Callable[..., FrameClient]) -> None:
    client = clients(make_app())
    response = client.request(envelope("ping"))
    validate_response(response)
    assert response["payload"] == {"pong": True}


def test_fragmented_and_coalesced_frames(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    client = clients(make_app())
    data = frame(envelope("ping", request_id="f1"))
    for index in range(len(data)):
        client.send_raw(data[index : index + 1])
    assert client.receive()["request_id"] == "f1"
    client.send_raw(
        frame(envelope("ping", request_id="c1")) + frame(envelope("ping", request_id="c2"))
    )
    assert [client.receive()["request_id"], client.receive()["request_id"]] == ["c1", "c2"]


def test_malformed_json_keeps_connection_open(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    client = clients(make_app())
    client.send(b"{oops")
    assert code_of(client.receive()) == "INVALID_JSON"
    client.send(b"\xff\xfe")
    assert code_of(client.receive()) == "INVALID_ENCODING"
    assert client.request(envelope("ping"))["ok"] is True


@pytest.mark.parametrize(
    ("header", "code"),
    [
        (struct.pack(">I", 0), "INVALID_FRAME_LENGTH"),
        (struct.pack(">I", 65537), "FRAME_TOO_LARGE"),
        (b"\xff\xff\xff\xff", "FRAME_TOO_LARGE"),
    ],
)
def test_invalid_lengths_reply_then_close(
    make_app: AppFactory, clients: Callable[..., FrameClient], header: bytes, code: str
) -> None:
    client = clients(make_app())
    client.send_raw(header)
    response = client.receive()
    assert code_of(response) == code
    assert response["request_id"] is None
    assert client.is_closed_by_peer()


def test_maximum_frame_size_is_processed(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    client = clients(make_app())
    body = b'{"pad":"' + b"x" * (65536 - 10) + b'"}'
    assert len(body) == 65536
    client.send(body)
    assert code_of(client.receive()) == "INVALID_MESSAGE"


def test_command_completes_after_duration(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    app = make_app()
    client = clients(app)
    response = client.request(forward(0.05, 100))
    assert response["payload"]["command"]["state"] == "executing"
    assert wait_until(lambda: motion_state(app) == "idle")
    assert app.supervisor.snapshot().last_stop_reason == "duration_elapsed"
    telemetry = client.request(envelope("telemetry", request_id="t"))["payload"]
    assert telemetry["odometry"]["x_m"] == pytest.approx(0.005, abs=0.002)


def test_owner_disconnect_stops_motion(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    app = make_app()
    owner = clients(app)
    assert owner.request(forward(0.05, 3000))["ok"] is True
    owner.close()
    assert wait_until(lambda: motion_state(app) == "idle")
    assert app.supervisor.snapshot().last_stop_reason == "client_disconnected"


def test_owner_partial_frame_disconnect_stops_motion(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    app = make_app()
    owner = clients(app)
    assert owner.request(forward(0.05, 3000))["ok"] is True
    owner.send_raw(frame(envelope("ping"))[:7])
    owner.close()
    assert wait_until(lambda: motion_state(app) == "idle")
    assert app.supervisor.snapshot().last_stop_reason == "client_disconnected"
    assert clients(app).request(envelope("ping", request_id="after"))["ok"] is True


def test_non_owner_disconnect_does_not_stop_motion(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    app = make_app()
    owner = clients(app)
    other = clients(app)
    assert owner.request(forward(0.05, 3000))["ok"] is True
    assert other.request(envelope("ping", request_id="o"))["ok"] is True
    other.close()
    time.sleep(0.1)
    assert motion_state(app) == "moving"
    stop = clients(app).request(envelope("stop", request_id="s"))
    assert stop["payload"]["stopped"] is True
    assert app.supervisor.snapshot().last_stop_reason == "stop_command"


def test_busy_rejection_over_tcp(make_app: AppFactory, clients: Callable[..., FrameClient]) -> None:
    app = make_app()
    client = clients(app)
    assert client.request(forward(0.05, 3000, request_id="m1"))["ok"] is True
    assert code_of(client.request(forward(0.05, 3000, request_id="m2"))) == "ROBOT_BUSY"
    assert client.request(envelope("stop", request_id="s"))["payload"]["stopped"] is True


def test_reserved_stop_only_slot_and_server_busy(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    app = make_app(max_connections=1)
    owner = clients(app)
    assert owner.request(forward(0.05, 3000))["ok"] is True
    reserved = clients(app)
    rejected = clients(app)
    assert code_of(rejected.receive()) == "SERVER_BUSY"
    assert rejected.is_closed_by_peer()
    assert code_of(reserved.request(envelope("ping", request_id="p"))) == "STOP_ONLY_CONNECTION"
    assert reserved.is_closed_by_peer()
    assert wait_until(lambda: app.server.connection_stats().active == 1)
    emergency = clients(app)
    response = emergency.request(envelope("stop", request_id="e"))
    assert response["payload"]["stopped"] is True
    assert emergency.is_closed_by_peer()
    assert motion_state(app) == "idle"


def test_idle_timeout_closes_connection(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    client = clients(make_app(idle_timeout_s=0.2, max_duration_ms=100, watchdog_grace_ms=50))
    started = time.monotonic()
    assert client.is_closed_by_peer()
    assert time.monotonic() - started < 2.0


def test_frame_timeout_closes_connection(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    client = clients(make_app(idle_timeout_s=10.0, frame_timeout_s=0.2))
    client.send_raw(b"\x00\x00")
    started = time.monotonic()
    assert client.is_closed_by_peer()
    assert time.monotonic() - started < 2.0


def test_slow_complete_frames_reset_frame_timer(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    client = clients(make_app(idle_timeout_s=10.0, frame_timeout_s=0.3))
    for index in range(3):
        time.sleep(0.15)
        assert client.request(envelope("ping", request_id=f"slow{index}"))["ok"] is True


def test_shutdown_stops_motion_and_closes_clients(
    make_app: AppFactory, clients: Callable[..., FrameClient]
) -> None:
    app = make_app()
    client = clients(app)
    assert client.request(forward(0.05, 3000))["ok"] is True
    address = app.server.address
    app.close()
    snapshot = app.supervisor.snapshot()
    assert snapshot.motion_state.value == "idle"
    assert snapshot.last_stop_reason == "shutdown"
    assert client.is_closed_by_peer()
    with pytest.raises((ConnectionRefusedError, TimeoutError)):
        socket.create_connection(address, timeout=0.5).close()


def test_server_refuses_non_loopback_bind() -> None:
    settings = ServerSettings("0.0.0.0", 0, 1, 1.0, 1.0)
    with pytest.raises(BridgeError) as excinfo:
        BridgeServer(settings, None, None)
    assert excinfo.value.code is ErrorCode.INVALID_CONFIG
