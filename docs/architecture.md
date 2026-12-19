# Robot Bridge architecture

The Robot Bridge is the mandatory validation point between AI Core and the
virtual robot. Protocol and validation code does not depend on the transport or
on ROS 2. The adapter is the only component that talks to a robot backend.

## Modules

| Module | Responsibility |
|---|---|
| `robot_bridge.config` | Strict `.env` configuration, hard safety caps (0.10 m/s, 1.0 rad/s, 3000 ms). |
| `robot_bridge.dotenv` | Minimal `.env` parser (an independent copy of the AI Core approach; no shared code between repositories). |
| `robot_bridge.errors` | Error codes, default messages and the codes that close the connection. |
| `robot_bridge.protocol.framing` | Length-prefixed frame encoder and incremental decoder. |
| `robot_bridge.protocol.codec` | Strict JSON decoding (no duplicate keys, no non-finite numbers) and compact encoding. |
| `robot_bridge.protocol.validation` | Request schema validation, motion limits, response validation. |
| `robot_bridge.protocol.messages` | Message types, actions, lifecycle states, stop reasons, response builders. |
| `robot_bridge.supervisor` | Motion safety supervisor: one active motion, busy rejection, stop priority, duration enforcement, ownership. |
| `robot_bridge.watchdog` | Independent watchdog that stops the adapter if a motion outlives its deadline plus a grace period. |
| `robot_bridge.dedup` | Bounded FIFO set of recent request IDs. |
| `robot_bridge.dispatcher` | Turns one frame body into one response; status and telemetry payloads. |
| `robot_bridge.server` | Bounded TCP server: slots, reserved stop-only slot, timeouts, disconnect handling. |
| `robot_bridge.adapters.base` | `RobotAdapter` interface and `Odometry`. |
| `robot_bridge.adapters.mock` | Deterministic mock robot (unicycle kinematics on an injected monotonic clock). |
| `robot_bridge.app` | Wires the components together and runs the periodic tasks. |
| `robot_bridge.__main__` | Entry point `python -m robot_bridge`. |

```mermaid
flowchart LR
    client[AI Core TCP client] -->|frames| server[server]
    server -->|frame body| dispatcher
    dispatcher --> codec[protocol.codec]
    dispatcher --> validation[protocol.validation]
    dispatcher --> dedup
    dispatcher --> supervisor
    supervisor --> adapter[RobotAdapter]
    watchdog --> adapter
    watchdog -.->|reads deadline, records stop| supervisor
    adapter --- mock[MockAdapter]
    adapter -. "future (BR-05)" .- ros2[ROS 2 adapter]
```

## Adapter interface

```text
name -> str
is_ready() -> bool
start_motion(linear_mps: float, angular_radps: float) -> None
stop() -> None
read_odometry() -> Odometry(x_m, y_m, theta_rad, linear_mps, angular_radps)
```

Adapter methods must return quickly, for example by publishing a message and
returning. The supervisor calls them while holding its lock. The ROS 2 adapter
(BR-05) will implement this interface. It is not part of this version.

## Threads

| Thread | Work | Bound |
|---|---|---|
| Main | Loads config, starts the application, waits for `Ctrl+C`, shuts down. | - |
| `bridge-accept` | Accepts connections and assigns slots. Polls every 0.2 s so it can exit. | 1 |
| `bridge-conn-N` | One per accepted connection: reads frames, dispatches, writes responses. | `BRIDGE_MAX_CONNECTIONS` + 1 |
| `bridge-supervisor` | Calls `MotionSupervisor.tick()` every 10 ms to end motions whose duration elapsed. | 1 |
| `bridge-watchdog` | Calls `MotionWatchdog.check()` every 50 ms. | 1 |

All timing uses `time.monotonic` and is injected, so unit tests drive ticks and
watchdog checks directly with a fake clock, without sleeping.

Locking rules:

- The supervisor has one lock, held only while it validates, calls the adapter
  and updates state.
- The watchdog reads the active motion without taking that lock, and calls
  `adapter.stop()` without it. Only afterwards does it try, with a 0.5 s timeout,
  to take the lock and record the stop. A stalled supervisor therefore cannot
  block the watchdog's stop.

## Memory and resource bounds

| Resource | Bound |
|---|---|
| Frame size | 65536 bytes plus a 4-byte header. Oversized lengths are refused before any body is read. |
| Per-connection buffer | At most one partial frame plus one read (about 128 KiB). |
| Connections and threads | `BRIDGE_MAX_CONNECTIONS` + 1 handler threads, plus 4 fixed threads. |
| Dedup memory | `BRIDGE_DEDUP_CAPACITY` IDs of at most 64 characters each. |
| Command records | One active and one last record. |

## Sequences

### Command, completion and telemetry

```mermaid
sequenceDiagram
    autonumber
    participant A as AI Core (control connection)
    participant S as Server / Dispatcher
    participant V as Supervisor
    participant D as Adapter
    A->>S: command forward 0.05 m/s, 1000 ms
    S->>S: decode, validate, dedup
    S->>V: start(command, owner=connection, received_at, ttl)
    V->>D: start_motion(0.05, 0.0)
    V-->>S: record state=executing
    S-->>A: ok, command record
    loop every 10 ms
        V->>V: tick: elapsed >= duration?
    end
    V->>D: stop()
    Note over V: state=completed, reason=duration_elapsed
    A->>S: telemetry
    S->>D: read_odometry()
    S-->>A: ok, telemetry (source=mock)
```

### Stop on a separate connection

```mermaid
sequenceDiagram
    autonumber
    participant A as AI Core (control)
    participant E as AI Core (stop connection)
    participant S as Server
    participant V as Supervisor
    participant D as Adapter
    A->>S: command (3000 ms)
    S-->>A: ok, executing
    E->>S: connect (general slot, or reserved stop-only slot)
    E->>S: stop
    S->>V: stop(stop_command)
    V->>D: stop()
    S-->>E: ok, stopped=true
    Note over E,S: short-lived connection closes
```

### Owner disconnect and watchdog

```mermaid
sequenceDiagram
    autonumber
    participant A as Owning connection
    participant S as Server
    participant V as Supervisor
    participant W as Watchdog
    participant D as Adapter
    A->>S: command
    S-->>A: ok, executing
    A--xS: EOF / reset / timeout
    S->>V: stop_if_owner(connection, client_disconnected)
    V->>D: stop()
    Note over W,D: Independent path, only if a motion outlives deadline + grace
    W->>D: stop()
    W->>V: record_watchdog_stop (lock with timeout)
```

## Shutdown

`Ctrl+C` on the main thread runs `BridgeApplication.close()`:

1. Mark the server as closing.
2. `supervisor.shutdown()`: refuse new commands (`SHUTTING_DOWN`) and stop any
   active motion with reason `shutdown`.
3. Close the listening socket and join the accept thread.
4. Shut down every client socket and join the handler threads (bounded wait).
5. Stop the supervisor tick and watchdog threads.

The stop in step 2 happens before any connection is closed, so the recorded
reason is `shutdown` rather than `client_disconnected`. `SIGTERM` is not handled
separately in this version.
