import pytest

from robot_bridge.errors import BridgeError, ErrorCode
from robot_bridge.protocol.codec import decode_message, encode_message


def test_decodes_json_object() -> None:
    assert decode_message('{"a": 1, "b": "é"}'.encode()) == {"a": 1, "b": "é"}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (b"\xff\xfe", ErrorCode.INVALID_ENCODING),
        (b"{not json", ErrorCode.INVALID_JSON),
        (b"[1, 2]", ErrorCode.INVALID_JSON),
        (b'"text"', ErrorCode.INVALID_JSON),
        (b'{"a": 1, "a": 2}', ErrorCode.INVALID_JSON),
        (b'{"a": NaN}', ErrorCode.INVALID_JSON),
        (b'{"a": Infinity}', ErrorCode.INVALID_JSON),
        (b'{"a": -Infinity}', ErrorCode.INVALID_JSON),
        (b'{"a": 1e400}', ErrorCode.INVALID_JSON),
        (b"[" * 100000 + b"]" * 100000, ErrorCode.INVALID_JSON),
    ],
)
def test_rejects_invalid_bodies(body: bytes, code: ErrorCode) -> None:
    with pytest.raises(BridgeError) as excinfo:
        decode_message(body)
    assert excinfo.value.code is code
    assert not excinfo.value.closes_connection


def test_duplicate_key_inside_nested_object_is_rejected() -> None:
    with pytest.raises(BridgeError) as excinfo:
        decode_message(b'{"payload": {"x": 1, "x": 1}}')
    assert excinfo.value.details == {"key": "x"}


def test_encode_message_is_compact_utf8_and_rejects_nan() -> None:
    assert encode_message({"a": "é"}) == '{"a":"é"}'.encode()
    with pytest.raises(ValueError, match="Out of range"):
        encode_message({"a": float("nan")})
