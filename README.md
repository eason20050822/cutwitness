# CutWitness

[在线诊断台](https://eason20050822.github.io/cutwitness/) · [下载单文件 HTML](https://github.com/eason20050822/cutwitness/raw/refs/heads/main/standalone/CutWitness.html) · [实测报告](docs/BENCHMARK_REPORT.md) · [CI](https://github.com/eason20050822/cutwitness/actions/workflows/deploy-pages.yml)

Agent 把 40 次 ERROR 折成一条，唯一来自 `worker=1002` 的错误也跟着消失了。CutWitness 给压缩器喂两份答案相反的工具输出。如果 stdout、stderr 和退出码完全相同，就同步删行，把这对输入缩成可提交的 pytest 回归用例。

![Chromium 断网实拍。第 41 行的 worker 不同，压缩后两边都只剩 worker 1001 的错误样例。](docs/assets/microscope.png)

## 复现 41 行 → 3 行

在仓库根目录用 Python 3.10+ 执行 `python -m pip install -e ".[dev]"`，然后运行一条审计命令。

```sh
cutwitness audit --filter rtk_log_ref --split dev --pair d01-f0 --shrink --export-ci .local/regression --report-html .local/audit.html
```

预期退出码 **1**。压缩后每侧从 370 减到 44 token，两个输出均为 116 字节。`.local/regression/` 里有 `witness.json` 和 `test_cutwitness_regression.py`。旧规则会把这条测试跑红。用 `cutwitness shrink --witness .local/regression/witness.json --filter field_aware_v1` 重放，同一输入恢复可区分，退出码为 0。

自己的工具用 `cutwitness audit --cmd "python filter.py" --suite logs --shrink`。导出时可用 `--filter-version` 附上工具版本或提交号。每侧独立进程，从 stdin 读取 UTF-8，默认 5 秒超时。只运行可信、可重复调用的命令。[Python、TypeScript、Rust 和 Actions 接入示例](https://eason20050822.github.io/cutwitness/#/cli)

## 三条实测结论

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
cutwitness export-demo --check
```

这些检查不启动模型。重新推理所需的模型指纹、独立输出目录和环境参数见[复现实验](docs/BENCHMARK_REPORT.md#复现实验)。前端构建与断网验收按 [Pages 工作流](.github/workflows/deploy-pages.yml) 执行。

[架构与源码走读](docs/ARCHITECTURE_AND_WALKTHROUGH.md) · [冻结协议](docs/PROTOCOL.md) · [实采方法](cutwitness/corpus/real_world/README.md) · [三天研读](docs/STUDY_PLAN_3DAYS.md) · [岗位写法与 25 个追问](docs/INTERVIEW_PLAYBOOK.md)

## 五个项目

| 项目 | 研究对象 | 验证方式 |
| --- | --- | --- |
| [CutWitness](https://github.com/eason20050822/cutwitness) | 工具输出压缩 | 反事实碰撞、局部最小反例、配对盲测 |
| [AgentKernel-OS](https://github.com/eason20050822/agentkernel-os) | 多智能体持久化运行时 | 事件重放、断点恢复、时间分叉 |
| [DeepResearch-Studio](https://github.com/eason20050822/deepresearch-agent-studio) | 多路研究与检索 | 证据核查、二跳补查 |
| [RepoPilot-Agent](https://github.com/eason20050822/repopilot-coding-agent) | 代码定位与补丁 | 差异审查、pytest 回归与回滚 |
| [DataOps-GuardAgent](https://github.com/eason20050822/dataops-guard-agent) | 多轮 Text-to-SQL | 口径一致性、纠偏与安全护栏 |

[MIT](LICENSE) · Qwen 分词器按 [Apache-2.0](LICENSE.tokenizer) 分发，见 [NOTICE](NOTICE)。前端依赖及字体许可在构建产物 `licenses.txt` 与单文件末尾。仓库不含模型权重。
