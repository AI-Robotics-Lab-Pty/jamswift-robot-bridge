# Safety

All robotics in this lab is virtual. The Robot Bridge must not be connected to
physical hardware. This document describes the software safety controls and
states exactly what has and has not been verified.

## Motion limits

| Limit | Hard cap in code | Configurable through `.env` | Provisional conservative test value |
|---|---|---|---|
| Linear speed | 0.10 m/s | `BRIDGE_MAX_LINEAR_SPEED_MPS`, (0, 0.10] | 0.05 m/s |
| Angular speed | 1.0 rad/s | `BRIDGE_MAX_ANGULAR_SPEED_RADPS`, (0, 1.0] | 0.5 rad/s |
| Duration | 3000 ms | `BRIDGE_MAX_DURATION_MS`, 1-3000 | 1000 ms |

- These are **provisional software limits**. They have not been validated
  against the Webots e-puck.
- When the ROS 2 adapter is implemented (BR-05), the resulting wheel velocities
  must be checked against the e-puck model before any claim of compatibility.
- `.env` can only lower the limits. A value above a hard cap stops startup with
  `INVALID_CONFIG`.
- A request above the configured limit is rejected (`INVALID_VALUE`) and is
  never clamped.

## Input validation

Every message is validated before any action:

- exact envelope and payload keys;
- identifier pattern;
- integer-only durations and TTL;
- finite, positive speeds;
- no `NaN` or `Infinity`;
- no duplicate JSON keys;
- bounded frame size.

Speeds are magnitudes and the action decides the sign, so a negative value
cannot reverse the direction of a command.

## One motion at a time

- Only one motion can be active.
- Any other motion request gets `ROBOT_BUSY` and changes nothing. Commands are
  never queued, so a stale backlog cannot build up.

## Stop priority

- `stop` is a separate message type. It skips the busy check and deduplication,
  and it is always executed.
- `stop` always sends a stop to the adapter, even when the robot is idle.
- One connection slot is reserved for stop-only use. When all general slots are
  busy, a client can still open a connection and send `stop`.
- The supervisor lock is held only for short adapter calls. A long-running
  request cannot block a stop.

## Automatic stops

| Trigger | Stop reason | Mechanism |
|---|---|---|
| Duration elapsed | `duration_elapsed` (state `completed`) | Supervisor tick every 10 ms, monotonic deadline. |
| Owning connection closed (EOF, reset, idle or frame timeout, protocol close) | `client_disconnected` | Connection handler `finally` block. |
| Supervisor stalled or tick missed | `watchdog` | Independent watchdog thread every 50 ms. It stops the adapter directly when `now > deadline + BRIDGE_WATCHDOG_GRACE_MS`. |
| Bridge shutdown (`Ctrl+C`) | `shutdown` | Runs before connections are closed. |
| Adapter failed to start | `adapter_failure` (state `failed`) | Supervisor attempts an adapter stop. |

Rules for a failing adapter `stop()`:

- The Bridge reports `ADAPTER_FAILURE`.
- It keeps the motion marked active (`motion_state: "moving"`). This is the
  conservative choice: the Bridge cannot prove that the robot stopped.
- The supervisor tick and the watchdog keep retrying the stop.

## Timeout consistency

The idle timeout must be longer than the longest possible motion window:

```text
BRIDGE_IDLE_TIMEOUT_S * 1000 > BRIDGE_MAX_DURATION_MS + BRIDGE_WATCHDOG_GRACE_MS
```

- A configuration that breaks this rule stops startup with `INVALID_CONFIG`.
  The error names `BRIDGE_IDLE_TIMEOUT_S` and the two related variables. It
  does not echo their values.
- Reason: an owner that sends one command and waits for it to finish must not
  be disconnected by the idle timeout while the command can still be running.
  Such a disconnect would end the motion early with `client_disconnected`
  instead of `duration_elapsed`.
- The idle timeout is compared in milliseconds, rounded to three decimals, so
  floating-point error cannot let a value equal to the window pass.
- The hard motion limits are unchanged. The rule adds no configuration
  variable.

## Mock odometry timing

The mock adapter computes odometry; it does not measure it.

- Pose is integrated with exact unicycle kinematics, using the monotonic clock
  at each `start_motion`, `stop` and `read_odometry` call.
- The integrated motion time is the time between the adapter start and the
  adapter stop, not `duration_ms`. The supervisor checks deadlines every 10 ms,
  so a completed command normally runs up to about one tick (plus thread
  scheduling delay) longer than `duration_ms`. If the supervisor stalls, the
  watchdog bounds the overrun to about `BRIDGE_WATCHDOG_GRACE_MS` plus its
  50 ms check interval.
- The operating system scheduler can add further delay, especially on loaded
  Windows hosts. Telemetry values are therefore approximate, for example a
  1000 ms forward command at 0.05 m/s gives `x_m` close to 0.05 and possibly
  slightly above it.
- Mock odometry has no noise, slip, acceleration limits or collision model. It
  says nothing about the behavior of the Webots e-puck.

## Staleness and replay

- `ttl_ms` is measured on a monotonic clock from frame receipt. A command that
  cannot be dispatched in time is rejected (`STALE_COMMAND`).
- Wall clocks are not used, because Windows and WSL2 clocks may drift.
- Repeated non-stop request IDs are rejected (`DUPLICATE_REQUEST`), within a
  bounded window held in memory.

## Network exposure

- The Bridge binds only to loopback addresses. Any other host is refused at
  startup.
- There is no HTTP listener.
- There is no remote execution: the protocol carries only the five allowlisted
  message types and four actions.

## Verification status

| Control | Status |
|---|---|
| Validation, limits, busy, stop priority, duration, watchdog, stale, dedup, adapter failures | Verified by deterministic unit tests (fake clock). |
| Owner disconnect, partial-frame disconnect, non-owner disconnect, stop-only slot, `SERVER_BUSY`, idle and frame timeouts, shutdown stop | Verified by loopback integration tests with the mock adapter, locally on Windows and in GitHub-hosted CI on Ubuntu and Windows. |
| Timeout consistency rule | Verified by unit tests, including boundary values. |
| GitHub-hosted CI | Run 50447191311 on commit 7f5a5e8 passed on `ubuntu-latest` and `windows-latest`. |
| Behavior with ROS 2 and Webots | Not verified. The ROS 2 adapter does not exist yet. |
| Windows to WSL2 connectivity on port 8765 | Not verified. |
| Limits suitable for the e-puck | Not verified. |
