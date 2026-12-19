import json

import pytest

from helpers import LIMITS, FakeClock, RecordingAdapter, envelope, forward
from robot_bridge.dedup import RequestDeduplicator
from robot_bridge.dispatcher import ConnectionStats, RequestDispatcher, Session
from robot_bridge.protocol.validation import validate_response
from robot_bridge.supervisor import MotionSupervisor


class Harness:
    def __init__(self, dedup_capacity: int = 16) -> None:
        self.clock = FakeClock()
        self.adapter = RecordingAdapter(self.clock)
        self.supervisor = MotionSupervisor(self.adapter, clock=self.clock)
        self.dispatcher = RequestDispatcher(
            self.supervisor,
            LIMITS,
            RequestDeduplicator(dedup_capacity),
            lambda: ConnectionStats(active=2, max=4),
            clock=self.clock,
        )

    def send(
        self, message: dict[str, object] | bytes, session: Session | None = None
    ) -> dict[str, object]:
        body = message if isinstance(message, bytes) else json.dumps(message).encode()
        response = self.dispatcher.handle_frame(body, session or Session(1), self.clock())
        validate_response(response)
        return response


def error_code(response: dict[str, object]) -> str:
    error = response["error"]
    assert isinstance(error, dict)
    return str(error["code"])


@pytest.fixture
def harness() -> Harness:
    return Harness()


def test_ping(harness: Harness) -> None:
    response = harness.send(envelope("ping"))
    assert response["ok"] is True
    assert response["payload"] == {"pong": True}
    assert response["request_id"] == "req-1"
    assert response["correlation_id"] == "corr-1"


def test_invalid_json_has_null_ids(harness: Harness) -> None:
    response = harness.send(b"{broken")
    assert error_code(response) == "INVALID_JSON"
    assert response["request_id"] is None


def test_invalid_message_echoes_valid_ids(harness: Harness) -> None:
    response = harness.send(envelope("ping", {"x": 1}))
    assert error_code(response) == "INVALID_MESSAGE"
    assert response["request_id"] == "req-1"


def test_command_then_busy_then_stop(harness: Harness) -> None:
    accepted = harness.send(forward(request_id="a"))
    payload = accepted["payload"]
    assert isinstance(payload, dict)
    assert payload["command"]["state"] == "executing"
    busy = harness.send(forward(request_id="b"))
    assert error_code(busy) == "ROBOT_BUSY"
    harness.clock.advance(0.2)
    stopped = harness.send(envelope("stop", request_id="c"))
    stop_payload = stopped["payload"]
    assert isinstance(stop_payload, dict)
    assert stop_payload["stopped"] is True
    assert stop_payload["motion_state"] == "idle"
    assert stop_payload["command"]["stop_reason"] == "stop_command"


def test_duplicate_request_is_not_executed(harness: Harness) -> None:
    harness.send(forward(request_id="dup"))
    harness.send(envelope("stop", request_id="s1"))
    response = harness.send(forward(request_id="dup"))
    assert error_code(response) == "DUPLICATE_REQUEST"
    assert len(harness.adapter.starts) == 1


def test_duplicate_stop_is_still_executed(harness: Harness) -> None:
    harness.send(envelope("stop", request_id="s"))
    harness.send(forward(request_id="m"))
    response = harness.send(envelope("stop", request_id="s"))
    payload = response["payload"]
    assert isinstance(payload, dict)
    assert payload["stopped"] is True
    assert harness.adapter.stop_calls == 2


def test_dedup_is_bounded() -> None:
    harness = Harness(dedup_capacity=2)
    for request_id in ("p1", "p2", "p3"):
        assert harness.send(envelope("ping", request_id=request_id))["ok"] is True
    assert harness.send(envelope("ping", request_id="p1"))["ok"] is True
    assert error_code(harness.send(envelope("ping", request_id="p3"))) == "DUPLICATE_REQUEST"


def test_stop_only_session(harness: Harness) -> None:
    session = Session(9, stop_only=True)
    assert error_code(harness.send(envelope("ping"), session)) == "STOP_ONLY_CONNECTION"
    assert harness.send(envelope("stop", request_id="s"), session)["ok"] is True


def test_status_payload(harness: Harness) -> None:
    harness.send(forward(request_id="m"))
    harness.clock.advance(0.5)
    payload = harness.send(envelope("status", request_id="st"))["payload"]
    assert isinstance(payload, dict)
    assert payload["protocol_version"] == "0.1"
    assert payload["adapter"] == "mock"
    assert payload["adapter_ready"] is True
    assert payload["motion_state"] == "moving"
    assert payload["active_command"]["elapsed_ms"] == 500
    assert payload["connections"] == {"active": 2, "max": 4}
    assert payload["limits"] == {
        "max_linear_speed_mps": 0.10,
        "max_angular_speed_radps": 1.0,
        "max_duration_ms": 3000,
    }
    assert payload["uptime_ms"] == 500


def test_telemetry_sequence_and_odometry(harness: Harness) -> None:
    harness.send(forward(0.05, 1000, request_id="m"))
    harness.clock.advance(0.4)
    first = harness.send(envelope("telemetry", request_id="t1"))["payload"]
    harness.clock.advance(0.6)
    harness.supervisor.tick()
    second = harness.send(envelope("telemetry", request_id="t2"))["payload"]
    assert isinstance(first, dict)
    assert isinstance(second, dict)
    assert first["source"] == "mock"
    assert first["simulated"] is True
    assert (first["sequence"], second["sequence"]) == (1, 2)
    assert first["odometry"]["x_m"] == pytest.approx(0.02)
    assert second["odometry"]["x_m"] == pytest.approx(0.05)
    assert second["odometry"]["linear_mps"] == 0.0
    assert second["motion_state"] == "idle"
    assert second["last_stop_reason"] == "duration_elapsed"


def test_telemetry_adapter_failure(harness: Harness) -> None:
    harness.adapter.fail_odometry = True
    assert error_code(harness.send(envelope("telemetry"))) == "ADAPTER_FAILURE"


def test_status_reports_adapter_not_ready_when_check_raises(harness: Harness) -> None:
    def broken() -> bool:
        raise RuntimeError("boom")

    harness.adapter.is_ready = broken
    payload = harness.send(envelope("status"))["payload"]
    assert isinstance(payload, dict)
    assert payload["adapter_ready"] is False


def test_unexpected_exception_returns_internal_error_without_details(harness: Harness) -> None:
    def broken(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise RuntimeError("secret path C:/x")

    harness.supervisor.start = broken
    response = harness.send(forward())
    assert error_code(response) == "INTERNAL_ERROR"
    assert "secret" not in json.dumps(response)


def test_stale_command_through_dispatcher(harness: Harness) -> None:
    message = forward(request_id="late")
    message["ttl_ms"] = 50
    body = json.dumps(message).encode()
    received = harness.clock()
    harness.clock.advance(0.06)
    response = harness.dispatcher.handle_frame(body, Session(1), received)
    assert error_code(response) == "STALE_COMMAND"
    assert harness.adapter.starts == []
