import struct

from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.protocol.constants import HEADER_BYTES, MAX_FRAME_BYTES

_HEADER = struct.Struct(">I")


def encode_frame(body: bytes, *, max_frame_bytes: int = MAX_FRAME_BYTES) -> bytes:
    if not body:
        raise BridgeError(ErrorCode.INVALID_FRAME_LENGTH)
    if len(body) > max_frame_bytes:
        raise BridgeError(ErrorCode.FRAME_TOO_LARGE, details={"limit_bytes": max_frame_bytes})
    return _HEADER.pack(len(body)) + body


class FrameDecoder:
    def __init__(self, *, max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
        self._max_frame_bytes = max_frame_bytes
        self._buffer = bytearray()
        self._failed = False

    @property
    def in_progress(self) -> bool:
        return bool(self._buffer)

    @property
    def failed(self) -> bool:
        return self._failed

    def feed(self, data: bytes) -> list[bytes | BridgeError]:
        if self._failed:
            return []
        self._buffer.extend(data)
        items: list[bytes | BridgeError] = []
        while len(self._buffer) >= HEADER_BYTES:
            (length,) = _HEADER.unpack_from(self._buffer)
            if length == 0:
                items.append(BridgeError(ErrorCode.INVALID_FRAME_LENGTH))
                return self._fail(items)
            if length > self._max_frame_bytes:
                items.append(
                    BridgeError(
                        ErrorCode.FRAME_TOO_LARGE,
                        details={"limit_bytes": self._max_frame_bytes},
                    )
                )
                return self._fail(items)
            end = HEADER_BYTES + length
            if len(self._buffer) < end:
                break
            items.append(bytes(self._buffer[HEADER_BYTES:end]))
            del self._buffer[:end]
        return items

    def _fail(self, items: list[bytes | BridgeError]) -> list[bytes | BridgeError]:
        self._failed = True
        self._buffer.clear()
        return items
