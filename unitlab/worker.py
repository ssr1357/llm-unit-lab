"""Copied into each disposable work directory; runs only in the child process."""
import json
import os
import sys
from pathlib import Path


def main():
    import coverage
    import pytest

    if os.name != "nt":
        import resource
        memory = int(os.environ.get("UNITLAB_MEMORY_MB", "512")) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        cpu = int(os.environ.get("UNITLAB_CPU_SECONDS", "30"))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_FSIZE, (16 * 1024 * 1024, 16 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))

    class Recorder:
        def __init__(self):
            self.events = []

        def save(self):
            Path("events.json").write_text(json.dumps(self.events), encoding="utf-8")

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(self, item, call):
            outcome = yield
            report = outcome.get_result()
            event = {"name": item.name, "phase": report.when, "outcome": report.outcome,
                     "duration": report.duration, "message": str(report.longrepr or "")[-8000:]}
            if call.excinfo:
                event["exception"] = call.excinfo.type.__name__
                event["in_target"] = any(Path(str(entry.path)).name == "subject.py" for entry in call.excinfo.traceback)
            self.events.append(event)
            self.save()

        def pytest_collectreport(self, report):
            if report.failed:
                self.events.append({"name": report.nodeid, "phase": "collect", "outcome": "failed",
                                    "message": str(report.longrepr)[-8000:]})
                self.save()

    recorder = Recorder()
    cov = coverage.Coverage(branch=True, source=["subject"], config_file=False)
    cov.start()
    code = pytest.main(["test_generated.py", "-q", "--tb=short", "-c", "pytest.ini",
                        "--confcutdir=.", "-p", "no:cacheprovider"], plugins=[recorder])
    cov.stop()
    cov.save()
    try:
        cov.json_report(outfile="coverage.json")
    except coverage.exceptions.NoDataError:
        pass
    recorder.save()
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
