import struct

import pytest

from helpers import frame
from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.protocol.constants import MAX_FRAME_BYTES
from robot_bridge.protocol.framing import FrameDecoder, encode_frame


def test_encode_frame_prefixes_big_endian_length() -> None:
    assert encode_frame(b"{}") == b"\x00\x00\x00\x02{}"


def test_encode_frame_rejects_empty_and_oversized_bodies() -> None:
    with pytest.raises(BridgeError) as empty:
        encode_frame(b"")
    assert empty.value.code is ErrorCode.INVALID_FRAME_LENGTH
    with pytest.raises(BridgeError) as large:
        encode_frame(b"x" * (MAX_FRAME_BYTES + 1))
    assert large.value.code is ErrorCode.FRAME_TOO_LARGE


def test_fragmented_frame_byte_by_byte() -> None:
    decoder = FrameDecoder()
    data = frame(b'{"a":1}')
    results: list[bytes | BridgeError] = []
    for index in range(len(data)):
        results.extend(decoder.feed(data[index : index + 1]))
        if index < len(data) - 1:
            assert decoder.in_progress
    assert results == [b'{"a":1}']
    assert not decoder.in_progress


def test_coalesced_frames_in_one_chunk() -> None:
    decoder = FrameDecoder()
    data = frame(b'{"a":1}') + frame(b'{"b":2}') + frame(b'{"c":3}')[:5]
    assert decoder.feed(data) == [b'{"a":1}', b'{"b":2}']
    assert decoder.in_progress
    assert decoder.feed(frame(b'{"c":3}')[5:]) == [b'{"c":3}']


def test_zero_length_is_rejected_and_decoder_fails() -> None:
    decoder = FrameDecoder()
    items = decoder.feed(frame(b"{}") + struct.pack(">I", 0) + b"rest")
    assert items[0] == b"{}"
    assert isinstance(items[1], BridgeError)
    assert items[1].code is ErrorCode.INVALID_FRAME_LENGTH
    assert decoder.failed
    assert decoder.feed(frame(b"{}")) == []


def test_oversized_length_is_rejected_before_body_arrives() -> None:
    decoder = FrameDecoder()
    items = decoder.feed(struct.pack(">I", MAX_FRAME_BYTES + 1))
    assert len(items) == 1
    assert isinstance(items[0], BridgeError)
    assert items[0].code is ErrorCode.FRAME_TOO_LARGE
    assert items[0].closes_connection


def test_maximum_length_is_accepted() -> None:
    decoder = FrameDecoder()
    body = b"x" * MAX_FRAME_BYTES
    assert decoder.feed(frame(body)) == [body]


def test_partial_header_is_pending() -> None:
    decoder = FrameDecoder()
    assert decoder.feed(b"\x00\x00") == []
    assert decoder.in_progress
