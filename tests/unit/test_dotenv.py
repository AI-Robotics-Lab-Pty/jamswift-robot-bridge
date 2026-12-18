from pathlib import Path

import pytest

from robot_bridge.dotenv import load_required_env, missing_variables, parse_dotenv
from robot_bridge.errors import BridgeError, ErrorCode


def test_parses_assignments_comments_and_quotes() -> None:
    text = "# c\nA=1\nexport B = two # note\nC=\"x # y\"\nD='lit\\n'\nE=\n"
    assert parse_dotenv(text) == {"A": "1", "B": "two", "C": "x # y", "D": "lit\\n", "E": ""}


def test_double_quote_escapes() -> None:
    assert parse_dotenv('A="a\\nb"') == {"A": "a\nb"}


@pytest.mark.parametrize("text", ["NOEQUALS", "1A=2", 'A="open', 'A="x" trailing'])
def test_invalid_lines_report_line_number_only(text: str) -> None:
    with pytest.raises(BridgeError) as excinfo:
        parse_dotenv("OK=1\n" + text)
    assert excinfo.value.code is ErrorCode.INVALID_CONFIG
    assert excinfo.value.details == {"line": 2}


def test_missing_variables_respects_allow_empty() -> None:
    values = {"A": "", "B": "1"}
    assert missing_variables(values, ["A", "B", "C"]) == ["A", "C"]
    assert missing_variables(values, ["A", "B"], allow_empty={"A"}) == []


def test_load_required_env_reads_bom_file(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("\ufeffA=1\n", encoding="utf-8")
    assert load_required_env(path, ["A"]) == {"A": "1"}


def test_unreadable_file_is_reported_without_path(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(BridgeError) as excinfo:
        load_required_env(path, ["A"])
    assert excinfo.value.details == {"reason": "UnicodeDecodeError"}
