import json
from pathlib import Path

import pytest

from unitlab.model import ReplayModel
from unitlab.pipeline import Config, run_pipeline
from unitlab.runner import Runner

ROOT = Path(__file__).resolve().parents[1]


def test_full_replay_repairs_and_supplements(tmp_path):
    output = tmp_path / "run"
    report = run_pipeline(ROOT / "examples/subjects.py", "clamp", output,
                          ReplayModel(ROOT / "examples/replay_clamp.json"), Runner("local"), Config())
    assert report["stop_reason"] == "coverage_target"
    assert report["repair_rounds"] == 1
    assert report["supplement_rounds"] == 1
    assert report["passed"] == 5
    assert report["eligible_coverage"]["line_percent"] == 100
    assert report["eligible_coverage"]["branch_percent"] == 100
    assert (output / "test_generated.py").exists()
    assert len(json.loads((output / "generation.json").read_text(encoding="utf-8"))) == 3
    with pytest.raises(ValueError, match="非空"):
        run_pipeline(ROOT / "examples/subjects.py", "clamp", output, None, Runner("local"))


def test_failed_assertion_is_preserved_and_not_repaired(tmp_path):
    model = ReplayModel(ROOT / "examples/replay_bug.json")
    report = run_pipeline(ROOT / "examples/subjects.py", "buggy_absolute", tmp_path / "bug", model,
                          Runner("local"), Config(mode="repair"))
    assert model.index == 1
    assert report["repair_rounds"] == 0
    assert report["pending_review"] == 1
    assert report["problems"][0]["category"] == "assertion_review"
    assert "assert target(-3) == 3" in (tmp_path / "bug/test_generated.py").read_text()
    assert "test_negative" not in (tmp_path / "bug/test_evidence_linked.py").read_text()


def test_unsubstantiated_tests_excluded_from_eligible_coverage(tmp_path):
    replay = tmp_path / "responses.json"
    replay.write_text(json.dumps([{"tests": [{"name": "test_x", "code": "def test_x():\n    assert target(3) == 3"}]}]))
    report = run_pipeline(ROOT / "examples/subjects.py", "buggy_absolute", tmp_path / "out",
                          ReplayModel(replay), Runner("local"), Config(mode="once"))
    assert report["passed"] == 1
    assert report["pending_review"] == 1
    assert report["eligible_coverage"]["line_percent"] == 0


class ScriptedModel:
    def __init__(self, responses):
        self.responses = iter(responses)

    def complete(self, messages):
        return {"text": next(self.responses), "usage": {"input_tokens": 10, "output_tokens": 20}}


def test_invalid_responses_bounded_and_recorded(tmp_path):
    model = ScriptedModel(["bad1", "bad2", "bad3", "bad4", "bad5"])
    report = run_pipeline(ROOT / "examples/subjects.py", "clamp", tmp_path / "out", model, Runner("local"))
    assert report["stop_reason"] == "generation_error"
    assert report["model_calls"] == 4
    assert report["repair_rounds"] == 3
    assert (tmp_path / "out/report.md").exists()


def test_repeated_response_stops(tmp_path):
    model = ScriptedModel(["bad", "bad"])
    report = run_pipeline(ROOT / "examples/subjects.py", "clamp", tmp_path / "out", model, Runner("local"))
    assert report["stop_reason"] == "repeated_response"
    assert report["model_calls"] == 2


def test_timeout_terminates_worker(tmp_path):
    from unitlab.analysis import analyze
    source = tmp_path / "subject.py"
    source.write_text("def spin():\n    while True:\n        pass\n")
    result = Runner("local", timeout=2).run(source,
        [{"name": "test_spin", "code": "def test_spin():\n    assert target() == 1"}],
        analyze(source, "spin"), tmp_path / "execution")
    assert result["timed_out"]
    assert result["seconds"] < 15


def test_repair_cannot_overwrite_failed_assertion(tmp_path):
    evidence = {"source": "docstring", "quote": "Return the nonnegative absolute value of the input"}
    first = {"tests": [
        {"name": "test_bug", "code": "def test_bug():\n    assert target(-3) == 3", "evidence": evidence},
        {"name": "test_typo", "code": "def test_typo():\n    assert target(3) == expected", "evidence": evidence}]}
    bad_repair = {"tests": [
        {"name": "test_bug", "code": "def test_bug():\n    assert target(-3) == -3", "evidence": evidence},
        {"name": "test_typo", "code": "def test_typo():\n    assert target(3) == 3", "evidence": evidence}]}
    report = run_pipeline(ROOT / "examples/subjects.py", "buggy_absolute", tmp_path / "out",
                          ScriptedModel([json.dumps(first), json.dumps(bad_repair)]), Runner("local"),
                          Config(mode="repair", max_repairs=1))
    assert report["stop_reason"] == "generation_error"
    assert "assert target(-3) == 3" in (tmp_path / "out/test_generated.py").read_text()
    assert "assert target(-3) == -3" not in (tmp_path / "out/test_generated.py").read_text()


def test_no_gain_stops_supplementing(tmp_path):
    def response(name, value):
        return json.dumps({"tests": [{"name": name, "code": f"def {name}():\n    assert target({value}, 0, 10) == {value}",
                                     "evidence": {"source": "docstring", "quote": "otherwise value"}}]})
    report = run_pipeline(ROOT / "examples/subjects.py", "clamp", tmp_path / "out",
                          ScriptedModel([response("test_first", 5), response("test_second", 6)]),
                          Runner("local"), Config())
    assert report["stop_reason"] == "low_coverage_gain"
    assert report["supplement_rounds"] == 1
    assert report["test_count"] == 2


def test_missing_execution_backend_produces_report(tmp_path, monkeypatch):
    import unitlab.runner

    def unavailable(*args, **kwargs):
        raise FileNotFoundError("docker is not installed")

    monkeypatch.setattr(unitlab.runner.subprocess, "Popen", unavailable)
    report = run_pipeline(ROOT / "examples/subjects.py", "buggy_absolute", tmp_path / "out",
                          ReplayModel(ROOT / "examples/replay_bug.json"), Runner("docker"))
    assert report["stop_reason"] == "execution_error"
    assert (tmp_path / "out/report.json").exists()
    assert report["evidence_linked_passed"] == 0
