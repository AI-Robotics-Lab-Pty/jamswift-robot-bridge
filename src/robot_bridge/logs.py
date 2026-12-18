import logging
import re

_SAFE_VALUE = re.compile(r"[A-Za-z0-9._:/-]{1,128}")


def format_fields(fields: dict[str, object]) -> str:
    return " ".join(f"{key}={_format_value(value)}" for key, value in fields.items())


def log_event(logger: logging.Logger, level: int, event: str, **fields: object) -> None:
    if logger.isEnabledFor(level):
        suffix = format_fields(fields)
        logger.log(level, "event=%s%s", event, f" {suffix}" if suffix else "")


def _format_value(value: object) -> str:
    if value is None:
        return "-"
    text = str(value)
    if _SAFE_VALUE.fullmatch(text):
        return text
    return "<redacted>"
