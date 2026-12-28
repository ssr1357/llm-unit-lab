"""Reproduce the UnitLab feedback trace and two fixed assertion controls offline."""
import argparse
import copy
import csv
import hashlib
import importlib.metadata
import json
import platform
import sys
import tempfile
from pathlib import Path


BASE = "d93e83b019ee8ae2ec336dfa02ff54305ddb519a"
SOURCE_DIGEST = "de394b578c7d28e64cfc24dcc4f43c9f13d1a3fa27db93b3d16ffe79097c2a8b"
# Each change is applied separately to clamp. No other function or docstring changes.
EDITS = [
    ("M1", "return lower", "return lower + 1"),
    ("M2", "return upper", "return upper - 1"),
    ("M3", "return value", "return lower"),
    ("M4", "return lower", "return lower - 1"),
    ("M5", "return upper", "return upper + 1"),
    ("M6", 'raise ValueError("lower exceeds upper")', "return value"),
]


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_sources(repo):
    digest = hashlib.sha256()
    paths = sorted((repo / "unitlab").glob("*.py"))
    paths += [repo / "examples" / name for name in ("replay_bug.json", "replay_clamp.json", "subjects.py")]
    for p in paths:
        digest.update(p.relative_to(repo).as_posix().encode() + b"\0")
        digest.update(p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    check(digest.hexdigest() == SOURCE_DIGEST, f"Expected the UnitLab sources and fixtures from {BASE}")


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def make_suites(replay, bug):
    exact = replay[1]["tests"] + replay[2]["tests"]
    ranged = copy.deepcopy(exact)
    for test in ranged:
        if test["name"] == "test_invalid_bounds":
            continue
        bounds = (3, 3) if test["name"] == "test_equal_bounds" else (0, 10)
        prefix, call = test["code"].split("assert ")
        call = call.split(" == ")[0]
        test["code"] = f"{prefix}assert {bounds[0]} <= {call} <= {bounds[1]}"
    spec = bug[0]["tests"][:1]
    misleading = copy.deepcopy(spec)
    misleading[0]["code"] = misleading[0]["code"].replace("== 3", "== -3")
    return {"range": ranged, "exact": exact, "spec": spec, "mirrors_bug": misleading}


def change_clamp(source, old, new):
    before, rest = source.split("def clamp(", 1)
    body, after = rest.split("def normalize_name(", 1)
    check(body.count(old + "\n") == 1, f"Ambiguous edit: {old}")
    return before + "def clamp(" + body.replace(old + "\n", new + "\n") + "def normalize_name(" + after


def feedback_row(mode, report):
    raw, eligible = report["raw_coverage"], report["eligible_coverage"]
    return dict(mode=mode, responses=report["model_calls"], repairs=report["repair_rounds"],
                supplements=report["supplement_rounds"], tests=report["test_count"], passed=report["passed"],
                linked_passed=report["evidence_linked_passed"], raw_lines=raw["lines_covered"],
                total_lines=raw["lines_total"], raw_branches=raw["branches_covered"],
                total_branches=raw["branches_total"], eligible_available=int(eligible["available"]),
                eligible_lines=eligible.get("lines_covered"), eligible_branches=eligible.get("branches_covered"),
                eligible_line_pct=eligible["line_percent"], eligible_branch_pct=eligible["branch_percent"],
                failure_category="|".join(p["category"] for p in report["problems"]),
                stop_reason=report["stop_reason"])


def control_row(fn, variant, group, report):
    problems = report["problems"]
    label = f"{fn}/{variant}/{group}"
    check(report["executable_rate"] == 1 and len(problems) == report["test_count"] - report["passed"],
          f"{label}: an expected call did not complete")
    check(all(p["phase"] == "call" and p["category"] == "assertion_review" for p in problems),
          f"{label}: unexpected failure type")
    cov = report["raw_coverage"]
    return dict(function=fn, variant=variant, suite=group, tests=report["test_count"], passed=report["passed"],
                detected=bool(problems), linked_passed=report["evidence_linked_passed"],
                lines=cov["lines_covered"], total_lines=cov["lines_total"],
                branches=cov["branches_covered"], total_branches=cov["branches_total"],
                failures=[dict(test=p["name"], category=p["category"], exception=p["exception"]) for p in problems])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=Path.cwd(), type=Path, help="Trusted UnitLab checkout (default: cwd)")
    parser.add_argument("--out", required=True, type=Path, help="New or empty output directory")
    parser.add_argument("--memory-mb", type=int, default=512, help="Local worker limit in MiB on POSIX")
    args = parser.parse_args()
    repo, out = args.repo.resolve(), args.out.resolve()
    if args.memory_mb < 128 or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        parser.error("Use at least 128 MiB and a new or empty output directory.")
    check_sources(repo)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(repo))
    from unitlab.model import ReplayModel
    from unitlab.pipeline import Config, run_pipeline
    from unitlab.runner import Runner

    examples = repo / "examples"
    source = (examples / "subjects.py").read_text(encoding="utf-8")
    replay = json.loads((examples / "replay_clamp.json").read_text(encoding="utf-8"))
    suites = make_suites(replay, json.loads((examples / "replay_bug.json").read_text(encoding="utf-8")))
    runner = Runner(backend="local", memory_mb=args.memory_mb)

    def execute(fn, code, responses, mode="once"):
        with tempfile.TemporaryDirectory(prefix="unitlab-control-") as directory:
            tmp = Path(directory)
            (tmp / "subjects.py").write_text(code, encoding="utf-8")
            save_json(tmp / "responses.json", responses)
            report = run_pipeline(tmp / "subjects.py", fn, tmp / "run", ReplayModel(tmp / "responses.json"),
                                  runner, config=Config(mode=mode))
        check(report["stop_reason"] == ("coverage_target" if mode == "coverage" else "mode_complete"),
              f"{fn}/{mode}: {report['stop_reason']}. Check dependencies and local worker limits.")
        check(report["raw_coverage"]["available"], f"{fn}/{mode}: missing coverage")
        check(report["passed"] == report["evidence_linked_passed"] and
              bool(report["passed"]) == report["eligible_coverage"]["available"],
              f"{fn}/{mode}: unexpected independent replay result")
        return report

    feedback = [feedback_row(m, execute("clamp", source, replay, m)) for m in ("once", "repair", "coverage")]
    check([(r["passed"], r["raw_branches"], r["eligible_branches"]) for r in feedback] ==
          [(0, 3, None), (1, 3, 3), (5, 6, 6)], "Unexpected feedback trace")

    runs, mutants = [], []
    for variant, old, new in [("base", "", "")] + EDITS:
        code = change_clamp(source, old, new) if old else source
        for group in ("range", "exact"):
            report = execute("clamp", code, [{"tests": suites[group]}])
            row = control_row("clamp", variant, group, report)
            runs.append(row)
            if variant == "base":
                check((row["passed"], row["tests"], row["lines"], row["total_lines"], row["branches"],
                       row["total_branches"]) == (5, 5, 8, 8, 6, 6), f"{group}: invalid baseline")
        if old:
            mutants.append(dict(variant=variant, original=old, replacement=new,
                                range_detected=int(runs[-2]["detected"]), exact_detected=int(runs[-1]["detected"])))

    for group, passed in (("spec", 0), ("mirrors_bug", 1)):
        report = execute("buggy_absolute", source, [{"tests": suites[group]}])
        check((report["test_count"], report["passed"], report["pending_review"]) == (1, passed, 1 - passed),
              f"{group}: unexpected review outcome")
        runs.append(control_row("buggy_absolute", "original_bug", group, report))

    results = dict(reference_revision=BASE, source_digest=SOURCE_DIGEST, python=platform.python_version(),
                   pytest=importlib.metadata.version("pytest"), coverage=importlib.metadata.version("coverage"),
                   memory_mb=args.memory_mb, mode="once", provider="replay", backend="local", runs=runs,
                   range_detected=sum(r["range_detected"] for r in mutants),
                   exact_detected=sum(r["exact_detected"] for r in mutants))
    out.mkdir(parents=True, exist_ok=True)
    save_csv(out / "feedback.csv", feedback)
    save_json(out / "inputs.json", suites)
    save_csv(out / "mutants.csv", mutants)
    save_json(out / "results.json", results)
    print("Feedback modes:", len(feedback), "| Controls:", len(runs),
          "| Mutants detected (range / exact):", results["range_detected"], results["exact_detected"])


if __name__ == "__main__":
    main()
