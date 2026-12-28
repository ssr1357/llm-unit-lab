# UnitLab：基于大语言模型的自动化单元测试工具

面向 Python 同步顶层函数的命令行工具。通过云端 API 生成 pytest 测试，执行后分类处理错误，检查断言依据，并利用覆盖率反馈补充测试。

**模型接入仅保留云端 API（默认）与离线回放，无需下载本地模型。** 测试执行默认采用 Docker；`--backend local` 是可信代码的本地执行模式，与模型推理无关。

- [测试生成与反馈机制](docs/research/README.md) · [相关工作](docs/research/RELATED_WORK.md) · [离线对照与复现](docs/research/experiments/README.md)
- [现有结果汇总与分析](docs/RESULTS.md)
- [保留的原始结果索引](runs/README.md)
- [API 配置模板](api-config.example.ps1)

## 1. 功能和范围

| 模块 | 实现 |
|---|---|
| 静态分析 | AST 提取签名、类型注解、docstring、分支条件、变量及同文件依赖闭包，不导入源码 |
| 生成 | Chat Completions 兼容 API，输出测试代码、场景和行为依据 |
| 执行 | pytest 结构化结果，coverage 行/分支覆盖率，超时终止 |
| 修复 | 最多 3 轮，只修复格式、结构和明确的测试侧构造错误 |
| 审核 | 引用原文匹配；失败断言和无依据测试标记待审核 |
| 补充 | 根据未覆盖位置新增测试，限制轮数、数量和最低增益 |
| 实验 | 单次生成、增加修复、增加覆盖补充三组比较，输出 JSON/CSV/Markdown |

适用于依赖较少、行为说明明确的同步顶层函数，涵盖基础类型、分支、循环与异常。不支持异步函数、类方法选择、完整项目复制、跨文件本地依赖、自定义 fixture 或复杂外部服务 Mock。未实现变异测试及断言语义自动证明。

## 2. 安装与检查

需要 Python 3.11+。使用同一个 Python 环境安装和运行，避免混用 Miniconda 与系统解释器。

```powershell
python --version
python -m pip install -e .
python -m unitlab --help
python -m pytest
```

如需避免影响 Conda 基础环境，可先建立虚拟环境：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pytest
```

后续将 `python` 替换为该环境解释器即可。已有 pytest 8.x 和 coverage 7.x 时，可以在根目录直接运行 `python -m unitlab`。安装本项目后也提供 `unitlab` 命令。依赖见 [pyproject.toml](pyproject.toml)。

项目自身测试使用固定回放与本地模拟 HTTP 服务，不调用真实模型、不消耗 API 额度。

## 3. 配置云端模型

已实测并行智算云的 `DeepSeek-V4.1-Flash-1214`。也可使用其他兼容接口，模型名称、地址、权限和价格以供应商控制台为准。[平台接入文档](https://ai.paratera.com/document/llm/api/assistance/CherryStudio)。

首次配置时复制模板；**如果本地配置已存在，直接编辑，勿覆盖密钥**：

```powershell
# 仅在 api-config.local.ps1 不存在时执行
Copy-Item api-config.example.ps1 api-config.local.ps1
```

在本地配置文件中填写：

```powershell
$env:UNITLAB_BASE_URL = "https://llmapi.paratera.com/v1"
$env:UNITLAB_MODEL = "DeepSeek-V4.1-Flash-1214"
$env:UNITLAB_API_KEY = "填写你自己的密钥"
```

每个新的 PowerShell 窗口加载一次：

```powershell
. .\api-config.local.ps1
```

- `--model`、`--base-url` 优先于环境变量。密钥只从环境变量读取，默认 `UNITLAB_API_KEY`，可用 `--api-key-env` 指定其他变量名。
- 基础地址自动追加 `/chat/completions`，也支持完整接口地址；不自动添加 `/v1`。远程地址必须使用 HTTPS，不接受 URL 内的凭据、查询参数或片段。
- 本地配置已被 Git 忽略。不要将密钥填入公开模板，程序不自动加载 `.env`。
- API 默认不传 temperature、seed 或 response_format。服务支持 JSON 模式时，可加 `--api-json-mode`。
- 源码上下文和需求会发送到配置的服务；提示词和响应保存于本地结果。费用以平台账单为准，报告费用为零不等于免费。

## 4. 准备 Docker 镜像

启动 Docker Desktop，使用 Linux 容器模式，等待引擎就绪：

```powershell
docker info
docker build -f Dockerfile.runner -t unitlab-runner:local .
docker run --rm unitlab-runner:local python -c "import pytest, coverage; print('runner ready')"
```

看到 `runner ready` 即准备完成。镜像只有 Python 和测试依赖，不含模型；首次构建需联网，后续通常无需重建。镜像存储位置由 Docker 配置决定，不一定在项目盘。

执行容器禁用网络、根文件系统只读，限制内存、CPU 和进程数，删除 capabilities，仅挂载临时目录；超时后尝试移除容器。AST 检查不是安全沙箱。

`--backend local` 仅用于可信源码与回放。它采用临时目录和独立子进程，关闭 pytest 第三方插件自动加载，精简环境变量。POSIX 下有内存、CPU、文件大小与描述符限制；Windows 本地模式没有硬内存限制，只有墙钟超时与进程终止机制。

## 5. 运行步骤

在项目根目录运行。**输出目录必须不存在或为空**；重复运行请换编号，不覆盖历史证据。

### 5.1 离线验证完整流程

```powershell
python -m unitlab generate examples/subjects.py --function clamp --provider replay --responses examples/replay_clamp.json --backend local --output runs/replay-demo-01
```

固定响应依次演示测试侧错误、修复和覆盖补充。pytest/coverage 实际执行，预期 5 个通过且行/分支覆盖率 100%。回放证明流程可运行，不代表真实模型效果。

### 5.2 真实测试生成

```powershell
. .\api-config.local.ps1
python -m unitlab generate examples/subjects.py --function clamp --provider api --backend docker --model-timeout 600 --output runs/clamp-api-02
```

`api` 和 `docker` 已是默认值。模型请求超时由 `--model-timeout` 控制，测试执行超时由 `--timeout` 控制。真实生成数量和覆盖率不保证与历史结果相同。

### 5.3 预置缺陷验证

```powershell
python -m unitlab generate examples/subjects.py --function buggy_absolute --mode repair --model-timeout 600 --output runs/bug-api-02
```

函数要求返回非负绝对值，实现却直接返回输入。若模型生成负数测试，正确断言应失败并被保留，此时退出码 1 是发现问题的正常表现。

### 5.4 字符串与集合验证

```powershell
python -m unitlab generate examples/subjects.py --function normalize_name --model-timeout 600 --output runs/name-api-02
python -m unitlab generate examples/subjects.py --function unique_even --model-timeout 600 --output runs/even-api-02
```

分别检查大小写、空白处理和异常；偶数筛选、去重、顺序、空列表、零及负数。

### 5.5 测试自己的函数

```powershell
python -m unitlab analyze your_module.py --function your_function --output runs/your-context-01
python -m unitlab generate your_module.py --function your_function --requirements requirements.md --model-timeout 600 --output runs/your-api-01
```

将占位路径和函数名替换为实际值。`--requirements` 是可选 UTF-8 需求文件；`--existing-tests` 可传已有测试作为依据，但不会自动执行参考测试。需要额外 Python 依赖时，自行扩展 Docker 镜像。

### 5.6 消融实验

```powershell
python -m unitlab experiment examples/subjects.py --function unique_even --model-timeout 600 --repeats 3 --output runs/even-ablation-api-01
```

比较 `once`、`repair`、`coverage` 三种模式，每组 3 次。输出 `experiment.json`、`experiment.csv`、`experiment.md` 和每次完整产物。回放每组从响应起点开始；API 每次请求独立发送上下文及反馈。`--seed` 仅作为实验记录标签，不传给 API，不保证生成可复现。

真实实验会产生多次调用。简单函数可能三组都首次达到 100%，需要复杂且需求明确的任务集才能评估反馈收益。

## 6. 流程与质量控制

```mermaid
flowchart TD
    A[源码、目标函数、行为依据] --> B[AST 上下文]
    B --> C[API 或回放生成]
    C --> D[格式与测试结构检查]
    D --> E[执行 pytest]
    D -->|格式错误| R[有限轮修复]
    E -->|明确测试侧错误| R
    R --> D
    E -->|断言失败或源码异常| H[保留并标记审核]
    E --> F[有依据且通过的子集独立复核]
    F --> G[行与分支覆盖率]
    G -->|未达标且有预算| S[定向新增测试]
    S --> D
    G -->|停止条件| O[报告与记录]
    H --> O
```

用例包含 `name`、`code`、`scenario`、`evidence`。依据必须引用 docstring、需求或已有测试，不能仅以实现或类型注解证明预期。

`evidence_linked` 仅表示原文可定位，不证明语义正确。无依据和失败测试标记 `pending_review`。异常类型与 traceback 用于保守分类，无法自动准确判断所有输入是否合法或缺陷归属。断言失败不自动改写；运行时修复只替换指定错误测试；覆盖补充只能新增测试。

停止条件包括覆盖达标、低增益、重复响应、轮数/数量上限、超时、生成或基础设施错误，写入 `stop_reason`。

## 7. 参数参考

| 参数 | 默认 | 含义 |
|---|---|---|
| `--provider` | `api` | `api` / `replay` |
| `--model` / `--base-url` | 环境变量 | 模型 ID 与服务地址 |
| `--api-key-env` | `UNITLAB_API_KEY` | 密钥环境变量名 |
| `--api-json-mode` | 关闭 | 可选 JSON response_format |
| `--responses` | 无 | 回放模式必填响应文件 |
| `--mode` | `coverage` | generate 支持 once/repair/coverage |
| `--max-repairs` | 3 | 全任务修复预算，0–3 |
| `--max-rounds` | 3 | 额外覆盖补充轮数 |
| `--max-tests` | 30 | 累计测试函数上限 |
| `--target-coverage` | 95 | 行/分支均达到该百分比后停止 |
| `--min-gain` | 1 | 行/分支覆盖率均值最低增益，单位百分点 |
| `--context-budget` | 12000 | UTF-8 字节保守预算，不是精确 token 数 |
| `--model-timeout` | 120 | 单次模型请求超时秒数 |
| `--timeout` | 30 | 单次测试执行超时秒数 |
| `--backend` | `docker` | Docker / 可信代码的 local 模式 |
| `--memory-mb` | 512 | Docker / POSIX 内存限制 |
| `--image` | `unitlab-runner:local` | 执行镜像 |
| `--input-price` / `--output-price` | 0 | 每百万 token 单价，同一货币单位 |
| `--repeats` | 3 | experiment 每组重复次数 |
| `--seed` | 42 | 实验记录标签，不控制模型随机性 |
| `--output` | runs 下按命令命名 | 必须为空或不存在 |

上下文超限优先删除辅助依赖并记录数量，核心内容仍超限则报错。用例限定为无参数、无装饰器、无导入的单测试函数，可用全局对象为 `target`、`pytest`、`math`、`datetime`。

## 8. 报告与指标

| 产物 | 内容 |
|---|---|
| `subject.py` / `context.json` | 源码快照、哈希、上下文和依据 |
| `test_generated.py` / `tests.json` | 全部保留用例、场景和引用 |
| `test_evidence_linked.py` | 有依据且通过的子集，仍需语义审核 |
| `generation.json` | 提示词、响应、格式错误和 token 用量 |
| `history.json` | 每轮执行与问题分类 |
| `execution-*` / `eligible-*` | 全量与筛选测试的执行事件、原始覆盖率 |
| `report.json` / `report.md` | 结构化指标与中文报告 |

可执行率为正常通过或到达断言失败检查的测试数除以生成数；跳过和运行错误不计入。通过率为通过数除以生成数，正确测试发现缺陷也会降低通过率。

全量测试与有依据且通过的子集分别测覆盖率，只统计目标函数行范围，不是路径覆盖或 MC/DC。无分支函数内部约定显示 100%，分析时应注明“不适用，0 个分支”。100% 覆盖不证明程序正确。

费用按用户单价和接口用量估算；未返回用量时记零。`environment` 是控制进程环境，Docker 内版本以镜像定义为准。

退出码 0：停止且最终没有执行失败；1：仍有测试失败；2：配置、生成、基础设施、超时等错误。待审核但通过的用例可能仍返回 0，须阅读报告。

## 9. 故障排查

| 问题 | 处理 |
|---|---|
| 输出目录非空 | 更换编号，保留历史结果 |
| API 401/403 | 检查同平台密钥、权限和地址 |
| API 404 | 检查模型 ID 与接口路径，展示名未必等于 ID |
| API 429 | 检查额度或限流，稍后重试；当前不自动重试 |
| API 超时 | 检查网络/代理，可增加 model-timeout |
| generation_error | 查看 generation.json 的响应与结构校验错误 |
| execution_error | 查看 execution-*/execution.json；确认 Docker 和镜像可用 |
| Docker 的 127.0.0.1:7890 拒绝连接 | 启动代理或纠正 Docker Desktop 代理设置，再试 docker pull python:3.11-slim |
| pip ProxyError | 修正代理；仅当构建和运行依赖已齐备时可用 python -m pip install --no-build-isolation --no-deps -e . |
| Conda 环境冲突 | 优先使用独立虚拟环境 |
| PowerShell 配置脚本无法执行 | 可在终端逐条设置三个环境变量，不必改变全局执行策略 |

## 10. 项目结构与当前验证

```text
unitlab/                  分析、模型接口、审核、执行、迭代、CLI
tests/                    自动化回归测试
examples/                 示例函数与回放响应
docs/research/            方法、相关工作、离线对照及复现数据
docs/RESULTS.md            结果分析和证据索引
docs/results-summary.csv  真实运行指标汇总
runs/                     保留的原始实验结果
Dockerfile.runner         测试执行镜像
api-config.example.ps1    无真实密钥的模板
api-config.local.ps1      用户配置（Git 忽略）
```

截至 2026-12-25，4 个函数已完成真实 API + Docker 验证：三个正常函数全部通过；预置缺陷函数的 3 条负数断言暴露同一个缺陷并被保留。真实任务均未触发修复/补充，不能据此证明反馈收益。另保留三组各 3 次的回放实验以验证流程，详见 [结果分析](docs/RESULTS.md)。
