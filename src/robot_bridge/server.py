import itertools
import logging
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from robot_bridge.dispatcher import ConnectionStats, RequestDispatcher, Session
from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.logs import log_event
from robot_bridge.network import address_family, bind_host, is_loopback_host
from robot_bridge.protocol.codec import encode_message
from robot_bridge.protocol.constants import HEADER_BYTES, MAX_FRAME_BYTES
from robot_bridge.protocol.framing import FrameDecoder, encode_frame
from robot_bridge.protocol.messages import StopReason
from robot_bridge.supervisor import MotionSupervisor

logger = logging.getLogger(__name__)

ACCEPT_POLL_S = 0.2
REJECT_LINGER_S = 0.2
RECV_BYTES = HEADER_BYTES + MAX_FRAME_BYTES
BACKLOG = 16


@dataclass(frozen=True, slots=True)
class ServerSettings:
    host: str
    port: int
    max_connections: int
    idle_timeout_s: float
    frame_timeout_s: float


class BridgeServer:
    def __init__(
        self,
        settings: ServerSettings,
        supervisor: MotionSupervisor,
        dispatcher_factory: Callable[[Callable[[], ConnectionStats]], RequestDispatcher],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not is_loopback_host(settings.host):
            raise BridgeError(
                ErrorCode.INVALID_CONFIG, "The bridge may only bind to a loopback address."
            )
        self._settings = settings
        self._supervisor = supervisor
        self._clock = clock
        self._dispatcher = dispatcher_factory(self.connection_stats)
        self._lock = threading.Lock()
        self._general = 0
        self._reserved_in_use = False
        self._connections: dict[int, socket.socket] = {}
        self._threads: set[threading.Thread] = set()
        self._ids = itertools.count(1)
        self._closing = threading.Event()
        self._listener: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None

    @property
    def dispatcher(self) -> RequestDispatcher:
        return self._dispatcher

    @property
    def address(self) -> tuple[str, int]:
        if self._listener is None:
            raise RuntimeError("server is not started")
        host, port = self._listener.getsockname()[:2]
        return host, port

    def connection_stats(self) -> ConnectionStats:
        with self._lock:
            active = self._general + (1 if self._reserved_in_use else 0)
        return ConnectionStats(active=active, max=self._settings.max_connections)

    def start(self) -> None:
        host = bind_host(self._settings.host)
        listener = socket.create_server(
            (host, self._settings.port),
            family=address_family(host),
            backlog=BACKLOG,
        )
        listener.settimeout(ACCEPT_POLL_S)
        self._listener = listener
        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="bridge-accept", daemon=True
        )
        self._accept_thread.start()
        log_event(logger, logging.INFO, "listening", host=host, port=self.address[1])

    def close(self, timeout_s: float = 5.0) -> None:
        if self._closing.is_set():
            return
        self._closing.set()
        try:
            self._supervisor.shutdown()
        except BridgeError:
            logger.error("adapter stop failed during shutdown")
        if self._listener is not None:
            self._listener.close()
        if self._accept_thread is not None:
            self._accept_thread.join(timeout_s)
        with self._lock:
            connections = list(self._connections.values())
            threads = list(self._threads)
        for conn in connections:
            _shutdown_socket(conn)
        deadline = time.monotonic() + timeout_s
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        log_event(logger, logging.INFO, "closed")

    def _accept_loop(self) -> None:
        listener = self._listener
        if listener is None:
            return
        while not self._closing.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                if self._closing.is_set():
                    return
                logger.exception("accept failed")
                continue
            self._admit(conn)

    def _admit(self, conn: socket.socket) -> None:
        with self._lock:
            if self._closing.is_set():
                slot = None
            elif self._general < self._settings.max_connections:
                self._general += 1
                slot = "general"
            elif not self._reserved_in_use:
                self._reserved_in_use = True
                slot = "reserved"
            else:
                slot = None
            if slot is not None:
                session = Session(session_id=next(self._ids), stop_only=slot == "reserved")
                self._connections[session.session_id] = conn
        if slot is None:
            code = ErrorCode.SHUTTING_DOWN if self._closing.is_set() else ErrorCode.SERVER_BUSY
            self._reject(conn, BridgeError(code))
            return
        thread = threading.Thread(
            target=self._serve, args=(conn, session), name=f"bridge-conn-{session.session_id}"
        )
        thread.daemon = True
        with self._lock:
            self._threads.add(thread)
        log_event(logger, logging.INFO, "connected", session=session.session_id, slot=slot)
        thread.start()

    def _reject(self, conn: socket.socket, error: BridgeError) -> None:
        log_event(logger, logging.WARNING, "connection_rejected", result=error.code.value)
        try:
            conn.settimeout(REJECT_LINGER_S)
            conn.sendall(encode_frame(encode_message(self._dispatcher.error_for(error))))
            conn.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + REJECT_LINGER_S
            while time.monotonic() < deadline and conn.recv(4096):
                pass
        except OSError:
            pass
        finally:
            conn.close()

    def _serve(self, conn: socket.socket, session: Session) -> None:
        reason = "eof"
        try:
            reason = self._connection_loop(conn, session)
        except Exception:
            logger.exception("connection handler failed session=%s", session.session_id)
            reason = "error"
        finally:
            stop_reason = (
                StopReason.SHUTDOWN if self._closing.is_set() else StopReason.CLIENT_DISCONNECTED
            )
            stopped = self._supervisor.stop_if_owner(session, stop_reason)
            conn.close()
            with self._lock:
                self._connections.pop(session.session_id, None)
                if session.stop_only:
                    self._reserved_in_use = False
                else:
                    self._general -= 1
                self._threads.discard(threading.current_thread())
            log_event(
                logger,
                logging.INFO,
                "disconnected",
                session=session.session_id,
                reason=reason,
                motion_stopped=stopped,
            )

    def _connection_loop(self, conn: socket.socket, session: Session) -> str:
        decoder = FrameDecoder()
        frame_started: float | None = None
        while not self._closing.is_set():
            now = self._clock()
            if frame_started is None:
                timeout = self._settings.idle_timeout_s
            else:
                timeout = self._settings.frame_timeout_s - (now - frame_started)
                if timeout <= 0:
                    return "frame_timeout"
            conn.settimeout(timeout)
            try:
                data = conn.recv(RECV_BYTES)
            except TimeoutError:
                return "frame_timeout" if frame_started is not None else "idle_timeout"
            except OSError:
                return "reset"
            if not data:
                return "eof" if frame_started is None else "partial_frame"
            received_at = self._clock()
            was_in_progress = decoder.in_progress
            items = decoder.feed(data)
            completed = False
            for item in items:
                if isinstance(item, BridgeError):
                    self._send(conn, self._dispatcher.error_for(item))
                    return "protocol_error"
                completed = True
                response = self._dispatcher.handle_frame(item, session, received_at)
                if not self._send(conn, response):
                    return "send_failed"
                error = response.get("error")
                if session.stop_only:
                    return "stop_only_done"
                if isinstance(error, dict) and error.get("code") in _CLOSING_CODE_VALUES:
                    return "protocol_error"
            if decoder.in_progress:
                if not was_in_progress or completed:
                    frame_started = received_at
            else:
                frame_started = None
        return "shutdown"

    def _send(self, conn: socket.socket, message: dict[str, object]) -> bool:
        try:
            conn.settimeout(self._settings.frame_timeout_s)
            conn.sendall(encode_frame(encode_message(message)))
        except OSError:
            return False
        return True


_CLOSING_CODE_VALUES = frozenset(
    {
        ErrorCode.INVALID_FRAME_LENGTH.value,
        ErrorCode.FRAME_TOO_LARGE.value,
        ErrorCode.STOP_ONLY_CONNECTION.value,
        ErrorCode.SERVER_BUSY.value,
        ErrorCode.SHUTTING_DOWN.value,
    }
)


def _shutdown_socket(conn: socket.socket) -> None:
    try:
        conn.shutdown(socket.SHUT_RDWR)
    except OSError:
        return
