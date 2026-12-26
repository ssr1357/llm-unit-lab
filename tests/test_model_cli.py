import pytest

from unitlab.cli import main, build_parser
from unitlab.model import decode


def test_fenced_json_and_invalid_schema():
    assert decode('```json\n{"tests": [{"name": "test_x"}]}\n```')[0]["name"] == "test_x"
    with pytest.raises(ValueError):
        decode('{"tests": []}')


def test_cli_reports_missing_source(capsys):
    assert main(["analyze", "missing-file.py", "--function", "f"]) == 2
    assert "错误" in capsys.readouterr().err


def test_api_is_default_and_removed_provider_is_rejected():
    parser = build_parser()
    assert parser.parse_args(["generate", "source.py", "--function", "f"]).provider == "api"
    with pytest.raises(SystemExit):
        parser.parse_args(["generate", "source.py", "--function", "f", "--provider", "ollama"])
