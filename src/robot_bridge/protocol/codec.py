import json
import math

from robot_bridge.errors import BridgeError, ErrorCode


def decode_message(body: bytes) -> dict[str, object]:
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise BridgeError(ErrorCode.INVALID_ENCODING) from None
    try:
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
            parse_float=_parse_finite_float,
        )
    except _DuplicateKeyError as exc:
        raise BridgeError(
            ErrorCode.INVALID_JSON,
            "The JSON object contains a duplicate key.",
            details={"key": exc.key},
        ) from None
    except _NonFiniteError:
        raise BridgeError(ErrorCode.INVALID_JSON, "Non-finite numbers are not allowed.") from None
    except ValueError:
        raise BridgeError(ErrorCode.INVALID_JSON) from None
    except RecursionError:
        raise BridgeError(
            ErrorCode.INVALID_JSON, "The JSON document is nested too deeply."
        ) from None
    if not isinstance(value, dict):
        raise BridgeError(ErrorCode.INVALID_JSON, "The JSON document must be an object.")
    return value


def encode_message(message: dict[str, object]) -> bytes:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


class _DuplicateKeyError(ValueError):
    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key if len(key) <= 64 else key[:64]


class _NonFiniteError(ValueError):
    pass


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError(key)
        result[key] = value
    return result


def _reject_constant(_name: str) -> float:
    raise _NonFiniteError


def _parse_finite_float(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise _NonFiniteError
    return value
