import os
import re
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path

from robot_bridge.errors import ConfigError

DEFAULT_ENV_FILE = ".env"

_KEY_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_EXPORT_PREFIX = re.compile(r"^export\s+")
_INLINE_COMMENT = re.compile(r"\s+#")
_DOUBLE_QUOTE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def parse_dotenv(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = _EXPORT_PREFIX.sub("", line, count=1)
        key, separator, raw_value = line.partition("=")
        key = key.strip()
        if not separator:
            raise _line_error("expected KEY=value", number)
        if not _KEY_PATTERN.fullmatch(key):
            raise _line_error("invalid variable name", number)
        values[key] = _parse_value(raw_value.strip(), number)
    return values


def load_required_env(
    path: str | os.PathLike[str],
    required: Iterable[str],
    *,
    allow_empty: Collection[str] = (),
) -> dict[str, str]:
    names = list(required)
    text = _read_text(Path(path))
    if text is None:
        raise ConfigError(
            "Environment file not found; every required variable is missing: "
            + ", ".join(names)
            + ".",
            details={"missing": names},
        )
    values = parse_dotenv(text)
    missing = missing_variables(values, names, allow_empty=allow_empty)
    if missing:
        raise ConfigError(
            "Missing required variables in the .env file: " + ", ".join(missing) + ".",
            details={"missing": missing},
        )
    return values


def missing_variables(
    values: Mapping[str, str],
    required: Iterable[str],
    *,
    allow_empty: Collection[str] = (),
) -> list[str]:
    return [
        name
        for name in required
        if name not in values or (name not in allow_empty and not values[name].strip())
    ]


def _read_text(file_path: Path) -> str | None:
    try:
        return file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(
            "Environment file could not be read.", details={"reason": type(exc).__name__}
        ) from exc


def _parse_value(raw: str, number: int) -> str:
    if not raw:
        return ""
    quote = raw[0]
    if quote not in ("'", '"'):
        return _INLINE_COMMENT.split(raw, maxsplit=1)[0].strip()
    value, end = _read_quoted(raw, quote, number)
    rest = raw[end:].strip()
    if rest and not rest.startswith("#"):
        raise _line_error("unexpected characters after closing quote", number)
    return value


def _read_quoted(raw: str, quote: str, number: int) -> tuple[str, int]:
    chars: list[str] = []
    index = 1
    while index < len(raw):
        char = raw[index]
        if char == quote:
            return "".join(chars), index + 1
        if quote == '"' and char == "\\" and index + 1 < len(raw):
            following = raw[index + 1]
            chars.append(_DOUBLE_QUOTE_ESCAPES.get(following, "\\" + following))
            index += 2
            continue
        chars.append(char)
        index += 1
    raise _line_error("unterminated quoted value", number)


def _line_error(reason: str, number: int) -> ConfigError:
    return ConfigError(f"Invalid environment file line: {reason}.", details={"line": number})
