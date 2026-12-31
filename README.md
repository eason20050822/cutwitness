# CutWitness

[在线诊断台](https://eason20050822.github.io/cutwitness/) · [下载单文件 HTML](https://github.com/eason20050822/cutwitness/raw/refs/heads/main/standalone/CutWitness.html) · [实测报告](docs/BENCHMARK_REPORT.md) · [CI](https://github.com/eason20050822/cutwitness/actions/workflows/deploy-pages.yml)

Agent 把 40 次 ERROR 折成一条，唯一来自 `worker=1002` 的错误也跟着消失了。CutWitness 给压缩器喂两份不同的工具输出。如果 stdout、stderr 和退出码完全相同，就同步删行，把这对输入缩成可提交的 pytest 回归用例。

**Study v4**　[跨格式矩阵](https://eason20050822.github.io/cutwitness/#/v4) · [30 对新盲测](https://eason20050822.github.io/cutwitness/#/v4/blind) · [七组误伤复盘](https://eason20050822.github.io/cutwitness/#/v4/harms) · [7B 锚定补读](https://eason20050822.github.io/cutwitness/#/v4/recovery) · [冻结协议](docs/PROTOCOL_V4.md)

**Study v3**　[逐轮合成与 Pareto 选点](https://eason20050822.github.io/cutwitness/#/synthesis) · [留出集复验](https://eason20050822.github.io/cutwitness/#/synthesis/cpu) · [补读成本瀑布图](https://eason20050822.github.io/cutwitness/#/synthesis/recovery) · [冻结协议](docs/PROTOCOL_V3.md)

**Study v2**　[24 对真实工具输出](https://eason20050822.github.io/cutwitness/#/lab/real) · [宿主补读净收益](https://eason20050822.github.io/cutwitness/#/lab/recovery) · [冻结协议](docs/PROTOCOL_V2.md)

![Chromium 断网实拍。第 41 行的 worker 不同，压缩后两边都只剩 worker 1001 的错误样例。](docs/assets/microscope.png)

## 直接检查两份日志

在仓库根目录使用 Python 3.10+。命令自带[两份示例](examples/)，替换文件和问题即可审计自己的日志。

```sh
python -m pip install -e ".[dev]"
cutwitness check-pair --a examples/worker-a.log --b examples/worker-b.log --question "Did worker=1002 ever emit ERROR?" --filter rtk_log_ref --shrink --export-ci .local/worker --junit-xml .local/pair.xml --github-annotations
```

示例返回 **1**，打开 `.local/worker/report.html` 查看 41 行如何缩到 3 行。同目录的 `witness.json` 保留原文和每次试删，`test_cutwitness_regression.py` 对旧规则应当失败。可用 `--report-html` 单独指定报告路径。将 `--filter rtk_log_ref` 换为 `--cmd "python filter.py"` 可直接接入外部工具。

- **输入**　`--a` 与 `--b` 是两份 UTF-8 stdout 文件，保留 CRLF、空行及末尾换行差异。可附加 `--stderr-a before.err --stderr-b after.err --exit-a 0 --exit-b 0`。两侧原始 stderr 和退出码独立透传，不同即仍可区分。过滤器的 stdout、stderr 和退出码也全部比较。
- **边界**　BYOL 按原始行对齐，允许插入、缺行和不同长度。同步试删保留至少一个原有差异，复跑同一过滤器直到单个对齐单元不可再删。它只证明观测合并，未验证业务真值。导出前确认关键差异，分享前检查原文和命令里的敏感信息。
- **CI**　`audit` 和 `check-pair` 都支持 `--junit-xml` 与 `--github-annotations`。严格碰撞返回 1，去句柄碰撞只告警，参数错误返回 2，执行或校验失败返回 3。JUnit 每对一个 testcase，执行错误和断言失败分开记录。

## 用刚才的反例修规则

沿用上一步导出的 `witness.json`。这份日志只需要保住一个键，`worker`。在一个新的输出目录中运行以下命令。

```sh
cutwitness synthesize --filter rtk_log_ref --witness .local/worker/witness.json --output .local/repair
cutwitness check-pair --a examples/worker-a.log --b examples/worker-b.log --question "Did worker=1002 ever emit ERROR?" --filter rtk_log_ref --patch .local/repair/patch.json
python -m pytest -q .local/repair
cutwitness apply --filter rtk_log_ref --patch .local/repair/patch.json --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?"
```

示例从 `strict` 变为 `clear`，原例和三行反例各有一条通过的回归测试。`synthesize` 只在原过滤器外追加字段投影，原程序不改动。用多个 `--witness` 合并私有样本。替换成 `--cmd "python filter.py"` 时，训练与使用都要显式传入命令，不会执行 JSON 里记录的程序。

最后的 `apply` 直接输出修复后的单份日志，省略 `--input` 就从 stdin 读。它保留过滤器的 stderr 和退出码，适合接入现有管道。该例的 B 侧会多出 `worker=1002` 对应的 ERROR 证据。

**自己定预算。** 不传私有反例时只从 dev 学习。下面的命令把平均增量限制在每条输出 15 token，任何一条最多增加 64 token。把 15 改小，可以观察先舍弃了哪些键。

```sh
cutwitness synthesize --filter rtk_log_ref --split dev --max-extra-tokens 15 --limit 64 --output .local/dev-repair
cutwitness audit --filter rtk_log_ref --patch .local/dev-repair/patch.json --split dev
cutwitness gate --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?" --filter rtk_log_ref
```

- `patch.json` 可用于 `audit`、`check-pair` 和 `shrink`。`pareto.svg` 与 `pareto.json` 保留可选点和未修清单。退出 1 表示选中配置仍有严格碰撞，导出的 pytest 只守住已修好的样本。不要把测试通过当成未修清单为空。导出目录可能含原始日志，分享前先检查。
- `gate` 单独显示折叠分组、异质位、选中行号和原文，不启动模型。宿主最多补回两行，合计不超过 96 token。Python 可直接调用 `cutwitness.synthesis.gate.gate(text, question, arm)`，把返回的 `view` 用作首屏，仅在 `extra` 非空时补读。内置三种基座分别重建自己的分组。外部命令没有分组映射，只支持合成与审计。

## 已有真值的审计

内置事件表能在每次删行后核对两侧答案是否仍然相反。

```sh
cutwitness audit --filter rtk_log_ref --split dev --pair d01-f0 --shrink --export-ci .local/regression --report-html .local/audit.html
```

预期退出码 **1**。压缩后每侧从 370 减到 44 token，两个输出均为 116 字节。`.local/regression/` 里有 `witness.json` 和 `test_cutwitness_regression.py`。旧规则会把这条测试跑红。用 `cutwitness shrink --witness .local/regression/witness.json --filter field_aware_v1` 重放，同一输入恢复可区分，退出码为 0。

自己的工具用 `cutwitness audit --cmd "python filter.py" --suite logs --shrink`。导出时可用 `--filter-version` 附上工具版本或提交号。每侧独立进程，从 stdin 读取 UTF-8，默认 5 秒超时。只运行可信、可重复调用的命令。[Python、TypeScript、Rust 和 Actions 接入示例](https://eason20050822.github.io/cutwitness/#/cli)

## Study v4 · 换一批工具还能分清吗

v3 学会了保留 `worker=` 这样的键。GCC 却把主体写在行首，诊断名放在末尾。v4 从问题提取主体，绑定同一行的状态，识别不到状态时尝试保留短原行。只用 80 对开发数据和 10 对语法探针做九折留一格式验证。[通用规则](cutwitness/synthesis/generic/cegis_generic_v2.json) 先于历史复验固定，[8f102cb](https://github.com/eason20050822/cutwitness/tree/v4-generalization-freeze) 再锁定新题生成、门控、提示和计费。

| CPU · 翻转对 | v3 字面键碰撞 | v4 结构槽碰撞 | v4 节省率 |
|---|---:|---:|---:|
| 开发集 | 0/60 | 0/60 | 83.74% |
| 合成留出 | 54/120 | 12/120 | 81.70% |
| 旧实采 | 23/24 | 6/24 | 90.03% |
| 新盲测 | 16/30 | 0/30 | 84.73% |

[新盲测](benchmarks/real_blind_v4.json) 用 Ruff、tsc、GCC、ripgrep、tar、curl 各跑五对。目标文件和干扰文件交换状态，总数保持不变。全部 60 份输出都二次核对。观察到零碰撞仍要检查留下了什么。GCC 有一对只靠 `warning` 和 `warning not` 区分，诊断选项没保住。

`--generic` 在 RTK Log Ref 上重放固定的开发集搜索，生成 `cv.json`、`patch.json` 和回归测试。下面的 `gate` 直接看未加标的首答是否值得追加一次查询。它只给出选择结果，不启动模型。

```sh
cutwitness synthesize --generic --filter rtk_log_ref --output .local/generic
python -m pytest -q .local/generic
cutwitness apply --filter cegis_generic_v2 --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?"
cutwitness gate --anchored --first NO --filter rtk_log_ref --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?"
```

**7B 的取舍**　另用三种原始压缩基座测试补读。v4 只在折叠区找到缺失的目标证据时回填 1–2 行，上限 64 token。新盲测里 v2 全对 **87/90** 组，v3 **49/90**，v4 **77/90**。v4 比 v2 少发 77,529 个输入 token，也少答对 10 组。旧恢复题上 v4 救回 14 组，保住 v3 误改的七组，仍有一次单侧答对改错。[分组结果、逐次用量和 95% 区间](docs/BENCHMARK_REPORT.md#study-v4)

[![跨格式泛化矩阵和 17 档预算。右侧选中固定 64 token 上限。](docs/assets/generalization.png)](https://eason20050822.github.io/cutwitness/#/v4)

## Study v3 · 规则能修到哪里

[![Chromium 断网实拍。合成第一轮针对状态字段，右侧可在 27 个 Pareto 点之间选预算并下载配置。](docs/assets/synthesis.png)](https://eason20050822.github.io/cutwitness/#/synthesis)

[冻结提交 2d49f78](https://github.com/eason20050822/cutwitness/commit/2d49f78cf5bac5f136709a06d15bc8cbfa8f2b6b) 先于留出集评测。CEGIS 从开发集最小反例里提取 9 个字段候选，走了 8 轮贪心覆盖。固定优先级下复验 512 个子集，得到 27 个非支配点。冻结点 [cegis_auto_v1](cutwitness/synthesis/cegis_auto_v1.json) 留下 6 条规则。可用 `cutwitness audit --filter cegis_auto_v1 --split blind` 独立复验，预期返回 1。

| CPU 数据 | RTK 严格碰撞 | 自动补丁 | 人工 Field Aware | 自动 / 人工节省率 |
|---|---:|---:|---:|---:|
| 开发集 | 49/60 | 0/60 | 0/60 | 83.74% / 66.65% |
| 合成盲测 | 70/120 | 54/120 | 0/120 | 82.14% / 38.12% |
| 工具实采 | 24/24 | 23/24 | 0/24 | 86.90% / 47.18% |

**已知反例适合拿来守回归。换一批日志，自动补丁还不能替代人工规则。** 碰撞只看翻转对。v3 节省率按全部 token 总量计算，v1 表中是逐条平均。盲测与实采早已在 v1、v2 公开，本轮合成只读开发集。

**7B 补读也有代价。** 同场重跑 616 次首答、367 次续问。20 对翻转题跨三个基座，v2 宿主把全对组数从 21/60 提到 30/60。门控只补读 64 次，最后 24/60，救回 10 组、误改 7 组。每净救回一组从 7,082 增至 9,983 输入 token，两组净收益区间都跨零。24 对实采上，宿主全对 44/72，门控 20/72。[逐项费用、区间和失败样本](docs/BENCHMARK_REPORT.md#study-v3)

## Study v2 · 476 次本机推理

v1 的 400 次首答没有一次请求补读。v2 先看模型能否引用到正确的原文，再单独测试宿主触发一次补读的收益。两项研究共享 [冻结提交 0d65ba7](https://github.com/eason20050822/cutwitness/commit/0d65ba783f9c17d75d589cfb7661619e3401a235)。

- **实采 7B**　24 对 × 2 侧 × 5 组，共 240 次请求。成对全对数为全文 12、首尾 3、日志分组参考 0、索引参考 13、字段保留 12。全文只有 2 对还同时满足两侧引用合格。[一个摘录真实却看错文件名的案例](https://eason20050822.github.io/cutwitness/#/lab/real/identity/real-nginx-4)。
- **宿主补读**　重跑 v1 同一批翻转题，120 次首答与 116 次追加请求。按样本对 × 压缩策略计，首屏严格碰撞救回 **7/15**。全部 60 组救回 14 组、损失 5 组，全对率 35% → 50%，差值的 95% 区间为 [−3.3, +33.3] 个百分点。每净增一组平均多花 7,082.3 输入、25.8 生成 token 和 4,945.3 ms 热时延。[救回](https://eason20050822.github.io/cutwitness/#/lab/recovery/rtk_log_ref/b01-f5) · [误改](https://eason20050822.github.io/cutwitness/#/lab/recovery/rtk_log_ref/b11-f2)。

总体区间跨零，不能断言默认补读有稳定收益。实采和合成题的语料不同，无法据此单独估计引用提示的效果。[完整分组、费用与置信区间](docs/BENCHMARK_REPORT.md#study-v2)

## v1 · 三条实测结论

- **合成盲测**　20 个模板、120 对翻转、40 对不变。`rtk_log_ref` 在 70/120 对发生严格碰撞，`head_tail` 为 20/120。`field_aware_v1` 和 `context_mode_ref` 均为 0/120。零碰撞只能说明本次检查没有发现相同输出。
- **工具实采**　pytest、Vite、Git、SQLite、FastAPI、Nginx 共 24 对、48 次受控采集。首尾截断命中 21/24 对，日志分组参考实现命中 24/24 对。样本专门改变关键事实，比例不能外推到生产流量。
- **本机 7B**　Qwen2.5-Coder-7B-Instruct Q4_K_M 完成 400 次盲测首答。字段保留 20/40 对全对，首尾截断 19/40 对全对。配对差值 +2.5 个百分点，95% 区间 [−12.5, +17.5]，**未证明显著提升**。模型发起 0 次补读，无法估计补读收益。

`rtk_log_ref` 与 `context_mode_ref` 是[独立参考实现](docs/FILTERS.md)，官方 CLI 未参与这次实验。50% 的准确率上限仅适用于等概率抽取严格碰撞对中的一侧、问题相同且没有补读或其他信号的单题判断。

## 本地验证

双击 [standalone/CutWitness.html](standalone/CutWitness.html) 即可断网查看 1 对开发示例、184 对审计输入、缩减步骤和实测账本。Windows 可运行 `.\start_local.ps1`。加 `-Verify -NoOpen` 只核对已归档数据，加 `-Rebuild` 用 Node.js 24 重建。诊断台回放固定记录，浏览器不执行用户命令。

```sh
ruff check
python -m pytest -q
cutwitness bench-cpu --check --verify-minima
cutwitness bench-llm --pilot --check
cutwitness bench-llm --check
cutwitness bench-v2 --check
cutwitness bench-v3 --check
cutwitness bench-v4 --check
cutwitness export-demo --check
```

这些检查不启动模型。重新推理所需的模型指纹、独立输出目录和环境参数见[复现实验](docs/BENCHMARK_REPORT.md#复现实验)。前端构建与断网验收按 [Pages 工作流](.github/workflows/deploy-pages.yml) 执行。

[架构与源码走读](docs/ARCHITECTURE_AND_WALKTHROUGH.md) · [冻结协议](docs/PROTOCOL.md) · [实采方法](cutwitness/corpus/real_world/README.md) · [三天研读](docs/STUDY_PLAN_3DAYS.md) · [岗位写法与技术追问](docs/INTERVIEW_PLAYBOOK.md)

## 五个项目

| 项目 | 研究对象 | 验证方式 |
| --- | --- | --- |
| [CutWitness](https://github.com/eason20050822/cutwitness) | 工具输出压缩 | 反事实碰撞、局部最小反例、配对盲测 |
| [AgentKernel-OS](https://github.com/eason20050822/agentkernel-os) | 多智能体持久化运行时 | 事件重放、断点恢复、时间分叉 |
| [DeepResearch-Studio](https://github.com/eason20050822/deepresearch-agent-studio) | 多路研究与检索 | 证据核查、二跳补查 |
| [RepoPilot-Agent](https://github.com/eason20050822/repopilot-coding-agent) | 代码定位与补丁 | 差异审查、pytest 回归与回滚 |
| [DataOps-GuardAgent](https://github.com/eason20050822/dataops-guard-agent) | 多轮 Text-to-SQL | 口径一致性、纠偏与安全护栏 |

[MIT](LICENSE) · Qwen 分词器按 [Apache-2.0](LICENSE.tokenizer) 分发，见 [NOTICE](NOTICE)。前端依赖及字体许可在构建产物 `licenses.txt` 与单文件末尾。仓库不含模型权重。
