# 自动生成单元测试的相关工作

[实现流程](README.md) · [文献数据](literature/papers.csv) · [离线对照](experiments/README.md)

UnitLab 把已有研究中的两类反馈用在同一个函数级任务中。报错能帮助修正无法执行的测试，覆盖缺口能帮助选择下一批输入。两种反馈都无法单独判断一个预期值是否正确。因此，UnitLab 限制自动修复的范围，保留失败断言，并记录每条测试引用的行为依据。

本文选取 2014 至 2026 年的 25 篇研究，按方法与 UnitLab 的联系归类。它们涉及的语言、测试粒度、基线和统计单位不同，适合比较设计取舍。本文未按统一检索式做系统综述，也未在同一数据集上重新运行这些工具。IntUT 依据会议摘要整理，TestForge 采用标明版本的预印本。

## 1. 先设计场景，还是先写代码？

以 `clamp(5, 10, 0)` 为例。识别到“下界大于上界”只能确定一个输入条件。要写出正确的测试，还必须从函数说明中得知此时应抛出 `ValueError`。

| 方法 | 生成前提供什么 | 对这类任务的启发 |
| --- | --- | --- |
| IntUT [R01](https://conf.researchr.org/details/icse-2025/icse-2025-research-track/242/Test-Intention-Guided-LLM-based-Unit-Test-Generation)、KTester [R02](https://mingwei-liu.github.io/assets/pdf/ICSE26KTester.pdf#page=4) | 明确输入、模拟行为和预期，或先结合项目知识设计场景 | 可以在写测试之前检查场景列表是否遗漏非法输入 |
| HITS [R03](https://ligechina.github.io/My%20Papers/2024%20-%20ASE%20-%20SlicePromptTest4J-%20High-coverage%20Test%20Generation%20using%20LLM%20via%20Method%20Slicing.pdf#page=4)、SymPrompt [R04](https://arxiv.org/pdf/2402.00097#page=7) | 拆分复杂方法或提取近似路径条件 | 对嵌套分支，需要同时考虑前置条件和当前条件 |
| exLong [R05](https://users.ece.utexas.edu/~gligoric/papers/ZhangETAL25exLong.pdf#page=3) | 抽取通向异常语句的调用轨迹与触发条件 | 异常可能是预期行为，应明确异常类别和触发方式 |

UnitLab 在同一次回复中获取场景、代码和依据。它提供目标函数的条件和同文件依赖，尚未把场景设计作为独立阶段。上例可以写成 `with pytest.raises(ValueError): target(5, 10, 0)`。如果函数按约定抛出异常，测试通过。若没有抛出预期异常，pytest 会报告失败。

## 2. 同一条失败测试，应该修复、丢弃还是保留？

ChatTester [R06](https://mingwei-liu.github.io/assets/pdf/FSE24_chatTester_cameraReady.pdf#page=13) 和 ChatUniTest [R08](https://arxiv.org/pdf/2305.04764#page=2) 用编译或验证诊断修复测试。ChatTester 在另一组 100 个目标方法上，对基础提示和完整流程分别重复三次，平均编译通过率为 39.0% 和 73.3%。完整流程还改变了意图提示，不能把全部差值归因于报错修复。

当执行结果与预期不一致时，关键在于开发者是否信任当前实现。

| 方法 | 如何处理失败 | 适用条件与代价 |
| --- | --- | --- |
| TestPilot [R07](https://arxiv.org/pdf/2302.06527#page=7) | 允许根据失败信息再试一次。图 4 中重试把预期长度从 6 改成 5 | 若实现符合规格，可纠正错误预期。若实现有错，仍需外部判据 |
| TestGen-LLM [R09](https://arxiv.org/pdf/2402.09171#page=2) | 在已有测试类中筛选可构建、反复通过且增加覆盖的候选 | 目标是推荐可以合入的新增回归测试，失败候选会被排除 |
| TestForge [R10](https://arxiv.org/pdf/2503.14713v1#page=7) | 让代理读取执行与覆盖结果，迭代编辑测试文件 | 允许更多执行、编辑和模型调用，同时增加了资源预算 |
| MuTAP [R14](https://arxiv.org/pdf/2308.16557#page=5) | 用参考程序的输出校正预期，再寻找现有测试漏掉的变异体 | 校正步骤依赖可信的参考程序 |
| UnitLab | 自动替换仅限测试构造错误。失败断言交给人核查 | 保留暴露缺陷的线索，也增加了判断误报的工作 |

例如 `buggy_absolute(-3)` 实际返回 −3。若根据实际结果把正确预期 3 改为 −3，测试会通过，程序缺陷仍然存在。[固定引文对照](experiments/README.md) 单独验证了这种情况。

## 3. 覆盖缺口怎样变成下一条测试？

Pynguin [R11](https://arxiv.org/pdf/2111.05003#page=32) 搜索 Python 的调用方式与实参。CodaMOSA [R12](https://www.microsoft.com/en-us/research/uploads/prod/2023/03/codamosa_icse23.pdf#page=6) 在搜索停滞时引入模型，优先探索覆盖不足的函数。CoverUp [R13](https://arxiv.org/pdf/2403.16218#page=4) 则直接将遗漏的行和分支交给模型，依据执行结果继续补写。UnitLab 和 CoverUp 使用相似的反馈信号，区别在于 UnitLab 还用引文可定位且已通过的子集复跑，按子集覆盖率决定是否继续补测。

已到达一条分支，并不说明用例会发现这条分支中的错误。MuTAP [R14](https://arxiv.org/pdf/2308.16557#page=5) 通过修改程序来寻找测试未察觉的行为变化。UnitLab 当前没有将变异体反馈给模型。[六个手工变体](experiments/data/mutants.csv) 仅用于说明这个区别。

### 指明目标分支的效果是否一致？

TestEval [R15](https://aclanthology.org/2025.findings-naacl.197.pdf#page=7) 从 210 个 Python 程序中选取 983 个目标分支。[表 3](https://aclanthology.org/2025.findings-naacl.197.pdf#page=7) 对同一模型分别报告不提示目标和提示目标时的总体命中率。下表列出四个例子，完整的两列总计值及差值见 [17 组配对数据](literature/testeval.csv)。

| 模型 | 无指定目标 | 指定目标分支 | 差值（百分点） |
| --- | ---: | ---: | ---: |
| GPT-4o | 68.26% | 80.87% | +12.61 |
| GPT-4 | 64.90% | 78.23% | +13.33 |
| Llama3 8B | 58.70% | 58.39% | −0.31 |
| CodeLlama 7B | 55.14% | 50.97% | −4.17 |

按表中的总计列逐行相减，17 个模型配置中有 12 个差值为正，5 个为负。该计数只描述方向，未检验统计显著性。论文统计的是指定目标是否命中，UnitLab 统计目标函数中实际覆盖的分支占比。两项指标分母不同。评估补测时，可以额外记录本轮新增用例命中了多少上一轮指定的缺失分支。

## 4. 断言能否独立于错误实现？

测试判据是判断特定输入下程序行为是否正确的依据 [R16](https://ieeexplore.ieee.org/document/6963470)。TOGA [R17](https://arxiv.org/pdf/2109.09262#page=5) 在已有初始化和调用代码上选择异常预期或返回值断言。TEval+ [R18](https://arxiv.org/pdf/2305.17047#page=5) 复核这类评估时发现，调用代码来自修复版还是缺陷版，会改变能发现的缺陷数。Zhao 等 [R19](https://arxiv.org/pdf/2607.22883#page=12) 还研究了有缺陷的源码如何误导模型，使新生成的断言也接受错误行为。

这带来两个不同的审核问题。

1. **原文能否找到？** UnitLab 可以在用户需求、文档或已有测试中查找原文，并留下来源。
2. **引文能否推出这个预期值？** 需要结合输入条件和规格判断。错误断言也能引用真实文档，因此引文匹配率不能解释成断言正确率。

评估还要明确测试生成时能看到哪个版本的程序。Zhao 等 [R20](https://arxiv.org/abs/2607.22880) 区分了可信实现上的回归任务与带缺陷实现上的找错任务。Inozemtseva 和 Holmes [R21](https://cs.uwaterloo.ca/~rtholmes/papers/icse_2014_inozemtseva.pdf#page=10) 控制测试规模后，观察到覆盖率与有效性的关联有限。Just 等 [R22](https://homes.cs.washington.edu/~rjust/publ/mutants_real_faults_fse_2014.pdf#page=1) 报告了变异检出与真实缺陷检出之间的统计关联。实际报告应分列覆盖率、变异检出数、确认后的独立缺陷数和待审核成本。

## 5. 怎样区分覆盖反馈与多次调用的作用？

不同研究给出了三个容易混淆的对照条件。

- **分母。** TestGenEval [R23](https://proceedings.iclr.cc/paper_files/paper/2025/file/26ded5c8ee8ec1bc4caced4e1c9b1584-Paper-Conference.pdf#page=5) 在 1,210 对源码与测试文件上评估整套生成。其 [附录表 6](https://proceedings.iclr.cc/paper_files/paper/2025/file/26ded5c8ee8ec1bc4caced4e1c9b1584-Paper-Conference.pdf#page=26) 中，GPT-4o 的总体行覆盖率为 35.2%，按通过条件统计的 Cov@Pass 为 54.9%。用例筛选方式会改变结果。
- **调用预算。** ULT [R24](https://discovery.ucl.ac.uk/id/eprint/10223971/1/3805043.pdf) 在 3,909 个函数级任务上比较 12 个模型。首次查询和合并前五次查询后，平均分支覆盖率分别为 17.48% 和 30.22%。增加调用次数本身就可能带来收益。
- **基线是否包含修复。** Konstantinou 等 [R25](https://arxiv.org/pdf/2601.09695v2#page=4) 的 Java 复现实验中，LLM-Plain 初次生成后允许最多五轮报错修复，不能把它视为 UnitLab 的 `once`。TestForge [R10](https://arxiv.org/pdf/2503.14713v1#page=7) 同一实验中零样本基线和代理的行覆盖率为 34.8% 和 44.4%。计算差值时应使用该文自己的基线，不能借用 TestGenEval 的 35.2%。

### 可检验的后续设计

下表是拟议方案，尚未执行。仓库的 [`experiment` 命令](https://github.com/ssr1357/llm-unit-lab/blob/d93e83b019ee8ae2ec336dfa02ff54305ddb519a/unitlab/cli.py#L77-L119) 运行 `once`、`repair` 和 `coverage` 三种模式。真实 API 请求各自发出，现有命令不会自动复用同一份模型初稿，也没有 C 组。

| 组 | 干预 | 比较目的 |
| --- | --- | --- |
| A | 保持 UnitLab 的上下文、提示和结构校验，只生成一次 | 记录同一初稿的可执行性与覆盖率 |
| B | 复用 A 的初稿，仅反馈校验和测试侧构造错误 | 对比 A，看多少用例恢复执行 |
| C | 从 B 的结果出发，允许追加测试，但隐藏覆盖缺口 | 测量额外采样带来的收益 |
| D | 从同一份 B 出发，提供未覆盖的行、分支和条件 | 对比 C，估计覆盖信息带来的额外收益 |

对 C 与 D 固定模型版本、输入上下文、已有用例、每轮用例上限和额外请求预算，仅改变覆盖反馈。先按每个函数计算组间差值，再汇总。记录真实调用数、token 和运行时间，披露异常退出和提前停止。应分别统计新增命中的目标分支、待审核断言和经确认的独立缺陷。若使用公开基准，还应报告同步顶层函数、依赖与行为依据的筛选条件，以及筛选前后的样本量。

## 文献索引

题名链接指向出版记录或预印本，每条末尾给出对应章节、表格或摘要。详细的适用范围和与 UnitLab 的逐篇对照见 [papers.csv](literature/papers.csv)。

### 用例设计与上下文

- **R01**　Nan 等，[Test Intention Guided LLM-Based Unit Test Generation](https://doi.org/10.1109/ICSE55347.2025.00243)，ICSE 2025。[ICSE 会议摘要](https://conf.researchr.org/details/icse-2025/icse-2025-research-track/242/Test-Intention-Guided-LLM-based-Unit-Test-Generation)

- **R02**　Li 等，[Knowledge Matters: Injecting Project and Testing Knowledge into LLM-based Unit Test Generation](https://doi.org/10.1145/3744916.3787769)，ICSE 2026。[第 2.1–2.2 节，表 4](https://mingwei-liu.github.io/assets/pdf/ICSE26KTester.pdf#page=4)

- **R03**　Wang 等，[HITS: High-coverage LLM-based Unit Test Generation via Method Slicing](https://doi.org/10.1145/3691620.3695501)，ASE 2024。[第 3.2–3.4 节，表 4–5](https://ligechina.github.io/My%20Papers/2024%20-%20ASE%20-%20SlicePromptTest4J-%20High-coverage%20Test%20Generation%20using%20LLM%20via%20Method%20Slicing.pdf#page=4)

- **R04**　Ryan 等，[Code-Aware Prompting: A Study of Coverage-Guided Test Generation in Regression Setting using LLM](https://doi.org/10.1145/3643769)，FSE 2024。[第 3.1–3.4 节，表 1](https://arxiv.org/pdf/2402.00097#page=7)

- **R05**　Zhang 等，[exLong: Generating Exceptional Behavior Tests with Large Language Models](https://doi.org/10.1109/ICSE55347.2025.00176)，ICSE 2025。[第 III 节，表 III、IX](https://users.ece.utexas.edu/~gligoric/papers/ZhangETAL25exLong.pdf#page=3)

### 执行反馈与修复

- **R06**　Yuan 等，[Evaluating and Improving ChatGPT for Unit Test Generation](https://doi.org/10.1145/3660783)，FSE 2024。[图 7，第 5.1–5.2 节，表 7](https://mingwei-liu.github.io/assets/pdf/FSE24_chatTester_cameraReady.pdf#page=13)

- **R07**　Schäfer 等，[An Empirical Evaluation of Using Large Language Models for Automated Unit Test Generation](https://doi.org/10.1109/TSE.2023.3334955)，IEEE TSE 2024。[第 2.2–2.3 节，图 4，表 2](https://arxiv.org/pdf/2302.06527#page=7)

- **R08**　Chen 等，[ChatUniTest: A Framework for LLM-Based Test Generation](https://doi.org/10.1145/3663529.3663801)，FSE Companion 2024。[第 3.1–3.5 节，表 1](https://arxiv.org/pdf/2305.04764#page=2)

- **R09**　Alshahwan 等，[Automated Unit Test Improvement using Large Language Models at Meta](https://doi.org/10.1145/3663529.3663839)，FSE Companion 2024。[第 2 节、第 3.3 节](https://arxiv.org/pdf/2402.09171#page=2)

- **R10**　Jain 和 Le Goues，[TestForge: Feedback-Driven, Agentic Test Suite Generation](https://arxiv.org/abs/2503.14713v1)，arXiv 预印本 2025。[第 3.1、3.3–3.4、4.2–4.3 节，表 1](https://arxiv.org/pdf/2503.14713v1#page=7)

### 覆盖与补测

- **R11**　Lukasczyk 等，[An empirical study of automated unit test generation for Python](https://doi.org/10.1007/s10664-022-10248-w)，Empirical Software Engineering 2023。[第 4.1.3、4.2.2 节，表 2](https://arxiv.org/pdf/2111.05003#page=32)

- **R12**　Lemieux 等，[CodaMOSA: Escaping Coverage Plateaus in Test Generation with Pre-trained Large Language Models](https://doi.org/10.1109/ICSE48619.2023.00085)，ICSE 2023。[第 V 节，图 3](https://www.microsoft.com/en-us/research/uploads/prod/2023/03/codamosa_icse23.pdf#page=6)

- **R13**　Altmayer Pizzorno 和 Berger，[CoverUp: Effective High Coverage Test Generation for Python](https://doi.org/10.1145/3729398)，FSE 2025。[图 1，第 3 节，图 12](https://arxiv.org/pdf/2403.16218#page=4)

- **R14**　Moradi Dakhel 等，[Effective test generation using pre-trained Large Language Models and mutation testing](https://doi.org/10.1016/j.infsof.2024.107468)，Information and Software Technology 2024。[第 3.2.2、3.3 节，表 2](https://arxiv.org/pdf/2308.16557#page=5)

- **R15**　Wang 等，[TestEval: Benchmarking Large Language Models for Test Case Generation](https://doi.org/10.18653/v1/2025.findings-naacl.197)，Findings of NAACL 2025。[第 2.1–2.2、3.3 节，表 3](https://aclanthology.org/2025.findings-naacl.197.pdf#page=7)

### 断言与缺陷发现

- **R16**　Barr 等，[The Oracle Problem in Software Testing: A Survey](https://doi.org/10.1109/TSE.2014.2372785)，IEEE TSE 2015。[摘要与测试判据分类](https://ieeexplore.ieee.org/document/6963470)

- **R17**　Dinella 等，[TOGA: A Neural Method for Test Oracle Generation](https://doi.org/10.1145/3510003.3510141)，ICSE 2022。[图 3，第 3–4 节，表 3](https://arxiv.org/pdf/2109.09262#page=5)

- **R18**　Liu 等，[Towards More Realistic Evaluation for Neural Test Oracle Generation](https://doi.org/10.1145/3597926.3598080)，ISSTA 2023。[表 1，图 5，第 6.2 节](https://arxiv.org/pdf/2305.17047#page=5)

- **R19**　Zhao 等，[Evaluating and Mitigating the Misguidance Effect of Buggy Code in LLM-Generated Unit Tests](https://doi.org/10.1145/3832204)，ISSTA 2026。[表 4、表 6](https://arxiv.org/pdf/2607.22883#page=12)

- **R20**　Zhao 等，[Do Coverage and Mutation Scores of LLM-Generated Test Suites Correlate with Their Effectiveness? (Replicability Study)](https://doi.org/10.1145/3832093)，ISSTA 2026。[摘要及全文的回归与缺陷发现对照](https://arxiv.org/abs/2607.22880)

### 评估与实验设计

- **R21**　Inozemtseva 与 Holmes，[Coverage Is Not Strongly Correlated with Test Suite Effectiveness](https://doi.org/10.1145/2568225.2568271)，ICSE 2014。[摘要及结论，第 10 页](https://cs.uwaterloo.ca/~rtholmes/papers/icse_2014_inozemtseva.pdf#page=10)

- **R22**　Just 等，[Are Mutants a Valid Substitute for Real Faults in Software Testing?](https://doi.org/10.1145/2635868.2635929)，FSE 2014。[摘要、第 5 页的变异工具说明与实证分析](https://homes.cs.washington.edu/~rjust/publ/mutants_real_faults_fse_2014.pdf#page=1)

- **R23**　Jain 等，[TestGenEval: A Real World Unit Test Generation and Test Completion Benchmark](https://proceedings.iclr.cc/paper_files/paper/2025/hash/26ded5c8ee8ec1bc4caced4e1c9b1584-Abstract-Conference.html)，ICLR 2025。[第 2.2 节、表 2–3、附录 D.2 和表 6](https://proceedings.iclr.cc/paper_files/paper/2025/file/26ded5c8ee8ec1bc4caced4e1c9b1584-Paper-Conference.pdf#page=5)

- **R24**　Huang 等，[Benchmarking LLMs for Unit Test Generation from Real-World Functions](https://doi.org/10.1145/3805043)，ACM TOSEM 2026。[研究问题 1.2–1.3，表 4–5](https://discovery.ucl.ac.uk/id/eprint/10223971/1/3805043.pdf)

- **R25**　Konstantinou 等，[How well LLM-based test generation techniques perform with newer LLM versions?](https://doi.org/10.1109/ICST69053.2026.00040)，ICST 2026。[第 IV-A、IV-D 节，图 1 及实验结果](https://arxiv.org/pdf/2601.09695v2#page=4)
