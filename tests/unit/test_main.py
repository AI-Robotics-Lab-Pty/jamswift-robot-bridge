import socket
import threading
import time
from pathlib import Path

import pytest

from helpers import FrameClient, envelope
from robot_bridge.__main__ import run

EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_missing_env_file_fails_with_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(str(tmp_path / ".env"), threading.Event()) == 2
    err = capsys.readouterr().err
    assert "INVALID_CONFIG" in err
    assert "BRIDGE_HOST" in err
    assert "BRIDGE_LOG_LEVEL" in err


def test_non_loopback_host_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / ".env"
    path.write_text(
        EXAMPLE.read_text(encoding="utf-8").replace("127.0.0.1", "0.0.0.0"), encoding="utf-8"
    )
    assert run(str(path), threading.Event()) == 2
    assert "loopback" in capsys.readouterr().err


def test_runs_until_stop_event(tmp_path: Path) -> None:
    port = free_port()
    path = tmp_path / ".env"
    path.write_text(
        EXAMPLE.read_text(encoding="utf-8").replace("8765", str(port)), encoding="utf-8"
    )
    stop = threading.Event()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(run(str(path), stop)))
    thread.start()
    try:
        deadline = time.monotonic() + 3.0
        client = None
        while client is None and time.monotonic() < deadline:
            try:
                client = FrameClient(("127.0.0.1", port))
            except OSError:
                time.sleep(0.05)
        assert client is not None
        assert client.request(envelope("ping"))["ok"] is True
        client.close()
    finally:
        stop.set()
        thread.join(5.0)
    assert result == [0]
