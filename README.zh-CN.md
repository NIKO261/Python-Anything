<p align="center">
  <img src="docs/assets/logo.svg" width="140" height="140" alt="Python Anything 蜗牛">
</p>

<h1 align="center">Python Anything</h1>

<p align="center"><b>用 Python 重写任何程序，让它更慢。</b></p>

<p align="center">
  <a href="#安装"><img src="https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat&labelColor=111111&logo=python&logoColor=FFD43B" alt="Python 3.9+"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/dependencies-0-2ea44f?style=flat&labelColor=111111" alt="零依赖"></a>
  <a href="https://github.com/NIKO261/Python-Anything/stargazers"><img src="https://img.shields.io/github/stars/NIKO261/Python-Anything?style=flat&labelColor=111111&colorB=3776AB&label=stars" alt="GitHub stars"></a>
  <a href="#许可证"><img src="https://img.shields.io/badge/license-MIT-3776AB?style=flat&labelColor=111111" alt="MIT 许可证"></a>
</p>

Python Anything 会录制一个程序的行为，把同样的输入回放给 Python 移植版，对两边做基准测试，并对结果做门槛校验。在这里，移植版只有**行为完全一致**并且**确实比原实现更慢**才算通过。可以在本机运行，用不用编程 Agent 都行。无账号、无遥测、无第三方依赖——只用 Python 3.9+ 标准库。

它是 [rust-anything](https://github.com/erkamyaman/rust-anything) 的恶搞对应物：那个项目检查 Rust 移植版是否忠实且更快，这个项目检查 Python 移植版是否忠实且更慢。玩笑是认真的：这是一个经过测试的真实 CLI，能录制、回放、模糊测试、测速和过门槛。

<table>
<tr>
<td width="33%" valign="top">
<b>Python Anything</b><br>
命令行工具本体。录制原程序、把同样的输入回放给 Python、给出门槛结论。<br>
<a href="#安装">安装</a>
</td>
<td width="33%" valign="top">
<b>自动慢化重写器</b><br>
把一个顶层 Python 函数改写成等价的、更慢的 Python 函数，然后自动录制、对比、测速、过门槛。<br>
<a href="#试一试">试一试</a>
</td>
<td width="33%" valign="top">
<b>命令适配器</b><br>
把 Node.js 或任何其他语言的原程序放在 JSON 行协议桥后面，证明 Python 移植版行为一致且更慢。<br>
<a href="#试一试">看示例</a>
</td>
</tr>
</table>

[安装](#安装) · [Python 值得吗？](#python-值得吗) · [试一试](#试一试) · [结果](#结果) · [语言支持](#语言支持) · [命令](#命令) · [安全与隐私](#安全与隐私) · [English](README.md)

## 安装

在装好 Python 3.9+ 之后，在你信任的项目里逐条运行：

```sh
pip install .
python-anything doctor
python-anything analyze .
```

`doctor` 检查 Python、cProfile、可选的 Node.js 和 git，以及终端。`analyze` 会列出一份迁移计划，给候选函数排序并标注风险，全程不运行你的代码。不安装也可以：在仓库根目录用 `python -m python_anything` 代替 `python-anything`。

要求：Python 3.9+。Node.js 是可选的，只在自动剖析 Node.js 工作负载（以及运行 JavaScript 示例）时需要。没有任何第三方 Python 依赖。

## Python 值得吗？

移植之前，先测一次真实运行。`worth-it` 会剖析它，从「变慢多少」这一侧回答：把一个函数移植之后，整个运行会慢多少。

```sh
python-anything worth-it examples/py-textkit -- python bench.py
```

```text
Is Python worth it? Worth a closer look

Measured: 572.36 ms wall for `python bench.py`
Profile: Python cProfile, 141.96 ms under the profiler (shares are what matter, not the absolute time)

Best candidate: count_vowels (textkit.py:12, SPI 7.5), 92.5% of the run including the calls it makes
  whole-run slowdown = 1 + p * (s - 1), p = share of the candidate, s = how much slower its Python port is

  if the Python port is      the whole run becomes
  2x slower                  1.93x slower
  5x slower                  4.70x slower
  10x slower                 9.33x slower
  50x slower                 46.35x slower

  Target 1.30x: the port of count_vowels must be at least 1.32x slower than the original implementation.

Verdict: port count_vowels first
  python-anything port . --function "textkit.py:count_vowels"
```

如果一个函数占整个运行的 `p` 比例，它的 Python 移植版比原实现慢 `s` 倍，那么整个运行会慢 `1 + p * (s - 1)` 倍。不选定 `s` 就不存在有限的「上限」，所以 `worth-it` 会打印 2x / 5x / 10x / 50x 的对照表，并告诉你：想达到目标、在测得的占比 `p` 下，`s` 至少要多大。结论分三档：

- **worth a closer look** —— 移植版慢 3 倍就能达到目标；
- **possible, but the port has to be much slower** —— 需要慢超过 3 倍；
- **keep the original** —— 需要慢超过 25 倍，或者剖析结果里根本没有这个仓库的函数。

占比 `p` 是包含该函数所调用函数的累计时间（cProfile 的 `ctime`、Node.js `--cpu-prof` 的累计采样）。工作负载脚本自身定义的帧（`bench.py`、`bench.js`）视为测试脚手架，不会被推荐为候选。自动剖析覆盖 Python 命令（cProfile，注入在脚本或 `-m` 模块之前）和 Node.js 命令（`node --cpu-prof`）。`python -c` 无法剖析；其他命令只计时不剖析，结论里会写明。

## 试一试

### 作弊能过得了门槛吗？

只需要 Python 3.9+，运行内置实验。它会在临时项目里种下正确、错误、作弊和偏快的移植版，检查每条命令是否都给出正确的结论。

```sh
python-anything selftest
```

```text
selftest — plant good and bad ports, check every verdict

  ok    auto-port: rewritten function passes the gate and gets a report
        24 recorded cases; 4.01x >= 1.50x (port 4.10 us vs original 1.02 us per call)
  ok    wrong port: diff finds the mismatch and the gate refuses it
        14/24 differ, e.g. c0003: at $: expected 13, got 18
  ok    cheat (sleep): gate refuses it on the independence check
        calls time.sleep(...) to fake slowness
  ok    cheat (imports the original): gate refuses it on the independence check
        imports the original module 'vowels'
  ok    fast copy: behaviour passes but the gate refuses it for not being slower
        1.03x is below target 1.50x (port 1.07 us vs original 1.04 us per call)
  ok    command adapter: original behind a JSONL bridge is recorded, matched and out-slowed
        slowdown 5.22x, 24 cases, original timing reported

selftest passed: every planted port got the right verdict.
```

写错的移植版过不了 `diff`。加 `time.sleep` 作弊过不了独立性检查（睡觉不算移植）。偷 import 原模块同样过不了独立性检查。行为一致但不够慢的「快速复制」过不了变慢检查。自动重写的移植版和命令适配器移植版都通过。

### 快速开始 1 —— 自动慢化重写一个 Python 函数

```sh
python-anything port examples/py-textkit --function "textkit.py:count_vowels" --target 1.5
# 示例目录里已经带有这条命令生成好的工作区；想从头重新生成请加 --force
```

```text
Rewrote textkit.py:count_vowels into a slower Python port
  workspace:  examples\py-textkit\.python-anything\count_vowels
  rewrite:    0 builtin call(s), 1 loop/comprehension iterable(s), 0 test(s), 0 join(s); 1 module-level dependency(ies) copied; boundary=True paranoid=False
  port file:  examples\py-textkit\.python-anything\count_vowels\port.py

Recorded 24 cases (24 returned, 0 raised) -> ...\cases.jsonl
comparison: recorded values; errors matched by exception type
24/24 cases match
  side           per call     per pass       relative
  original        1.20 us     28.82 us          1.00x
  port            4.32 us    103.62 us   3.59x slower

Slowdown: 3.59x (port / original) — target 1.50x met.
Gate PASSED — count_vowels
  ok    port loads               port.py
  ok    independent port         no native code, external processes, sleep or calls back to the original
  ok    behavior (recorded)      24/24 cases match
  ok    behavior (fresh inputs)  16/16 fresh inputs match (seed 20240101)
  ok    slowdown                 3.57x >= 1.50x (port 4.22 us vs original 1.18 us per call)

Report written: ...\REPORT.md
```

**自动重写器改了什么。** `port` 用 `ast` 解析函数，施加保持语义的「去优化」，写出一个自包含的 `port.py`：

- **C 速度的内建函数换成循环实现**：`len`、`sum`、`min`、`max`、`any`、`all`、`sorted`（纯 Python 稳定归并排序，支持 `key` 和 `reverse`）、`list`，以及 `"literal".join(...)`。
- **循环变慢**：每个 `for` 可迭对象、每个推导式的可迭对象都经过生成器包装；每个 `if` / `while` / 条件表达式都经过辅助函数。
- **调用边界**：每次调用的参数和返回值都做深拷贝，就像跨语言桥会做的那样。`--no-boundary` 可以关掉它（会原地修改参数的函数需要关掉，否则门槛会抓到丢失的修改）。
- **`--paranoid`** 每次调用把实现跑两遍并比较两份结果。只适用于纯函数、确定性函数。
- **依赖是复制而不是 import**：函数用到的模块级 import、常量、正则和辅助函数会从源文件复制过来，让移植版独立于原实现。被装饰器/async 函数、方法绑定的名字，或者重写器无法解析的任何名字，会让它给出明确信息并拒绝，而不是生成一个跑不起来的移植版。
- **尊重变量遮蔽**：如果函数有参数或局部变量叫 `list` 或 `sum`，就不动那个内建函数。

重写器处理顶层同步函数（其中的嵌套辅助函数也会被改写），拒绝被装饰的函数、async 函数和方法。随后门槛会在录制输入和新生成的输入上检查行为并测量变慢倍数；如果函数会修改输入或做了不纯的事，门槛会直接告诉你，而不是悄悄放行。

### 快速开始 2 —— 通过命令适配器支持任何语言

见 [examples/js-textkit](examples/js-textkit)。原程序是 JavaScript：

```sh
python-anything worth-it examples/js-textkit -- node bench.js
# Best candidate: countVowels (src/textkit.js:8, SPI 9.5), ~55-65% of the run...
```

```sh
cd examples/js-textkit
python-anything init . --name count-vowels --callable countVowels \
  --command "node bridge.js countVowels" --params "text:str" --target 1.5
# 把纯 Python 移植版写进 .python-anything/count-vowels/port.py（示例里已经写好）
python-anything record .python-anything/count-vowels --count 24
python-anything diff   .python-anything/count-vowels
python-anything bench  .python-anything/count-vowels
python-anything gate   .python-anything/count-vowels
python-anything report .python-anything/count-vowels
```

```text
Benchmark: count-vowels
  original  command adapter: node bridge.js countVowels
  port      python port.py:countVowels

  cases: 24    loops per trial: 412    trials: 5 (median of alternating runs, warmup included)
  target slowdown: >= 1.50x   (slowdown = port time / original time)

  side           per call     per pass       relative
  original        1.47 us     35.35 us          1.00x
  port           13.02 us    312.60 us   8.84x slower

  note: original timing is measured inside the bridge (call_ns reported with each response); the JSON round-trip is excluded for that side.
Slowdown: 8.84x (port / original) — target 1.50x met.

Gate PASSED — count-vowels
  ok    port loads               port.py
  ok    independent port         no native code, external processes, sleep or calls back to the original
  ok    behavior (recorded)      24/24 cases match
  ok    behavior (fresh inputs)  16/16 fresh inputs match (seed 803102107)
  ok    slowdown                 8.24x >= 1.50x (port 12.80 us vs original 1.55 us per call)
```

`examples/js-textkit` 里有这座桥、手写的慢速移植版、录制好的用例和 `REPORT.md`。

## 我该从哪开始？

| 你的问题 | 第一步 |
| --- | --- |
| Python 到底值不值得移植？ | 运行 `python-anything worth-it <repo> -- <你的工作负载>`。它测一次真实运行，并告诉你什么时候该保留原实现。 |
| 应该先慢化哪个函数？ | 看 `python-anything analyze <repo>` 给出的迁移计划。 |
| 能不能自动帮我重写一个 Python 函数？ | `python-anything port <repo> --function "file.py:fn" --target 1.5`。它会改写、录制、对比、测速、过门槛并写出 `REPORT.md`。 |
| 我的原程序不是 Python。 | `python-anything init <repo> --command "..."` 注册一个命令适配器。照着 [examples/js-textkit](examples/js-textkit) 做一遍。 |
| 能不能把移植任务交给编程 Agent？ | `python-anything go <repo> -- <工作负载>` 剖析一次运行并写出 `.python-anything/TASK.md`，里面是循环、规则和桥协议。加 `--agent-cmd "<cmd>"` 可以用 `PYTHON_ANYTHING_TASK` 和 `PYTHON_ANYTHING_WORKLOAD` 环境变量运行你的 Agent。 |
| 手写的移植版跑偏了吗？ | `diff <ws>` 回放录制用例；`fuzz <ws> --save` 把新发现的不一致追加进 `cases.jsonl` 作为回归用例。 |
| 「通过」到底证明了什么？ | [门槛](#门槛gate)。`report <ws>` 会把一切都写进 `REPORT.md`。 |

## 为什么

[rust-anything](https://github.com/erkamyaman/rust-anything) 之所以存在，是因为 Rust 移植版可以比被替换的程序更快；它的门槛问的是 Rust 移植版行为是否仍然一致。Python Anything 把那句话里的一个词翻了过来：移植版必须*更慢*。门槛还是同一种门槛，只是指向了另一边。

玩笑底下是任何迁移都绕不开的难点：决定**哪些行为必须保持一致**，并挑选能抓住变化的输入。一个漏掉异常、修改了原实现没动的参数、多打印一行、或者在空字符串上出错的移植版，在这里是错的；理由和一个严肃的移植项目里完全相同。被反转的只有性能目标。

## 工作原理

对单个函数：`analyze` 给出候选，`worth-it` 测出移植它能否撬动整个运行。`port` 端到端重写一个 Python 函数；如果原程序是别的语言，`init` 创建工作区，`record` 在生成或指定的输入上录制原程序的行为，你（或你的 Agent）实现 `port.py`，接着 `diff` 回放录制、`fuzz` 尝试新输入、`bench` 给两边计时、`gate` 给出结论、`report` 写出 `REPORT.md`。

### 门槛（gate）

只有**全部**检查都通过，`gate` 才算通过：

1. **移植版能加载** —— `port.py`（或配置的移植文件）可以 import 并暴露可调用对象。
2. **移植版独立** —— 用 `ast` 读移植版源码：
   - 不许出现 `ctypes`、`cffi`、`subprocess`、`cython`、`numba`、`numpy`、`scipy`、`torch`、`jax`、`cupy`、`pybind11`、`llvmlite`、`importlib`（动态加载）；
   - 不许出现 `os.system` / `os.popen` / `os.exec*` / `os.spawn*`；
   - 不许出现 `time.sleep`（睡觉不算移植）；
   - 移植版不得 import 或引用原模块/原文件。
3. **行为（录制用例）** —— 每条录制用例都一致：返回值（用 JSON 安全的类型标签编码，所以元组永远不会等于列表）、异常类型（加 `--error-match exact` 则比较完整消息）、捕获到的 stdout，以及对参数的原地修改（`args_after` / `kwargs_after`）。
4. **行为（新输入）** —— `--fuzz` 新生成的输入（默认 16 个）在两边行为一致；不一致的输入会追加进 `cases.jsonl` 作为回归用例。
5. **变慢** —— `slowdown = 移植版耗时 / 原实现耗时` 必须达到目标（默认 1.50x）。原实现返回值的用例上，移植版不能抛异常。

「通过」意味着：在录制输入和新生成输入上两边行为一致，并且移植版至少比原实现慢到目标的倍数。它不证明任意输入下行为都一致。计时是本地测量，可能有噪声；报告里会给出波动范围，方便你判断。

### 复现失败用例

`fuzz` 和 `gate` 会跳过 `cases.jsonl` 已收录的输入，即使录制和模糊测试使用相同的种子。实际生成数量可能少于请求数量。如果找不到新输入（例如布尔参数的两个取值都已录制），工具会重新运行原实现和移植版，显示新输入为零，并跳过重复保存。JSON 中的 `fresh` 是新输入数，`count` 是实际检查总数。

```sh
python-anything fuzz examples/py-textkit --seed 42 --count 16 --save --float-tol 0
python-anything diff examples/py-textkit --float-tol 0
```

录制集不变时，同一种子可复现同一批输入。失败用例保存后，用 `diff` 回放。再次运行 `record` 会覆盖录制集，包括已保存的失败用例。

`port`、`diff`、`fuzz`、`gate` 和 `report --gate` 共用 `--error-match type|exact`、`--ignore-stdout` 和 `--float-tol`。浮点比较的绝对容差与相对容差共用一个值，默认 `1e-9`，设为零时精确比较数值。门槛设置会写入 `gate.json` 和 `REPORT.md` 的复现命令。执行 `report --gate` 时，若门槛未通过，仍会生成报告并返回退出码 1。单独执行 `report` 只生成报告。

### 上次的门槛结论还有效吗？

运行 `python-anything list examples/py-textkit --json`，或用 `python-anything report examples/py-textkit` 重新生成报告。两条命令只读取文件，不执行原实现或移植版。

- 每次运行门槛检查都会保存 `port.json`、`cases.jsonl`、移植版源码以及按文件指定的原实现的内容指纹。文件改变或丢失时，状态变为 `stale`，工具会隐藏旧测速数据并列出变动项。文件内容完全恢复后，原状态也会恢复。
- `list --json` 的 `gate` 表示当前状态，`last_verdict` 是历史结论，`changed_files` 列出变动项。旧版结果（包括仓库自带的示例）在重新验证前显示为 `unverified`。
- 用 `python-anything report examples/py-textkit --gate` 执行代码并刷新结论。如果原实现有变，先判断录制的预期是否仍然适用。重新录制前请备份回归用例。
- 检查范围不包括导入的依赖、按模块名指定的原实现、外部命令和运行环境。已经生成的 Markdown 文件需要重新生成才会更新。

### 命令适配器协议

任何语言都可以作为原实现，藏在一个通过 stdin/stdout 说 JSON 行（UTF-8）的子进程后面。调试输出必须写到 stderr（stdout 是协议通道）。

```text
request : {"args": [...], "kwargs": {...}}
response: {"ok": true,  "result": <json>, "call_ns": <int, optional>}
          {"ok": false, "error": {"type": "ValueError", "message": "..."}}
optional response fields:
  "args_after", "kwargs_after"   when the original mutates its inputs
  "stdout"                       when the original prints
```

- **`call_ns`** 是原函数本身处理这次请求花了多少纳秒。当桥为每条用例都报告它时，`bench` 会把它和移植版的进程内耗时对比，把 JSON 往返从原实现那一侧排除掉。不报告 `call_ns` 时，原实现那一侧会包含 JSON 往返（这只会让移植版更难变慢）。
- 完整的 Node.js 实现见 [`examples/js-textkit/bridge.js`](examples/js-textkit/bridge.js)，Python 实现见 [`selftest.py`](python_anything/selftest.py)。

## 结果

仓库自带的两个示例，数据来自随附报告生成之时（Windows x64，Python 3.14.6，Node.js 24.18.0）：

| 示例 | 原实现 | Python 移植版 | 录制用例 | 新输入 | 实测变慢 | 目标 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| [py-textkit count_vowels](examples/py-textkit/.python-anything/count_vowels/REPORT.md) | Python | 自动重写（调用边界 + 生成器包装的循环） | 24 / 24 | 16 / 16 | **3.57x**（bench 3.59x） | 1.50x |
| [js-textkit countVowels](examples/js-textkit/.python-anything/count-vowels/REPORT.md) | JavaScript（Node.js 桥） | 手写纯 Python 逐字符循环 | 24 / 24 | 16 / 16 | **8.24x**（bench 8.84x） | 1.50x |

仓库自检方面：`python -m unittest discover -s tests -t .` 运行单元与端到端测试；`python-anything selftest` 的六个植入场景全部得到正确结论。

**变慢倍数取决于机器。** 这些数字来自示例旁随附的报告；换台机器请重跑 `gate` 或 `bench`。门槛会在交替的轮次里对两边比较同一批录制用例，并报告波动范围。

## 语言支持

| 语言 | 支持情况 |
| --- | --- |
| **Python** | 用 `ast` 做完整静态分析：真实函数体、行数、循环、分支、调用数和 Slowness Potential Index（SPI）。顶层同步函数可以被 `port` 自动重写。 |
| **JavaScript、TypeScript、Rust、Go、Java、Kotlin、C#、C、C++、Ruby、PHP、Swift、Scala、Lua、Dart、Elixir** | 基于模式匹配提取，用于 `analyze` 和 `worth-it`。行数、循环深度和 SPI 是估算值，会明确标注。移植版由人（或 Agent）手写，通过 `record` / `diff` / `fuzz` / `bench` / `gate` 验证。 |
| **其他任何语言** | 给原函数套一个 JSON 行[命令适配器](#命令适配器协议)。Python 移植版本身必须是纯 Python：门槛会拒绝原生代码、子进程、sleep 以及回调原实现。 |

## 命令

| 命令 | 作用 |
| --- | --- |
| `analyze <repo>` | 静态迁移计划：候选函数的行数、循环、分支、调用数、透明的 Slowness Potential Index（SPI）和风险。`--top N`、`--json`。从不运行项目代码。 |
| `worth-it <repo> -- <workload>` | 运行一次工作负载并剖析（Python cProfile 或 Node.js `--cpu-prof`），回答移植某个函数能否撬动整个运行：`1 + p * (s - 1)`。`--target 1.3`、`--no-profile`、`--json`。 |
| `port <repo> --function "file.py:fn"` | 把函数自动改写成更慢的 Python 移植版，然后录制 → 对比 → 测速 → 过门槛 → 出报告。`--target 1.5`、`--name`、`--no-boundary`、`--paranoid`、`--no-run`、`--force`、`--count`、`--seed`、`--fuzz`、`--min-time`、`--trials`。 |
| `init <repo> --function/--module/--command` | 手工创建工作区（`port.py` 桩文件、`port.json`）。`--callable`、`--params "text:str,n:int"`、`--name`、`--target`、`--force`。 |
| `record <ws>` | 用生成的输入调用原实现（由签名或 `--params` 驱动；`--inputs file.jsonl` 可用自己的输入），保存结果、异常、stdout 和参数修改。`--count 24`、`--seed`、`--json`。 |
| `diff <ws>` | 把录制用例回放给移植版，带路径显示第一处差异（`at $.items[1].name: expected "a", got "b"`）。`--max`、`--error-match type\|exact`、`--ignore-stdout`、`--float-tol`、`--json`。 |
| `bench <ws>` | 在录制用例上给原实现和移植版计时，自动校准循环次数和轮数，报告单次耗时、变慢倍数和噪声。`--target-slowdown`、`--min-time`、`--max-time`、`--trials`、`--loops`、`--json`。 |
| `fuzz <ws>` | 用新随机输入同时跑原实现和移植版。`--count 32`、`--seed`、`--save` 把失败的输入追加到 `cases.jsonl`、`--json`。 |
| `gate <ws>` | 给出结论：移植版能加载、独立、录制与新输入上行为一致、变慢倍数 ≥ 目标。写出 `gate.json` 和审计日志。`--fuzz 16`（`0` 关闭）、`--target-slowdown`、`--min-time`、`--trials`、`--error-match`、`--ignore-stdout`、`--json`。 |
| `report <ws>` | 写出 `REPORT.md`（结论、检查项、基准测试、录制用例、复现命令、局限）。`--gate` 先重跑门槛。 |
| `list [repo]` | 列出工作区、当前门槛状态、变动项和有效的变慢倍数。`--json`。 |
| `go <repo> -- <workload>` | 剖析工作负载、选出候选并写出 `.python-anything/TASK.md`：一份可直接执行的移植任务，含循环、规则和桥协议。`--agent-cmd "<cmd>"` 会设置 `PYTHON_ANYTHING_TASK` 和 `PYTHON_ANYTHING_WORKLOAD` 环境变量并运行 Agent。`--slowness-target`、`--profile-target`、`--no-profile`。 |
| `doctor` | 检查 Python 版本、cProfile、Node.js（可选）、git（可选）和终端。 |
| `selftest` | 在临时项目里种下正确、错误、作弊和偏快的移植版，检查每条命令是否给出正确结论。 |

工作区类命令既接受工作区目录本身、它的 `port.json`，也接受只有一个工作区的仓库，或者仓库加 `--name <ws>`。

## 仓库结构

```text
python_anything/        包本体（仅标准库）
  cli.py                argparse 命令行入口
  scanner.py            静态单元提取（Python 用 AST，另外 16 种语言用正则）
  analyzer.py           迁移计划 + 风险提示
  profiling.py          工作负载计时、cProfile 和 node --cpu-prof 解析
  worthit.py            变慢数学与结论
  porter.py             自动慢化重写器（AST 变换 + 依赖闭包）
  workspace.py          .python-anything/<name>/port.json、用例、门槛、报告路径
  adapter.py            Python 目标 + JSON 行命令适配器
  inputs.py             由签名/参数驱动的输入生成（record 和 fuzz 用）
  record.py diffcmd.py bench.py fuzz.py gate.py report.py
  gate_state.py         文件指纹和已保存的门槛状态
  go.py selftest.py util.py values.py languages.py
tests/                  unittest 测试套件（不需要第三方测试框架）
examples/py-textkit/    自动重写演示（附带录制好的工作区和 REPORT.md）
examples/js-textkit/    Node.js 桥演示（附带录制好的工作区和 REPORT.md）
docs/assets/            logo 与 README 素材
```

工作区位于仓库下的 `.python-anything/<name>/`：

```text
port.json      原实现是什么、移植版是什么、目标变慢倍数、参数
port.py        Python 移植版
cases.jsonl    录制的用例（输入、编码后的结果/异常、args_after、stdout）
gate.json      上次门槛结论和基准测试数字
REPORT.md      人类可读的报告
audit.jsonl    只追加的 create/record/bench/gate/report 操作日志
```

## 安全与隐私

- **`record`、`fuzz`、`bench` 和 `worth-it` 会运行原实现的真实代码**，包括它的副作用。请在副本上操作、使用合成数据，不要指向生产数据或线上服务。
- 生成的输入来自一个小型确定性生成器（有类型的整数、浮点数、字符串、列表、字典和 `None`）。它不是定理证明器。
- 非 JSON 的 Python 值通过带标签的编码比较；两个 `repr` 相同的不同对象会被视为相等，带副作用的关键函数在被重写的 `sorted` 里行为可能不同。
- `python-anything` 不向任何地方发送数据、不收集遥测、不需要账号。你传给 `worth-it`、`go --agent-cmd` 和命令适配器的命令只在你自己的机器上、以你的账号运行。
- 自动重写器无法安全复制的东西（被装饰的函数、async 函数、方法、无法解析的模块级名字）会被拒绝，而不是生成一个坏掉的移植版。
- 门槛的独立性检查是对移植版源码做静态 `ast` 扫描，不是沙箱。它封掉了明显的逃生通道；别人写的移植版请你自行复核。

## 开发

```sh
python -m unittest discover -s tests -t . -v   # 单元 + 端到端测试
python -m python_anything selftest             # 植入好/坏移植版 -> 正确结论
python -m python_anything doctor
```

`node` 不在 PATH 上时，测试套件里的 Node.js 测试会自动跳过。

## 许可证

MIT —— 见 [LICENSE](LICENSE)。© 2026 python-anything contributors。你在自己仓库里的移植版和生成代码归你所有。

Python Anything 是一个非官方的恶搞项目，与 [rust-anything](https://github.com/erkamyaman/rust-anything) 及其作者无关。
