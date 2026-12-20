# Operations

## Start and stop (Windows, PowerShell)

```powershell
cd jamswift-robot-bridge
.\.venv\Scripts\Activate.ps1
Copy-Item .env.example .env      # first time only; then review the values
python -m robot_bridge
```

Expected log lines (timestamps omitted):

```text
INFO robot_bridge.server: event=listening host=127.0.0.1 port=8765
INFO robot_bridge: Robot Bridge serving with adapter=mock
```

`Ctrl+C` stops the Bridge. If a motion was active, the log shows
`event=motion_finished ... state=stopped reason=shutdown` before `event=closed`.

If startup fails, the Bridge exits with code 2 and prints an `INVALID_CONFIG`
message naming the variables involved, never their values. If the port is
already in use, the message says that the configured address could not be bound.

The initial mock deployment runs on Windows loopback. Running the Bridge in WSL2
next to ROS 2 needs a separate Windows to WSL2 connectivity check first; that
check has not been done.

## Manual raw-TCP testing

The supported manual test path for the whole lab is the AI Core HTTP API (with
Insomnia). AI Core 0.2.0 includes a Robot Bridge gateway (AI-03,
jamswift-ai-core issue #4) under `/api/v1/robot/*`; it is tested against the
mock adapter only. To check the Bridge alone, save
this standard-library client as a file outside the repository, for example
`bridge_probe.py`:

```python
import json
import socket
import struct
import sys
import uuid


def call(sock: socket.socket, message_type: str, payload: dict) -> dict:
    message = {
        "protocol": "jamswift.robot-bridge",
        "version": "0.1",
        "type": message_type,
        "request_id": uuid.uuid4().hex,
        "correlation_id": "manual-test",
        "ttl_ms": 2000,
        "payload": payload,
    }
    body = json.dumps(message).encode("utf-8")
    sock.sendall(struct.pack(">I", len(body)) + body)
    header = _read(sock, 4)
    return json.loads(_read(sock, struct.unpack(">I", header)[0]))


def _read(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("connection closed by the bridge")
        data += chunk
    return data


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        print(json.dumps(call(sock, "ping", {}), indent=2))
        print(json.dumps(call(sock, "status", {}), indent=2))
        command = {"action": "forward", "linear_speed_mps": 0.05, "duration_ms": 1000}
        print(json.dumps(call(sock, "command", command), indent=2))
        print(json.dumps(call(sock, "telemetry", {}), indent=2))
        print(json.dumps(call(sock, "stop", {}), indent=2))
```

Run it while the Bridge is running:

```powershell
python bridge_probe.py 8765
```

Expected results, with the mock adapter:

| Step | Expected `ok` | Key fields |
|---|---|---|
| `ping` | `true` | `payload.pong == true` |
| `status` | `true` | `adapter == "mock"`, `motion_state == "idle"`, `limits` from `.env` |
| `command` | `true` | `payload.command.state == "executing"` |
| `telemetry` | `true` | `source == "mock"`, `simulated == true`, `motion_state == "moving"` |
| `stop` | `true` | `stopped == true`, `command.stop_reason == "stop_command"` |

The script keeps one connection open for the whole sequence. If it exited right
after `command`, the Bridge would stop the motion with `client_disconnected`,
which is the intended safe behavior.

### Negative checks

Edit the script, or send these payloads with `call(...)`:

| Input | Expected error |
|---|---|
| `{"action": "forward", "linear_speed_mps": 0.2, "duration_ms": 1000}` | `INVALID_VALUE` |
| `{"action": "forward", "linear_speed_mps": 0.05, "duration_ms": 5000}` | `INVALID_VALUE` |
| `{"action": "jump", "duration_ms": 10}` | `UNKNOWN_ACTION` |
| A second `command` while one is active | `ROBOT_BUSY` |
| Same `request_id` sent twice for `ping` | `DUPLICATE_REQUEST` on the second |
| Raw bytes `b"\x00\x00\x00\x00"` | `INVALID_FRAME_LENGTH`, then the connection closes |

## Logs

- Logs are key=value lines: `event`, `session`, `request_id`, `correlation_id`,
  `type`, `action`, `result`, `reason`.
- Payloads are never logged. Values that do not match a safe character set are
  written as `<redacted>`.
- Set `BRIDGE_LOG_LEVEL=DEBUG` in `.env` for more detail.
