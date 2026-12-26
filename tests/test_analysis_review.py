import ast
from pathlib import Path

import pytest

from unitlab.analysis import analyze
from unitlab.review import audit, validate
from unitlab.runner import classify, coverage_summary


def test_transitive_dependency_and_no_import_execution(tmp_path):
    source = tmp_path / "example.py"
    source.write_text('LIMIT = 10\ndef helper(x):\n    return min(x, LIMIT)\ndef f(x: int) -> int:\n    """Cap at ten."""\n    if x < 0:\n        return 0\n    return helper(x)\nraise RuntimeError("never imported")\n')
    context = analyze(source, "f")
    assert "LIMIT = 10" in context["dependencies"]
    assert any("def helper" in d for d in context["dependencies"])
    assert context["return_annotation"] == "int"
    assert context["branches"][0]["variables"] == ["x"]
    with pytest.raises(ValueError, match="预算"):
        analyze(source, "f", token_budget=10)


def test_missing_and_async_functions(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("async def f():\n    return 1\n")
    with pytest.raises(ValueError, match="async"):
        analyze(source, "f")
    with pytest.raises(ValueError, match="未找到"):
        analyze(source, "absent")


def test_evidence_is_exact_and_never_inferred_from_source():
    test = {"name": "test_x", "evidence": {"source": "docstring", "quote": "Return zero"}}
    assert audit(test, {"docstring": "Return zero for empty input."})["status"] == "evidence_linked"
    assert audit(test, {"docstring": "Return one."})["status"] == "pending_review"
    test["evidence"]["source"] = "source"
    assert audit(test, {"source": "Return zero"})["status"] == "pending_review"


@pytest.mark.parametrize("code", [
    "import os\ndef test_x():\n    assert target(1) == 2",
    "@pytest.mark.skip\ndef test_x():\n    assert target(1) == 2",
    "def test_x(tmp_path):\n    assert target(1) == 2",
    "def test_x():\n    assert eval('target(1)') == 2",
    "def test_x():\n    target(1)",
    "def test_x():\n    assert target.__globals__ == {}",
])
def test_reject_unsupported_test_shapes(code):
    with pytest.raises(ValueError):
        validate({"name": "test_x", "code": code})


def test_failure_classification_prioritizes_target_and_assertions():
    base = {"name": "test_x", "phase": "call", "outcome": "failed"}
    events = [{**base, "exception": "AssertionError", "in_target": True},
              {**base, "exception": "TypeError", "in_target": True},
              {**base, "exception": "NameError", "in_target": False}]
    assert [p["category"] for p in classify(events)] == ["assertion_review", "potential_defect", "test_construction"]


def test_coverage_filters_other_functions():
    data = {"files": {"subject.py": {"executed_lines": [1, 5, 6, 20], "missing_lines": [7, 21],
                                      "executed_branches": [[6, 7], [20, 21]], "missing_branches": [[6, -5]]}}}
    result = coverage_summary(data, {"start_line": 5, "end_line": 8, "branches": []})
    assert result["lines_total"] == 3
    assert result["branch_percent"] == 50
    assert result["missing_lines"] == [7]
