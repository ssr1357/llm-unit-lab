import hashlib
import importlib.metadata
import json
import platform
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .analysis import analyze
from .model import decode, prompt
from .review import audit, validate
from .runner import render


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


@dataclass
class Config:
    mode: str = "coverage"
    max_repairs: int = 3
    max_rounds: int = 3
    max_tests: int = 30
    min_gain: float = 1.0
    target_coverage: float = 95.0
    context_budget: int = 12000
    input_price: float = 0.0
    output_price: float = 0.0

    def validate(self):
        if self.mode not in {"once", "repair", "coverage"}:
            raise ValueError("未知实验模式")
        if not 0 <= self.max_repairs <= 3 or self.max_rounds < 0 or self.max_tests < 1:
            raise ValueError("修复轮数必须为 0–3，补充轮数非负，测试上限至少为 1")
        if not 0 <= self.target_coverage <= 100 or not 0 <= self.min_gain <= 100:
            raise ValueError("覆盖率与增益阈值必须在 0–100 之间")
        if self.context_budget < 1 or self.input_price < 0 or self.output_price < 0:
            raise ValueError("上下文预算必须为正，价格不能为负")


def run_pipeline(source, function, output, model, runner, config=None, requirements="", existing_tests=""):
    config = config or Config()
    config.validate()
    source, output = Path(source).resolve(), Path(output).resolve()
    context = analyze(source, function, requirements, existing_tests, config.context_budget)
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"输出目录非空，避免覆盖已有结果：{output}")
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "context.json", context)
    shutil.copyfile(source, output / "subject.py")
    # Use the snapshot for all executions so source edits cannot change a run halfway through.
    source = output / "subject.py"
    started = time.monotonic()
    records, tests, history, seen = [], [], [], set()
    repairs, rounds, executions = 0, 0, 0
    stop = "completed"
    last = None
    effective = None
    action, feedback = "generate", {}
    replace_names = set()
    previous_score = None

    while True:
        messages = prompt(context, action, feedback, config.max_tests - len(tests) + len(replace_names))
        record = {"index": len(records), "action": action, "messages": messages}
        records.append(record)
        try:
            response = model.complete(messages)
            record.update(response)
            digest = hashlib.sha256(response["text"].encode()).hexdigest()
            if digest in seen:
                stop = "repeated_response"
                break
            seen.add(digest)
            batch = decode(response["text"])
            if len(batch) > config.max_tests - len(tests) + len(replace_names):
                raise ValueError("响应超出测试数量上限")
            batch = [validate(t) for t in batch]
            names = [t["name"] for t in batch]
            if len(set(names)) != len(names):
                raise ValueError("响应包含重复测试名称")
            existing_names = {t["name"] for t in tests}
            if replace_names:
                if set(names) != replace_names:
                    raise ValueError("修复必须仅返回指定的错误测试，并保留其名称")
            elif existing_names & set(names):
                raise ValueError("补充测试不能替换已有测试")
        except (ValueError, SyntaxError, TypeError, KeyError) as exc:
            record["error"] = str(exc)
            write_json(output / "generation.json", records)
            if config.mode != "once" and repairs < config.max_repairs and "text" in record:
                repairs += 1
                action = "repair"
                feedback = {"validation_error": str(exc), "previous_response": record.get("text"),
                            "replace_only": sorted(replace_names), "existing_tests": tests}
                continue
            stop = "generation_error"
            break
        tests = [t for t in tests if t["name"] not in replace_names] + batch
        replace_names = set()
        write_json(output / "generation.json", records)
        write_json(output / "tests.json", tests)
        effective = None
        last = runner.run(source, tests, context, output / f"execution-{executions:02d}")
        executions += 1
        history.append({"action": action, "execution": last})
        if last["timed_out"] or last["infrastructure_error"]:
            effective = None
            stop = "timeout" if last["timed_out"] else "execution_error"
            break
        replace_names = {p["name"] for p in last["problems"] if p["category"] == "test_construction"}
        # A case with a failed assertion or target exception must never enter automatic repair.
        replace_names -= {p["name"] for p in last["problems"] if p["category"] != "test_construction"}
        if replace_names and config.mode != "once" and repairs < config.max_repairs:
            repairs += 1
            action, feedback = "repair", {"replace_only": sorted(replace_names),
                                          "tests": [t for t in tests if t["name"] in replace_names],
                                          "errors": [p for p in last["problems"] if p["name"] in replace_names]}
            continue
        replace_names = set()
        reviews = [audit(t, context) for t in tests]
        eligible = {r["name"] for r in reviews if r["status"] == "evidence_linked"} & set(last["passed"])
        valid_tests = [t for t in tests if t["name"] in eligible]
        effective = runner.run(source, valid_tests, context, output / f"eligible-{executions:02d}") if valid_tests else None
        cov = effective["coverage"] if effective and effective["exit_code"] == 0 else {
            "available": False, "line_percent": 0, "branch_percent": 0}
        score = (cov["line_percent"] + cov["branch_percent"]) / 2
        if config.mode != "coverage":
            stop = "mode_complete"
            break
        if cov["line_percent"] >= config.target_coverage and cov["branch_percent"] >= config.target_coverage:
            stop = "coverage_target"
            break
        if previous_score is not None and score - previous_score < config.min_gain:
            stop = "low_coverage_gain"
            break
        if rounds >= config.max_rounds or len(tests) >= config.max_tests:
            stop = "round_limit" if rounds >= config.max_rounds else "test_limit"
            break
        if any(p["category"] == "collection_error" for p in last["problems"]):
            stop = "collection_review"
            break
        rounds += 1
        previous_score = score
        action, feedback = "supplement", {"coverage": cov, "raw_coverage": last["coverage"],
                                         "existing_tests": tests, "reviews": reviews,
                                         "instruction": "Add new tests for missing paths with documented assertions."}

    reviews = [audit(t, context) for t in tests]
    failures = {p["name"]: p["category"] for p in (last or {}).get("problems", [])}
    for review in reviews:
        if review["name"] in failures:
            review.update(status="pending_review", reason=failures[review["name"]])
        elif review["status"] == "evidence_linked":
            if effective is None or effective.get("timed_out") or effective.get("infrastructure_error"):
                review.update(status="pending_review", reason="未完成有依据测试的独立复核")
            elif review["name"] not in effective["passed"]:
                review.update(status="pending_review", reason="独立复核未通过，可能存在不稳定行为")
    eligible_names = {r["name"] for r in reviews if r["status"] == "evidence_linked"} & set((last or {}).get("passed", []))
    # If a later generation failed, preserve the previous successful execution and its coverage.
    input_tokens = sum(r.get("usage", {}).get("input_tokens", 0) for r in records)
    output_tokens = sum(r.get("usage", {}).get("output_tokens", 0) for r in records)
    call_events = [e for e in (last or {}).get("events", []) if e["phase"] == "call"]
    executable = {e["name"] for e in call_events if e["outcome"] == "passed" or e.get("exception") in {"AssertionError", "Failed"}}
    passed = len((last or {}).get("passed", []))
    empty_cov = {"available": False, "line_percent": 0, "branch_percent": 0}
    report = {"schema_version": 1, "source": context["path"], "function": function, "config": asdict(config),
              "source_sha256": context["sha256"],
              "environment": {"python": platform.python_version(), "platform": platform.platform(),
                              "pytest": importlib.metadata.version("pytest"), "coverage": importlib.metadata.version("coverage")},
              "model": {"provider": type(model).__name__, "name": getattr(model, "model", "replay"),
                        "seed": getattr(model, "seed", None), "base_url": getattr(model, "base_url", None)},
              "execution_limits": {"timeout": runner.timeout, "memory_mb": runner.memory_mb, "image": runner.image},
              "backend": runner.backend, "stop_reason": stop, "test_count": len(tests), "passed": passed,
              "pending_review": sum(r["status"] == "pending_review" for r in reviews),
              "evidence_linked_passed": len(eligible_names), "executable_rate": len(executable) / len(tests) if tests else 0,
              "pass_rate": passed / len(tests) if tests else 0, "repair_rounds": repairs, "supplement_rounds": rounds,
              "model_calls": len(records), "input_tokens": input_tokens, "output_tokens": output_tokens,
              "estimated_cost": (input_tokens * config.input_price + output_tokens * config.output_price) / 1_000_000,
              "seconds": time.monotonic() - started, "raw_coverage": (last or {}).get("coverage", empty_cov),
              "eligible_coverage": effective["coverage"] if effective and effective["exit_code"] == 0 else empty_cov,
              "reviews": reviews, "problems": (last or {}).get("problems", []),
              "note": "Evidence matching is traceability, not semantic proof. Eligible tests are not human-approved tests."}
    write_json(output / "generation.json", records)
    write_json(output / "tests.json", tests)
    write_json(output / "history.json", history)
    write_json(output / "report.json", report)
    (output / "test_generated.py").write_text(render(tests, function), encoding="utf-8")
    (output / "test_evidence_linked.py").write_text(render([t for t in tests if t["name"] in eligible_names], function), encoding="utf-8")
    summary = [f"# 单元测试生成报告：{function}", "", f"停止原因：`{stop}`；执行后端：`{runner.backend}`。", "",
               "| 指标 | 数值 |", "|---|---|", f"| 生成测试 | {len(tests)} |", f"| 通过 | {passed} |",
               f"| 待审核 | {report['pending_review']} |", f"| 有依据且通过 | {len(eligible_names)} |",
               f"| 可执行率 | {report['executable_rate']:.1%} |", f"| 通过率 | {report['pass_rate']:.1%} |",
               f"| 修复 / 补充轮数 | {repairs} / {rounds} |", f"| 模型调用 | {len(records)} |",
               f"| 输入 / 输出 token | {input_tokens} / {output_tokens} |",
               f"| 估算费用 | {report['estimated_cost']:.6f} |", f"| 用时（秒） | {report['seconds']:.2f} |", "",
               "| 覆盖口径 | 行覆盖率 | 分支覆盖率 |", "|---|---|---|"]
    for label, key in [("全部测试（含待审核）", "raw_coverage"), ("有依据且通过的测试", "eligible_coverage")]:
        cov = report[key]
        summary.append(f"| {label} | {cov['line_percent']:.1f}% | {cov['branch_percent']:.1f}% |")
    summary += ["", "引用匹配只检查依据是否可定位，不证明断言语义正确；失败断言与无依据测试不计入有依据测试覆盖率。", "",
                "可执行率：正常通过或到达断言检查的测试数 / 生成测试数；跳过和运行错误不计入。", "",
                "## 场景审核", ""]
    for r in reviews:
        summary.append(f"- `{r['name']}`：{r['status']}；{r['scenario']}；{r['reason']}")
    (output / "report.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return report
