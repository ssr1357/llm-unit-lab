import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


def render(tests, function):
    return ("import math\nimport datetime\nimport pytest\n"
            f"from subject import {function} as target\n\n\n" +
            "\n\n".join(t["code"] for t in tests) + "\n")


def classify(events):
    problems = []
    for event in events:
        if event["outcome"] != "failed":
            continue
        kind = event.get("exception", "")
        if kind in {"AssertionError", "Failed"}:
            category = "assertion_review"
        elif event.get("in_target"):
            category = "potential_defect"
        elif event["phase"] == "collect":
            category = "collection_error"  # Source import problems need human diagnosis.
        elif kind in {"NameError", "TypeError", "AttributeError", "ImportError", "ModuleNotFoundError", "SyntaxError"}:
            category = "test_construction"
        else:
            category = "runtime_review"
        problems.append({**event, "category": category})
    return problems


def coverage_summary(data, context):
    files = data.get("files", {})
    entry = next((v for k, v in files.items() if Path(k).name == "subject.py"), {})
    start, end = context["start_line"], context["end_line"]
    executed = {n for n in entry.get("executed_lines", []) if start <= n <= end}
    missing = {n for n in entry.get("missing_lines", []) if start <= n <= end}
    taken = {tuple(n) for n in entry.get("executed_branches", []) if start <= n[0] <= end}
    untaken = {tuple(n) for n in entry.get("missing_branches", []) if start <= n[0] <= end}
    total, branches = len(executed | missing), len(taken | untaken)
    return {"available": bool(entry), "line_percent": 100 * len(executed) / total if total else 0,
            "branch_percent": 100 * len(taken) / branches if branches else (100 if entry else 0),
            "lines_covered": len(executed), "lines_total": total, "branches_covered": len(taken),
            "branches_total": branches, "missing_lines": sorted(missing),
            "missing_branches": sorted(untaken),
            "conditions": [b for b in context["branches"] if b["line"] in {a[0] for a in untaken} or b["line"] in missing]}


class Runner:
    def __init__(self, backend="docker", timeout=30, memory_mb=512, image="unitlab-runner:local"):
        self.backend, self.timeout, self.memory_mb, self.image = backend, timeout, memory_mb, image

    def run(self, source, tests, context, artifact_dir):
        artifact_dir = Path(artifact_dir)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="unitlab-") as directory:
            work = Path(directory)
            shutil.copyfile(source, work / "subject.py")
            shutil.copyfile(Path(__file__).with_name("worker.py"), work / "worker.py")
            (work / "test_generated.py").write_text(render(tests, context["function"]), encoding="utf-8")
            (work / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
            environment = {k: v for k, v in os.environ.items() if k.upper() in {
                "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC", "PATHEXT"}}
            environment.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONIOENCODING="utf-8",
                               PYTHONHASHSEED="0", UNITLAB_MEMORY_MB=str(self.memory_mb),
                               UNITLAB_CPU_SECONDS=str(max(1, math.ceil(self.timeout))))
            container = "unitlab-" + uuid.uuid4().hex
            if self.backend == "docker":
                command = ["docker", "run", "--rm", "--name", container, "--network=none", "--read-only",
                           "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=64",
                           f"--memory={self.memory_mb}m", "--cpus=1", "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m",
                           "--mount", f"type=bind,source={work},target=/work", "-w", "/work",
                           "-e", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1", "-e", "PYTHONDONTWRITEBYTECODE=1",
                           "-e", f"UNITLAB_MEMORY_MB={self.memory_mb}",
                           "-e", f"UNITLAB_CPU_SECONDS={max(1, math.ceil(self.timeout))}",
                           self.image, "python", "worker.py"]
            else:
                command = [sys.executable, "-s", "worker.py"]
            timed_out = False
            # File-backed output avoids unbounded pipe buffering from the generated program.
            with (work / "output.log").open("wb") as log:
                try:
                    process = subprocess.Popen(command, cwd=work, env=environment if self.backend == "local" else None,
                                               stdout=log, stderr=subprocess.STDOUT,
                                               start_new_session=os.name != "nt")
                except OSError as exc:
                    result = {"exit_code": None, "timed_out": False, "events": [], "problems": [],
                              "passed": [], "failed": [], "coverage": coverage_summary({}, context),
                              "seconds": time.monotonic() - started, "output": str(exc),
                              "backend": self.backend, "infrastructure_error": True}
                    (artifact_dir / "execution.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                    return result
                try:
                    process.wait(timeout=self.timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    if self.backend == "docker":
                        try:
                            subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=15)
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                        finally:
                            if process.poll() is None:
                                process.kill()
                    if os.name == "nt":
                        # taskkill may lack enumeration privileges even for a child we own.
                        # The retained process handle still supports direct termination.
                        try:
                            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=5)
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                        finally:
                            if process.poll() is None:
                                process.kill()
                    else:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    process.wait(timeout=10)
            def read_json(name, fallback):
                path = work / name
                if not path.exists():
                    return fallback
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except (ValueError, OSError):
                    return fallback
            events = read_json("events.json", [])
            raw_coverage = read_json("coverage.json", {})
            with (work / "output.log").open("rb") as log:
                log.seek(max(0, (work / "output.log").stat().st_size - 32000))
                output = log.read().decode("utf-8", errors="replace")
            problems = classify(events)
            passed = {e["name"] for e in events if e["phase"] == "call" and e["outcome"] == "passed"}
            failed = {e["name"] for e in problems}
            passed -= failed
            result = {"exit_code": process.returncode, "timed_out": timed_out, "events": events,
                      "problems": problems, "passed": sorted(passed), "failed": sorted(failed),
                      "coverage": coverage_summary(raw_coverage, context), "seconds": time.monotonic() - started,
                      "output": output, "backend": self.backend,
                      "infrastructure_error": not timed_out and (not events or process.returncode not in {0, 1, 2, 5})}
            for name in ("coverage.json", "events.json", "test_generated.py"):
                if (work / name).exists():
                    shutil.copyfile(work / name, artifact_dir / name)
            (artifact_dir / "execution.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            return result
