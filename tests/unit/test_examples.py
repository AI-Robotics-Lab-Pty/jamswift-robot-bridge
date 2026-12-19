import json

import pytest

from helpers import EXAMPLES_DIR, LIMITS, FakeClock, RecordingAdapter, load_example
from robot_bridge.dedup import RequestDeduplicator
from robot_bridge.dispatcher import ConnectionStats, RequestDispatcher, Session
from robot_bridge.protocol.codec import decode_message, encode_message
from robot_bridge.protocol.messages import MessageType
from robot_bridge.protocol.validation import parse_request, validate_response
from robot_bridge.supervisor import MotionSupervisor

REQUESTS = {
    "request_command_forward": MessageType.COMMAND,
    "request_command_left": MessageType.COMMAND,
    "request_stop": MessageType.STOP,
    "request_status": MessageType.STATUS,
    "request_telemetry": MessageType.TELEMETRY,
    "request_ping": MessageType.PING,
}
RESPONSES = [
    "response_command_accepted",
    "response_stop",
    "response_status",
    "response_telemetry",
    "response_ping",
    "response_error_robot_busy",
    "response_error_invalid_message",
]


def test_example_set_is_complete() -> None:
    names = {path.stem for path in EXAMPLES_DIR.glob("*.json")}
    assert names == set(REQUESTS) | set(RESPONSES)


@pytest.mark.parametrize(("name", "message_type"), sorted(REQUESTS.items()))
def test_request_examples_are_valid(name: str, message_type: MessageType) -> None:
    raw = decode_message((EXAMPLES_DIR / f"{name}.json").read_bytes())
    assert parse_request(raw, LIMITS).type is message_type


@pytest.mark.parametrize("name", RESPONSES)
def test_response_examples_are_valid(name: str) -> None:
    raw = decode_message((EXAMPLES_DIR / f"{name}.json").read_bytes())
    validate_response(raw)


def _shape(value: object) -> object:
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, bool) or value is None:
        return type(value).__name__
    if isinstance(value, int | float):
        return "number"
    return type(value).__name__


def test_examples_match_live_dispatcher_output() -> None:
    clock = FakeClock(100.0)
    adapter = RecordingAdapter(clock)
    supervisor = MotionSupervisor(adapter, clock=clock)
    dispatcher = RequestDispatcher(
        supervisor,
        LIMITS,
        RequestDeduplicator(64),
        lambda: ConnectionStats(1, 4),
        clock=clock,
    )
    session = Session(1)

    def run(request_name: str, request_id: str | None = None) -> dict[str, object]:
        message = load_example(request_name)
        if request_id is not None:
            message["request_id"] = request_id
        return dispatcher.handle_frame(encode_message(message), session, clock())

    produced = {"response_command_accepted": run("request_command_forward")}
    clock.advance(0.4)
    produced["response_status"] = run("request_status")
    produced["response_error_robot_busy"] = run("request_command_left")
    produced["response_telemetry"] = run("request_telemetry")
    produced["response_stop"] = run("request_stop")
    produced["response_ping"] = run("request_ping")
    invalid = load_example("request_ping")
    invalid["request_id"] = "req-0007"
    invalid["payload"] = {"unexpected": 1}
    produced["response_error_invalid_message"] = dispatcher.handle_frame(
        json.dumps(invalid).encode(), session, clock()
    )
    for name, response in produced.items():
        expected = load_example(name)
        assert _shape(response) == _shape(expected), name
        assert response["request_id"] == expected["request_id"], name
        assert response["error"] == expected["error"] or name.startswith("response_error"), name
    assert (
        produced["response_error_robot_busy"]["error"]
        == load_example("response_error_robot_busy")["error"]
    )
    assert (
        produced["response_error_invalid_message"]["error"]
        == load_example("response_error_invalid_message")["error"]
    )
