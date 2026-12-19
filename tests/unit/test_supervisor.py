import pytest

from helpers import FakeClock, RecordingAdapter
from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.protocol.messages import Action, MotionCommand, MotionState, StopReason
from robot_bridge.supervisor import MotionSupervisor
from robot_bridge.watchdog import MotionWatchdog

FORWARD = MotionCommand(Action.FORWARD, 0.05, 0.0, 1000)
LEFT = MotionCommand(Action.LEFT, 0.0, 0.5, 1000)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def adapter(clock: FakeClock) -> RecordingAdapter:
    return RecordingAdapter(clock)


@pytest.fixture
def supervisor(adapter: RecordingAdapter, clock: FakeClock) -> MotionSupervisor:
    return MotionSupervisor(adapter, clock=clock)


def start(
    supervisor: MotionSupervisor,
    clock: FakeClock,
    command: MotionCommand = FORWARD,
    *,
    request_id: str = "r1",
    owner: object = "owner",
    received_at: float | None = None,
    ttl_ms: int = 1000,
) -> dict[str, object]:
    return supervisor.start(
        command,
        request_id=request_id,
        correlation_id="c1",
        owner=owner,
        received_at=clock() if received_at is None else received_at,
        ttl_ms=ttl_ms,
    )


def test_start_reports_executing_and_calls_adapter(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    record = start(supervisor, clock)
    assert record["state"] == "executing"
    assert record["elapsed_ms"] == 0
    assert adapter.starts == [(0.05, 0.0)]
    assert supervisor.snapshot().motion_state is MotionState.MOVING


def test_second_motion_is_rejected_busy_without_state_change(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    start(supervisor, clock)
    with pytest.raises(BridgeError) as excinfo:
        start(supervisor, clock, LEFT, request_id="r2")
    assert excinfo.value.code is ErrorCode.ROBOT_BUSY
    assert adapter.starts == [(0.05, 0.0)]
    active = supervisor.snapshot().active_command
    assert active is not None
    assert active["request_id"] == "r1"


def test_stop_preempts_active_motion(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    start(supervisor, clock)
    clock.advance(0.3)
    outcome = supervisor.stop(StopReason.STOP_COMMAND)
    assert outcome.stopped
    assert outcome.command is not None
    assert outcome.command["state"] == "stopped"
    assert outcome.command["stop_reason"] == "stop_command"
    assert outcome.command["elapsed_ms"] == 300
    assert adapter.stop_calls == 1
    snapshot = supervisor.snapshot()
    assert snapshot.motion_state is MotionState.IDLE
    assert snapshot.last_stop_reason == "stop_command"


def test_stop_when_idle_still_commands_adapter(
    supervisor: MotionSupervisor, adapter: RecordingAdapter
) -> None:
    outcome = supervisor.stop(StopReason.STOP_COMMAND)
    assert not outcome.stopped
    assert outcome.command is None
    assert adapter.stop_calls == 1


def test_tick_completes_motion_after_duration(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    start(supervisor, clock)
    clock.advance(0.999)
    supervisor.tick()
    assert supervisor.snapshot().motion_state is MotionState.MOVING
    clock.advance(0.001)
    supervisor.tick()
    snapshot = supervisor.snapshot()
    assert snapshot.motion_state is MotionState.IDLE
    assert snapshot.last_command is not None
    assert snapshot.last_command["state"] == "completed"
    assert snapshot.last_command["stop_reason"] == "duration_elapsed"
    assert snapshot.last_command["elapsed_ms"] == 1000
    assert adapter.stop_calls == 1


def test_tick_when_idle_does_nothing(
    supervisor: MotionSupervisor, adapter: RecordingAdapter
) -> None:
    supervisor.tick()
    assert adapter.stop_calls == 0


def test_stale_command_is_rejected_without_motion(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    received = clock()
    clock.advance(0.101)
    with pytest.raises(BridgeError) as excinfo:
        start(supervisor, clock, received_at=received, ttl_ms=100)
    assert excinfo.value.code is ErrorCode.STALE_COMMAND
    assert adapter.starts == []


def test_command_exactly_at_ttl_is_accepted(supervisor: MotionSupervisor, clock: FakeClock) -> None:
    received = clock()
    clock.advance(0.1)
    assert start(supervisor, clock, received_at=received, ttl_ms=100)["state"] == "executing"


def test_adapter_not_ready(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    adapter.ready = False
    with pytest.raises(BridgeError) as excinfo:
        start(supervisor, clock)
    assert excinfo.value.code is ErrorCode.ADAPTER_UNAVAILABLE


def test_adapter_start_failure_records_failed_and_stops(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    adapter.fail_start = True
    with pytest.raises(BridgeError) as excinfo:
        start(supervisor, clock)
    assert excinfo.value.code is ErrorCode.ADAPTER_FAILURE
    assert adapter.stop_calls == 1
    snapshot = supervisor.snapshot()
    assert snapshot.motion_state is MotionState.IDLE
    assert snapshot.last_command is not None
    assert snapshot.last_command["state"] == "failed"
    assert snapshot.last_stop_reason == "adapter_failure"


def test_adapter_stop_failure_keeps_motion_active_conservatively(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    start(supervisor, clock)
    adapter.fail_stop = True
    with pytest.raises(BridgeError) as excinfo:
        supervisor.stop(StopReason.STOP_COMMAND)
    assert excinfo.value.code is ErrorCode.ADAPTER_FAILURE
    assert supervisor.snapshot().motion_state is MotionState.MOVING
    clock.advance(2.0)
    supervisor.tick()
    assert supervisor.snapshot().motion_state is MotionState.MOVING
    adapter.fail_stop = False
    supervisor.tick()
    assert supervisor.snapshot().motion_state is MotionState.IDLE


def test_stop_if_owner_only_stops_owned_motion(
    supervisor: MotionSupervisor, clock: FakeClock
) -> None:
    owner = object()
    start(supervisor, clock, owner=owner)
    assert not supervisor.stop_if_owner(object(), StopReason.CLIENT_DISCONNECTED)
    assert supervisor.snapshot().motion_state is MotionState.MOVING
    assert supervisor.stop_if_owner(owner, StopReason.CLIENT_DISCONNECTED)
    assert supervisor.snapshot().last_stop_reason == "client_disconnected"


def test_shutdown_stops_motion_and_rejects_new_commands(
    supervisor: MotionSupervisor, clock: FakeClock
) -> None:
    start(supervisor, clock)
    outcome = supervisor.shutdown()
    assert outcome.stopped
    assert outcome.command is not None
    assert outcome.command["stop_reason"] == "shutdown"
    with pytest.raises(BridgeError) as excinfo:
        start(supervisor, clock, request_id="r2")
    assert excinfo.value.code is ErrorCode.SHUTTING_DOWN


def test_watchdog_does_nothing_before_grace(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    watchdog = MotionWatchdog(supervisor, adapter, grace_ms=250, clock=clock)
    assert not watchdog.check()
    start(supervisor, clock)
    clock.advance(1.25)
    assert not watchdog.check()
    assert adapter.stop_calls == 0


def test_watchdog_forces_stop_when_supervisor_tick_stalls(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    watchdog = MotionWatchdog(supervisor, adapter, grace_ms=250, clock=clock)
    start(supervisor, clock)
    clock.advance(1.251)
    assert watchdog.check()
    assert adapter.stop_calls == 1
    snapshot = supervisor.snapshot()
    assert snapshot.motion_state is MotionState.IDLE
    assert snapshot.last_stop_reason == "watchdog"
    assert snapshot.last_command is not None
    assert snapshot.last_command["state"] == "stopped"


def test_watchdog_stops_adapter_even_if_supervisor_lock_is_held(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    import robot_bridge.supervisor as module

    watchdog = MotionWatchdog(supervisor, adapter, grace_ms=250, clock=clock)
    start(supervisor, clock)
    clock.advance(2.0)
    original = module.WATCHDOG_LOCK_TIMEOUT_S
    module.WATCHDOG_LOCK_TIMEOUT_S = 0.01
    try:
        with supervisor._lock:
            assert watchdog.check()
    finally:
        module.WATCHDOG_LOCK_TIMEOUT_S = original
    assert adapter.stop_calls == 1


def test_watchdog_reports_failure_when_adapter_stop_fails(
    supervisor: MotionSupervisor, adapter: RecordingAdapter, clock: FakeClock
) -> None:
    watchdog = MotionWatchdog(supervisor, adapter, grace_ms=250, clock=clock)
    start(supervisor, clock)
    clock.advance(2.0)
    adapter.fail_stop = True
    assert not watchdog.check()
    assert supervisor.snapshot().motion_state is MotionState.MOVING
