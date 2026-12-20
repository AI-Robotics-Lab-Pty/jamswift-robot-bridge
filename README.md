# Robot Bridge

Loopback TCP/JSON bridge between AI Core and virtual robots. It owns the Robot
Bridge protocol, command validation, the motion safety supervisor and the robot
adapters. All robotics is virtual.

## Status

| Component | State |
|---|---|
| Project foundation (BR-01, issue #1) | Implemented |
| Protocol v0.1, length-prefixed TCP/JSON (BR-02, issue #3) | Implemented; canonical spec in [docs/protocol.md](docs/protocol.md) |
| Bounded TCP server, safety supervisor, watchdog (BR-04, issue #5) | Implemented |
| Mock robot adapter | Implemented (`BRIDGE_ADAPTER=mock`) |
| Deterministic protocol, supervisor and loopback tests | Implemented; executed locally on Windows and in GitHub-hosted CI |
| GitHub Actions CI (Ubuntu and Windows) | Run 50447191311 on commit 7f5a5e8 passed on both |
| ROS 2 adapter (BR-05, issue #6) | Not implemented |
| WSL2 deployment and Windows to WSL2 connectivity | Not verified |
| Motion limits against the Webots e-puck | Not verified; provisional software limits only |
| Local-AI-generated protocol tests (BR-03, issue #4) | Re-scoped to a future, human-reviewed Testing Agent experiment; normal automated tests live here |

Accepting a command means that the Bridge validated it and that the adapter
started the motion. It never means that the motion was verified in a simulator.
With the mock adapter, every result comes from the mock and is labelled
`"source": "mock"`.

## Requirements

- Python 3.12+
- No runtime dependencies (standard library only). Dev tools: `pytest`, `ruff`.

## Setup (Windows, PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## Configuration

All settings come only from a local `.env` file in the working directory, which
Git ignores. The code has no built-in defaults, ignores process environment
variables and accepts no command-line options:

```powershell
Copy-Item .env.example .env
```

| Variable | Example | Meaning |
|---|---|---|
| `BRIDGE_HOST` | `127.0.0.1` | Bind address; must be loopback (`127.0.0.1`, `::1`, `localhost`). |
| `BRIDGE_PORT` | `8765` | TCP port, 1-65535. |
| `BRIDGE_ADAPTER` | `mock` | Robot adapter. Only `mock` exists in this version; `ros2` is refused. |
| `BRIDGE_MAX_CONNECTIONS` | `4` | General connection slots (1-64). One extra stop-only slot is always reserved. |
| `BRIDGE_IDLE_TIMEOUT_S` | `30` | Close a connection with no frame in progress after this many seconds. |
| `BRIDGE_FRAME_TIMEOUT_S` | `5` | A started frame must be complete within this many seconds. Also the send timeout. |
| `BRIDGE_MAX_LINEAR_SPEED_MPS` | `0.10` | Configured limit; must be > 0 and <= 0.10 (hard cap in code). |
| `BRIDGE_MAX_ANGULAR_SPEED_RADPS` | `1.0` | Configured limit; must be > 0 and <= 1.0 (hard cap in code). |
| `BRIDGE_MAX_DURATION_MS` | `3000` | Configured limit; 1-3000 (hard cap in code). |
| `BRIDGE_WATCHDOG_GRACE_MS` | `250` | Watchdog forces a stop this long after a motion deadline (1-5000). |
| `BRIDGE_DEDUP_CAPACITY` | `1024` | Number of recent request IDs remembered for replay rejection. |
| `BRIDGE_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |

Every variable must be present. Startup fails with exit code 2 and an
`INVALID_CONFIG` message listing the missing names (never their values).

The values must also be consistent: `BRIDGE_IDLE_TIMEOUT_S * 1000` must be
greater than `BRIDGE_MAX_DURATION_MS + BRIDGE_WATCHDOG_GRACE_MS`, so an owner
waiting for a command is never disconnected by the idle timeout while the
command can still run. A violation also fails with `INVALID_CONFIG`. See
[docs/safety.md](docs/safety.md#timeout-consistency).

## Running

```powershell
python -m robot_bridge          # or: robot-bridge
```

Stop it with `Ctrl+C`. Shutdown stops any active motion with reason `shutdown`
before closing connections. See [docs/operations.md](docs/operations.md) for
manual raw-TCP testing.

## Checks

```powershell
ruff check .
ruff format --check .
pytest
```

The test suite includes loopback integration tests that start temporary servers
on `127.0.0.1` with an ephemeral port. No simulator, GPU or network access is
needed.

## Documentation

- [Protocol v0.1](docs/protocol.md): framing, messages, error codes, lifecycle.
- [Architecture](docs/architecture.md): modules, threads and sequence diagrams.
- [Safety](docs/safety.md): limits, stop priority, watchdog and what is verified.
- [Operations](docs/operations.md): running and manual testing.
- [Golden examples](examples/messages/): one JSON file per message kind, validated by the tests.
