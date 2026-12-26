import argparse
import csv
import json
import os
import statistics
import sys
from pathlib import Path

from .analysis import analyze
from .model import APIModel, ReplayModel
from .pipeline import Config, run_pipeline, write_json
from .runner import Runner


def build_parser():
    parser = argparse.ArgumentParser(prog="unitlab", description="基于 LLM 的 Python 单元测试生成、审核与覆盖率反馈")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("analyze", "generate", "experiment"):
        p = sub.add_parser(name)
        p.add_argument("source", type=Path)
        p.add_argument("--function", required=True)
        p.add_argument("--requirements", type=Path, help="UTF-8 需求说明文件")
        p.add_argument("--existing-tests", type=Path, help="作为行为依据的已有测试文件（不执行）")
        p.add_argument("--context-budget", type=int, default=12000)
        p.add_argument("--output", type=Path, default=Path("runs") / name)
        if name == "analyze":
            continue
        p.add_argument("--provider", choices=["api", "replay"], default="api")
        p.add_argument("--model", help="模型名称；API 模式也可设置 UNITLAB_MODEL")
        p.add_argument("--base-url", help="服务地址；API 模式也可设置 UNITLAB_BASE_URL")
        p.add_argument("--api-key-env", default="UNITLAB_API_KEY", help="保存 API 密钥的环境变量名")
        p.add_argument("--api-json-mode", action="store_true", help="仅在服务支持时启用 JSON response_format")
        p.add_argument("--responses", type=Path, help="离线回放 JSON 文件")
        p.add_argument("--seed", type=int, default=42, help="实验记录标签，不控制 API 或回放的随机性")
        p.add_argument("--model-timeout", type=float, default=120)
        p.add_argument("--backend", choices=["docker", "local"], default="docker",
                       help="默认 Docker；local 只适用于可信源代码与测试，不是安全沙箱")
        p.add_argument("--image", default="unitlab-runner:local")
        p.add_argument("--timeout", type=float, default=30)
        p.add_argument("--memory-mb", type=int, default=512)
        p.add_argument("--max-repairs", type=int, default=3)
        p.add_argument("--max-rounds", type=int, default=3)
        p.add_argument("--max-tests", type=int, default=30)
        p.add_argument("--min-gain", type=float, default=1.0)
        p.add_argument("--target-coverage", type=float, default=95)
        p.add_argument("--input-price", type=float, default=0, help="每百万输入 token 价格")
        p.add_argument("--output-price", type=float, default=0, help="每百万输出 token 价格")
        if name == "generate":
            p.add_argument("--mode", choices=["once", "repair", "coverage"], default="coverage")
        else:
            p.add_argument("--repeats", type=int, default=3)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        requirements = args.requirements.read_text(encoding="utf-8") if args.requirements else ""
        existing = args.existing_tests.read_text(encoding="utf-8") if args.existing_tests else ""
        if args.command == "analyze":
            context = analyze(args.source, args.function, requirements, existing, args.context_budget)
            args.output.mkdir(parents=True, exist_ok=True)
            if (args.output / "context.json").exists():
                raise ValueError("context.json 已存在，请指定新的输出目录")
            write_json(args.output / "context.json", context)
            print(f"已分析 {args.function}：{args.output / 'context.json'}")
            return 0
        if args.timeout <= 0 or args.model_timeout <= 0 or args.memory_mb < 128:
            raise ValueError("超时必须为正数，内存限制至少为 128 MB")
        if args.provider == "replay" and not args.responses:
            raise ValueError("replay 模式需要 --responses")
        api_model = None
        if args.provider == "api":
            api_model = APIModel(args.model or os.environ.get("UNITLAB_MODEL"),
                                 args.base_url or os.environ.get("UNITLAB_BASE_URL"),
                                 args.model_timeout, args.api_key_env, args.api_json_mode)
        runner = Runner(args.backend, args.timeout, args.memory_mb, args.image)
        if args.backend == "local":
            print("本地模式：临时目录与子进程隔离，不是安全沙箱；Windows 下内存限制仅 Docker 生效。", file=sys.stderr)

        def execute(mode, destination):
            model = api_model if args.provider == "api" else ReplayModel(args.responses)
            config = Config(mode, args.max_repairs, args.max_rounds, args.max_tests, args.min_gain,
                            args.target_coverage, args.context_budget, args.input_price, args.output_price)
            return run_pipeline(args.source, args.function, destination, model, runner, config, requirements, existing)

        if args.command == "generate":
            report = execute(args.mode, args.output)
            print(f"完成：{report['passed']}/{report['test_count']} 通过，{report['pending_review']} 待审核；报告：{args.output / 'report.md'}")
            return 2 if report["stop_reason"] in {"generation_error", "execution_error", "timeout", "repeated_response"} else (1 if report["problems"] else 0)
        if args.repeats < 1:
            raise ValueError("重复次数必须至少为 1")
        if args.output.exists() and any(args.output.iterdir()):
            raise ValueError("实验输出目录非空，请指定新目录")
        args.output.mkdir(parents=True, exist_ok=True)
        rows = []
        for repeat in range(args.repeats):
            for mode in ("once", "repair", "coverage"):
                report = execute(mode, args.output / f"{mode}-{repeat + 1}")
                rows.append({"mode": mode, "repeat": repeat + 1, "seed": args.seed + repeat,
                             **{k: report[k] for k in ("test_count", "pass_rate", "executable_rate", "pending_review", "repair_rounds", "model_calls", "seconds", "estimated_cost", "stop_reason")},
                             "line_percent": report["eligible_coverage"]["line_percent"],
                             "branch_percent": report["eligible_coverage"]["branch_percent"]})
                write_json(args.output / "experiment.json", rows)
                print(f"{mode} / {repeat + 1}：{report['stop_reason']}", flush=True)
        with (args.output / "experiment.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        provenance = ("回放仅验证流程，不代表真实模型效果。" if args.provider == "replay"
                      else "真实 API 实验；seed 仅为记录标签，未传给服务端。")
        summary = ["# 消融实验", "", f"数据来源：{args.provider}；重复次数：{args.repeats}。{provenance}", "",
                   "| 方案 | 平均通过率 | 行覆盖率（均值±标准差） | 分支覆盖率（均值±标准差） | 平均调用次数 |", "|---|---|---|---|---|"]
        for mode in ("once", "repair", "coverage"):
            group = [r for r in rows if r["mode"] == mode]
            def avg(key):
                return statistics.mean(r[key] for r in group)
            def spread(key):
                return statistics.stdev(r[key] for r in group) if len(group) > 1 else 0
            summary.append(f"| {mode} | {avg('pass_rate'):.1%} | {avg('line_percent'):.1f}±{spread('line_percent'):.1f}% | {avg('branch_percent'):.1f}±{spread('branch_percent'):.1f}% | {avg('model_calls'):.1f} |")
        (args.output / "experiment.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
        print(f"实验结果：{args.output / 'experiment.md'}")
        return 2 if any(r["stop_reason"] in {"generation_error", "execution_error", "timeout"} for r in rows) else 0
    except (OSError, ValueError, SyntaxError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
