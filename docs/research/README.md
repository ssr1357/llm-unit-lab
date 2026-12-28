# UnitLab 的测试生成与反馈机制

UnitLab 为 Python 同步顶层函数生成 pytest 测试。工具先检查测试能否执行，再根据失败原因决定是否修复。覆盖率决定还要探索哪些分支，函数文档、需求或已有测试则提供判断结果的依据。

本文对应 [llm-unit-lab 的 d93e83b 版本](https://github.com/ssr1357/llm-unit-lab/tree/d93e83b019ee8ae2ec336dfa02ff54305ddb519a)。安装与命令参数见 [仓库说明](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/README.md)。

| 想查的问题 | 材料 |
| --- | --- |
| 哪些错误可以自动修复，覆盖率怎样影响下一轮？ | 下文的流程、分类规则与 `clamp` 回放 |
| 这些设计与已有方法有什么联系？ | [相关工作](RELATED_WORK.md) · [25 篇论文的来源、方法和结果](literature/papers.csv) |
| 指明分支目标能否帮助模型生成测试？ | [TestEval 表 3 的 17 组配对数据](literature/testeval.csv) |
| 测试覆盖了每个分支，为什么还会漏检？ | [离线对照、数据和复现方法](experiments/README.md) |

## 1. 一条测试是怎样生成的

以 [`clamp(value, lower, upper)`](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/examples/subjects.py#L4-L14) 为例。输入为 `(-1, 0, 10)` 时，条件 `value < lower` 成立。文档要求此时返回下界，所以预期结果是 0。下列记录来自 [内置回放](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/examples/replay_clamp.json)，`target` 是执行器为被测函数设置的别名。

```json
{
  "name": "test_below",
  "code": "def test_below():\n    assert target(-1, 0, 10) == 0",
  "scenario": "小于下界",
  "evidence": {
    "source": "docstring",
    "quote": "Return lower if value < lower"
  }
}
```

1. **提取上下文。** [静态分析器](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/analysis.py#L9-L66) 解析抽象语法树，提取目标函数的签名、源码、函数文档、分支条件和同文件依赖。用户可以补充需求与已有测试文本。这里不导入目标模块，也不运行已有测试。
2. **生成候选。** [提示与解码逻辑](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/model.py#L79-L100) 要求模型输出包含非空 `tests` 数组的 JSON。每个用例说明场景和预期结果的出处。API 生成与固定回放进入同一套后续检查。
3. **检查结构。** [校验器](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/review.py#L5-L33) 要求每条记录只定义一个同名、无参数、无装饰器的测试函数，代码中须包含 `target` 调用和 `assert` 或 `pytest.raises` 检查。静态结构检查无法保证断言会执行，也无法判断预期值是否正确。
4. **执行与记录。** 工具把源码快照和候选测试放入临时目录，由 [执行器](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/runner.py#L57-L95) 启动子进程或 Docker 容器。[工作进程](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/worker.py) 收集 pytest 的执行阶段、异常类型、回溯及 coverage.py 的行与分支数据。

## 2. 生成、修复与补测如何衔接

下图展示 `coverage` 模式。图中“复核”表示保留原用例和失败原因供人检查，工具可以继续处理其他用例。

```mermaid
flowchart TD
    A["提取源码、分支条件和行为依据"] --> B["模型生成测试或读取回放"]
    B --> C{"回复和测试结构有效？"}
    C -->|否| D{"允许修复且有剩余次数？"}
    D -->|是| E["反馈校验错误和上次回复"]
    E --> B
    D -->|否| Z["写入报告和停止原因"]
    C -->|是| F["执行全部测试并分类失败"]
    F -->|超时或执行环境故障| Z
    F -->|执行完成| G{"有可修复的测试且仍有次数？"}
    G -->|是| H["反馈出错用例及异常，按原名替换"]
    H --> B
    G -->|否| I["记录待复核项，筛选已通过且引文可定位的测试"]
    I --> J["单独重跑筛选出的测试，计算覆盖率"]
    J --> K{"仍需且允许补测？"}
    K -->|是| L["反馈缺失行、分支和条件，仅追加新测试"]
    L --> B
    K -->|否| Z
```

[主循环](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/pipeline.py#L65-L149) 的三种模式共享首轮提示、结构检查和执行逻辑。

| 模式 | 模型能否看到报错并修正 | 能否根据覆盖缺口追加用例 |
| --- | --- | --- |
| `once` | 否 | 否 |
| `repair` | 可以，限校验和测试构造错误 | 否 |
| `coverage` | 同 `repair` | 可以，已有名称不能覆盖 |

回复校验失败时，只有拿到回复正文才可能请求模型修复。运行时修复则要求新回复的名称集合与指定出错集合完全一致。两类修复共享默认 **3 轮**预算。多轮补测不会重置这个计数。

## 3. 同一种报错为什么有不同处理方式

例如 `TypeError`。如果测试构造参数时就出错，模型可能有机会修复。如果回溯已进入 `subject.py`，需要核对输入是否合法、实现是否满足需求。[异常分类](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/runner.py#L20-L37) 按以下顺序处理每个失败事件，命中一项即停止分类。

```mermaid
flowchart TD
    A{"AssertionError 或 pytest 的 Failed？"} -->|是| B["保留原断言，核对预期与实际行为"]
    A -->|否| C{"异常回溯含被测文件？"}
    C -->|是| D["记录疑似缺陷，核查输入与实现"]
    C -->|否| E{"失败发生在测试收集阶段？"}
    E -->|是| F["记录收集错误，不再补测"]
    E -->|否| G{"属于指定的测试构造异常？"}
    G -->|否| H["保留运行错误，交给人排查"]
    G -->|是| I{"同名用例还有其他失败类型？"}
    I -->|是| J["从自动替换集合中移除"]
    I -->|否| K["列为可修复候选，受模式和剩余次数限制"]
```

| 报告中的类别 | 典型情况 | 处理依据 |
| --- | --- | --- |
| `assertion_review` | 返回值与预期不符，或 `pytest.raises` 没有等到预期异常 | 改写期望值可能掩盖实现缺陷 |
| `potential_defect` | 其他异常的回溯经过被测文件 | 仍可能是调用者违反了前置条件 |
| `collection_error` | pytest 收集测试时导入失败 | 调查模块和环境，阻止后续补测 |
| `test_construction` | 测试侧的 `NameError`、`TypeError`、`AttributeError`、`ImportError`、`ModuleNotFoundError`、`SyntaxError` | 仅这类失败可以进入运行期自动替换集合 |
| `runtime_review` | 其余运行期失败 | 保留原始异常供人工定位 |

[替换限制](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/pipeline.py#L113-L121) 按用例名生效。若同一名称还出现其他类别的失败，模型无权替换该用例。报告中的“疑似缺陷”和“待审核”都需要结合规格判断。

## 4. 覆盖率如何决定下一轮输入

**全量覆盖** `raw_coverage` 记录全部测试走到的位置，包括随后才失败的测试。**子集覆盖** `eligible_coverage` 只统计全量执行中通过、且引文能在指定材料中找到的测试。工具将这些测试一起单独重跑，避免把失败测试走过的分支当作已有通过用例验证过的分支。

[引文检查](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/review.py#L36-L46) 接受 `docstring`、`requirements` 和 `existing_tests` 三种来源。去掉首尾空白后，引文长度至少为 4，原引文须逐字出现在对应文本中。标记 `evidence_linked` 表示引用可定位。若缺少依据、测试失败或独立复跑未通过，结果会进入 `pending_review`。

下表来自 [三种模式各一次的本地固定回放](experiments/data/feedback.csv)。每次均从同一条响应开始，pytest 与 coverage.py 实际运行。表中数字为各模式最后一次全量执行与相应子集复跑的结果。

| 模式 | 读取回复数 | 通过数 / 用例数 | 全量行 | 全量分支 | 子集行 | 子集分支 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `once` | 1 | 0/1 | 5/8 | 3/6 | 无可复跑用例 | 无可复跑用例 |
| `repair` | 2 | 1/1 | 5/8 | 3/6 | 5/8 | 3/6 |
| `coverage` | 3 | 5/5 | 8/8 | 6/6 | 8/8 | 6/6 |

第一条测试写的是 `assert target(5, 0, 10) == expected_value`。Python 先调用函数，再读取未定义的 `expected_value`，因此测试虽失败，已走过 3 个分支。第二条回复把右侧改成 5，沿用原测试名。第三条回复增加低于下界、高于上界、非法区间、上下界相等四个场景。前三个分别命中新分支，最后一个补充边界输入。

[覆盖计算](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/runner.py#L40-L54) 只统计目标函数范围内的可执行行，以及起点位于这个范围内的分支跳转。没有可复跑用例或复跑退出码非零时，子集覆盖标成不可用，决策值按 0% 处理。函数本身没有分支时，报告内部可能给出 100%，跨函数汇总应标为不适用。

[补测决策](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/pipeline.py#L123-L149) 使用子集覆盖。默认行覆盖率和分支覆盖率都达到 95% 即停止。一次补测后，两项覆盖率的平均值若比上次提高不到 1 个百分点，也会停止。另有补测 3 轮、累计 30 条测试的默认上限。收集错误会阻止继续补测。重复回复、生成失败、超时和执行环境故障也会提前结束流程，具体原因见 `report.json` 的 `stop_reason`。

## 5. 哪些结论有数据支持

- [仓库的真实模型汇总](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/docs/results-summary.csv) 包含 4 个函数、36 条测试，其中 33 条通过。另 3 条失败来自同一个预置的绝对值缺陷。四次运行各调用一次模型，均未触发修复或补测，因而无法估计反馈的平均收益。具体环境见 [原报告](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/docs/RESULTS.md)。
- 上述固定回放验证了错误分类、替换与新增的控制流程。回放响应预先选定，重复读取相同响应不会产生独立的模型样本。
- [固定输入的断言对照](experiments/README.md) 显示，原函数上两组测试的分支覆盖率均为 100%，但对六个手工变体的检出数分别为 3 和 6。另一组对照显示，错误的预期值也可能通过引文检查。两项结果说明了覆盖率和引文匹配各自能验证到哪一步。
