# Robot Bridge protocol v0.1

- Protocol name: `jamswift.robot-bridge`
- Version: `0.1`
- Status: implemented in this repository (BR-02, issue #3). This document is the
  canonical specification. The JSON files in [`examples/messages/`](../examples/messages/)
  are normative golden examples and the test suite validates every one of them.
- Consumers (AI Core) pin version `0.1` and may copy the golden examples as
  contract fixtures.

While the protocol is `0.y`, a minor version change may break compatibility.
The Bridge rejects any other version with `UNSUPPORTED_VERSION`. It never falls
back silently.

## Transport

- TCP over loopback only (`127.0.0.1`, `::1` or `localhost`). The address comes
  from `BRIDGE_HOST` and `BRIDGE_PORT` in `.env`; the proposed port is `8765`.
- No TLS and no authentication: the protocol relies on the loopback boundary.
  AI Core is the only intended client. Local test tools may also connect.

## Framing

Every message is one frame:

```
+---------------------------+-------------------------------+
| length: uint32 big-endian | body: `length` bytes, UTF-8   |
+---------------------------+-------------------------------+
```

- `1 <= length <= 65536`. The length counts body bytes only.
- The body is one UTF-8 encoded JSON object.
- TCP is a byte stream. A frame may arrive in many reads (fragmented), and one
  read may hold several frames (coalesced). The Bridge handles both.
- A length of `0` gives `INVALID_FRAME_LENGTH`, and a length above `65536`
  gives `FRAME_TOO_LARGE`. In both cases the Bridge sends one error frame and
  closes the connection: once a length is invalid, it cannot find the start of
  the next frame. The oversized check happens before any body byte is read.
- If the peer closes the connection while a header or body is incomplete, the
  partial frame is discarded silently and the disconnect rules apply.
- Body content errors do not close the connection, because framing is still
  intact:
  - invalid UTF-8 gives `INVALID_ENCODING`;
  - malformed JSON, a top-level value that is not an object, duplicate keys
    (at any depth), `NaN`, `Infinity`, `-Infinity` and numbers that overflow
    to infinity (for example `1e400`) give `INVALID_JSON`.

## Timing and connection lifecycle

| Phase | Rule |
|---|---|
| Accept | Up to `BRIDGE_MAX_CONNECTIONS` general connections, plus one reserved stop-only slot. |
| Stop-only slot | Used only when every general slot is busy. Its first frame must be `stop`; that stop is executed. Any other type gets `STOP_ONLY_CONNECTION`. The connection closes after one response either way. |
| No slot left | The Bridge sends one `SERVER_BUSY` error frame (`request_id: null`) and closes. |
| Idle | With no frame in progress, the connection closes after `BRIDGE_IDLE_TIMEOUT_S`. |
| Frame in progress | Once the first byte of a frame arrives, the whole frame must arrive within `BRIDGE_FRAME_TIMEOUT_S`, or the connection closes. |
| Requests | Processed one at a time per connection. Each request gets exactly one response frame, in order. v0.1 has no unsolicited frames. |
| Send | Each response write is bounded by `BRIDGE_FRAME_TIMEOUT_S`. |
| Close | EOF, reset, idle timeout, frame timeout, a connection-closing error or server shutdown. |

### Motion ownership and disconnects

The connection that started the active motion owns it. When the owning
connection closes for any reason, the Bridge stops the motion with
`stop_reason: "client_disconnected"`. When the Bridge itself is shutting down,
the reason is `"shutdown"`. Closing a connection that does not own the active
motion has no effect on it.

### Intended client usage

- Keep one persistent control connection for `command`, `status`, `telemetry`
  and `ping`. Because a motion stops when its owning connection closes, a client
  must hold the control connection open for at least the whole motion duration.
- Send `stop` on a separate, short-lived connection. A stop then never waits
  behind another request on the control connection, and it can use the reserved
  stop-only slot when general slots are exhausted.

## Identifiers, staleness and replay

- `request_id` and `correlation_id` must match `^[A-Za-z0-9._-]{1,64}$`.
  `request_id` identifies one message. `correlation_id` links the message to an
  upstream operation, such as an AI Core HTTP request.
- Staleness: `ttl_ms` (1-10000) is measured on the Bridge with a monotonic
  clock, starting when the frame is fully received. If a command cannot be
  dispatched to the adapter before `receipt + ttl_ms`, it is rejected with
  `STALE_COMMAND` and no motion starts. No wall-clock field takes part in
  validation, because Windows and WSL2 clocks may differ. The sender is
  responsible for its own monotonic deadline before sending: AI Core must not
  send a command whose upstream request is already too old.
- Replay: the Bridge remembers the last `BRIDGE_DEDUP_CAPACITY` request IDs
  across all connections, in FIFO order. A repeated `request_id` on any
  non-stop message gives `DUPLICATE_REQUEST` and is not executed. A `stop` is
  always executed, even when its `request_id` repeats. The dedup memory exists
  only in the running process and is lost on restart.

## Request envelope

All keys are required, and unknown keys are rejected.

```json
{
  "protocol": "jamswift.robot-bridge",
  "version": "0.1",
  "type": "command",
  "request_id": "req-0001",
  "correlation_id": "corr-0001",
  "ttl_ms": 2000,
  "payload": {}
}
```

| Field | Type | Rule | Error |
|---|---|---|---|
| `protocol` | string | exactly `jamswift.robot-bridge` | `UNSUPPORTED_PROTOCOL` |
| `version` | string | exactly `0.1` | `UNSUPPORTED_VERSION` |
| `type` | string | `command`, `stop`, `status`, `telemetry` or `ping` | `UNKNOWN_MESSAGE_TYPE`; non-string: `INVALID_MESSAGE` |
| `request_id` | string | identifier pattern | `INVALID_MESSAGE` |
| `correlation_id` | string | identifier pattern | `INVALID_MESSAGE` |
| `ttl_ms` | integer | 1-10000; booleans are rejected | wrong type: `INVALID_MESSAGE`; out of range: `INVALID_VALUE` |
| `payload` | object | depends on `type` | `INVALID_MESSAGE` |

A missing or unknown key gives `INVALID_MESSAGE` with
`details.field` naming the key.

### Payloads

`command`, with `action` set to `forward` or `backward`. The keys are exactly:

```json
{"action": "forward", "linear_speed_mps": 0.05, "duration_ms": 1000}
```

`command`, with `action` set to `left` or `right`. The keys are exactly:

```json
{"action": "left", "angular_speed_radps": 0.5, "duration_ms": 1000}
```

| Field | Rule | Error |
|---|---|---|
| `action` | `forward`, `backward`, `left` or `right` | unknown value: `UNKNOWN_ACTION`; missing or not a string: `INVALID_MESSAGE` |
| `linear_speed_mps` | integer or float (not boolean), finite, `> 0` and `<= BRIDGE_MAX_LINEAR_SPEED_MPS` | `INVALID_VALUE` |
| `angular_speed_radps` | integer or float (not boolean), finite, `> 0` and `<= BRIDGE_MAX_ANGULAR_SPEED_RADPS` | `INVALID_VALUE` |
| `duration_ms` | integer (not boolean), `1..BRIDGE_MAX_DURATION_MS` | `INVALID_VALUE` |

- Speeds are magnitudes, and the action sets the sign (ROS REP 103):
  `forward` = +linear, `backward` = -linear, `left` = +angular (counter-clockwise),
  `right` = -angular.
- A speed key that belongs to the other action family is an unknown field
  (`INVALID_MESSAGE`).
- `stop`, `status`, `telemetry` and `ping` require `payload` to be exactly `{}`.
- There is no `stop` action inside `command`. Stop is its own message type, so
  it bypasses busy checks and deduplication.

## Response envelope

```json
{
  "protocol": "jamswift.robot-bridge",
  "version": "0.1",
  "type": "response",
  "request_id": "req-0001",
  "correlation_id": "corr-0001",
  "ok": true,
  "payload": {},
  "error": null
}
```

- `ok: true` means `payload` is an object and `error` is `null`.
- `ok: false` means `payload` is `null` and `error` is
  `{"code": string, "message": string, "details": object}`.
- `request_id` and `correlation_id` echo the request when it could be read and
  the value is a valid identifier; otherwise they are `null`. This happens, for
  example, on framing errors, `INVALID_JSON` and `SERVER_BUSY`.
- Error messages never contain exception text, file paths or configuration
  values.

### Command record

Command responses, stop responses, status and telemetry all use this object:

| Field | Type | Meaning |
|---|---|---|
| `request_id`, `correlation_id` | string | From the command request. |
| `action` | string | Requested action. |
| `linear_speed_mps`, `angular_speed_radps` | number | Requested magnitudes; the unused one is `0.0`. |
| `duration_ms` | integer | Requested duration. |
| `state` | string | Lifecycle state (below). |
| `stop_reason` | string or null | `stop_command`, `duration_elapsed`, `client_disconnected`, `watchdog`, `shutdown`, `adapter_failure`, or `null` while running. |
| `elapsed_ms` | integer | Monotonic time since the motion started, up to now or to the end of the motion. |

### Command lifecycle

```mermaid
stateDiagram-v2
    [*] --> accepted: request valid, robot idle, ttl not expired
    accepted --> dispatched: velocities sent to adapter
    dispatched --> executing: adapter confirmed start
    dispatched --> failed: adapter error (stop attempted)
    executing --> completed: duration elapsed (stop sent)
    executing --> stopped: stop message, owner disconnect, watchdog, shutdown
```

- `rejected` is not a state: a rejected request gets an error response and never
  enters the lifecycle.
- `accepted` and `dispatched` are transient inside one request. A successful
  command response reports `executing` once the adapter confirms the start, or
  `dispatched` if the adapter did not confirm. In v0.1 every adapter call is
  synchronous, so `executing` is the normal value.
- **Acceptance is not verified completion.** `executing` and `completed` only
  mean that the Bridge commanded the adapter and later commanded a stop. Physical
  or simulated outcome is shown only by telemetry from a real adapter. With the
  mock adapter, the odometry is computed, not measured.

### Payloads by type

`command` succeeded:

```json
{"command": {"request_id": "req-0001", "correlation_id": "corr-0001", "action": "forward",
  "linear_speed_mps": 0.05, "angular_speed_radps": 0.0, "duration_ms": 1000,
  "state": "executing", "stop_reason": null, "elapsed_ms": 0}}
```

`stop`:

```json
{"stopped": true, "motion_state": "idle", "command": {"...": "command record or null"}}
```

- `stopped` is `true` only if a motion was active.
- The adapter receives a stop command even when the robot is already idle.

`status`:

```json
{"bridge_version": "0.1.0", "protocol_version": "0.1", "adapter": "mock",
 "adapter_ready": true, "motion_state": "moving", "active_command": {},
 "last_command": null,
 "limits": {"max_linear_speed_mps": 0.1, "max_angular_speed_radps": 1.0, "max_duration_ms": 3000},
 "connections": {"active": 1, "max": 4}, "uptime_ms": 400}
```

- `connections.active` counts general connections plus the stop-only slot when
  it is in use.

`telemetry` (pull-based in v0.1):

```json
{"source": "mock", "simulated": true, "sequence": 1, "motion_state": "moving",
 "active_command": {}, "last_command": null, "last_stop_reason": null,
 "odometry": {"x_m": 0.02, "y_m": 0.0, "theta_rad": 0.0, "linear_mps": 0.05, "angular_radps": 0.0},
 "uptime_ms": 400}
```

| Field | Meaning |
|---|---|
| `source` | Adapter name. Always `mock` in this version. |
| `simulated` | Always `true`: every robot in the lab is virtual. |
| `sequence` | Increases by one per telemetry response, per Bridge process. |
| `odometry` | Pose in the odometry frame: x forward, y left, theta counter-clockwise, wrapped to (-pi, pi]. Current commanded velocities. |
| `uptime_ms` | Monotonic time since the Bridge started. |

`ping`: `{"pong": true}`

## Error codes

| Code | Meaning | Closes connection |
|---|---|---|
| `INVALID_FRAME_LENGTH` | Frame length is 0. | Yes |
| `FRAME_TOO_LARGE` | Frame length > 65536. | Yes |
| `INVALID_ENCODING` | Body is not UTF-8. | No |
| `INVALID_JSON` | Malformed JSON, not an object, duplicate keys, non-finite numbers or excessive nesting. | No |
| `INVALID_MESSAGE` | Envelope or payload schema violation; `details.field` names the field. | No |
| `UNSUPPORTED_PROTOCOL` | `protocol` is not `jamswift.robot-bridge`. | No |
| `UNSUPPORTED_VERSION` | `version` is not `0.1`; `details.supported` lists the accepted versions. | No |
| `UNKNOWN_MESSAGE_TYPE` | `type` is not a known message type. | No |
| `UNKNOWN_ACTION` | `payload.action` is not a known action. | No |
| `INVALID_VALUE` | A value is outside its allowed range or has the wrong numeric type. | No |
| `DUPLICATE_REQUEST` | `request_id` was already processed (non-stop messages). | No |
| `STALE_COMMAND` | The command could not be dispatched before its `ttl_ms` expired. | No |
| `ROBOT_BUSY` | A motion is already active. Nothing changes; send `stop` first. | No |
| `STOP_ONLY_CONNECTION` | A non-stop message on the reserved stop-only slot. | Yes |
| `SERVER_BUSY` | No connection slot available. | Yes |
| `ADAPTER_UNAVAILABLE` | The adapter reports it is not ready. | No |
| `ADAPTER_FAILURE` | The adapter raised an error (start, stop or odometry). | No |
| `SHUTTING_DOWN` | The Bridge is shutting down. | Yes |
| `INTERNAL_ERROR` | Unexpected internal error; details go to the server log only. | No |

## Golden examples

| File | Content |
|---|---|
| `request_command_forward.json` | Forward 0.05 m/s for 1000 ms. |
| `request_command_left.json` | Left 0.5 rad/s for 1000 ms. |
| `request_stop.json`, `request_status.json`, `request_telemetry.json`, `request_ping.json` | Empty-payload requests. |
| `response_command_accepted.json` | The forward command in state `executing`. |
| `response_status.json`, `response_telemetry.json` | Taken 400 ms into the forward motion. |
| `response_error_robot_busy.json` | The left command sent while the forward motion is active. |
| `response_stop.json` | Stop after 400 ms. |
| `response_ping.json` | Ping. |
| `response_error_invalid_message.json` | Ping with an unknown payload field. |

The examples were produced by the real dispatcher with a fixed clock. A test
replays the same sequence and checks that the live output still has the same
structure.
