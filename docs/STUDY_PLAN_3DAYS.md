# 三天研读 · 从一条错归的日志到配对评测

在仓库根目录使用已激活的 Python 3.10+ 虚拟环境。下列命令可在 PowerShell 逐条运行，用 `$LASTEXITCODE` 查看上一条退出码。四个实验都能离线执行，无需权重或模型服务。首次安装开发依赖需要联网或本地缓存。

```powershell
python -m pip install -e ".[dev]"
```

## 只读六个核心文件

| 天 | 源码入口 | 读完能推演的行为 |
| --- | --- | --- |
| 1 | [models.py](../cutwitness/models.py) · `Pair.truth` | 对齐原文、事实表、正负方向，判断缺行后的真值 |
| 1 | [filters/__init__.py](../cutwitness/filters/__init__.py) · `SubprocessFilter.run` | 划清 stdin、公开问题、字节流和退出码的边界 |
| 1 | [witness/__init__.py](../cutwitness/witness/__init__.py) · `classify` | 从翻转关系推导严格碰撞、规范化警告和不变对漂移 |
| 2 | [witness/ddmin.py](../cutwitness/witness/ddmin.py) · `minimize / verify` | 逐次写出被删索引、剩余行数和接受条件 |
| 3 | [eval/protocol.py](../cutwitness/eval/protocol.py) · `schedule / infer / derive` | 复原一题从首屏、可选补读到判分的消息和账单 |
| 3 | [eval/stats.py](../cutwitness/eval/stats.py) · `summarize / interval` | 由单侧答案还原成对全对率与模板配对差值区间 |

## 第一天 · 把丢失的信息定位到一行

### 实验 1　固定题目，只换过滤器

```powershell
cutwitness audit --split dev --pair d01-f0 --filter rtk_log_ref --report-html .local/worker.html
cutwitness audit --split dev --pair d01-f0 --filter field_aware_v1 --report-html .local/entity.html
```

退出码依次为 **1、0**。打开两个 HTML，先找第 41 行，再看压缩后的 ERROR 归属。两侧各有 40 次 ERROR，B 中有一次来自 worker 1002。`rtk_log_ref` 用首例代表整个分组。按实体折叠能保住这次差异。

### 实验 2　用两个系统命令校准黑盒

```powershell
cutwitness audit --split dev --pair d01-f0 --cmd "python -V"
cutwitness audit --split dev --pair d01-f0 --cmd "python -m base64"
```

退出码依次为 **1、0**。前者忽略 stdin，只报告相同版本。后者把输入可逆编码，能区分 A、B，却增加了阅读成本。这两个极端说明 `clear` 只表示当前检查未命中。把“可区分”“能回答”“省 token”分开记。

## 第二天 · 将 41 行缩到 3 行

### 实验 3　导出一条应当失败的回归测试

```powershell
cutwitness audit --split dev --pair d01-f0 --filter rtk_log_ref --shrink --export-ci .local/worker
python -m pytest -q .local/worker/test_cutwitness_regression.py
cutwitness shrink --witness .local/worker/witness.json --filter field_aware_v1
```

退出码依次为 **1、1、0**。第一次 1 表示严格碰撞。第二次 1 来自生成用例的 `left != right` 断言。第三条用另一种策略重放原始对，输出 `no collision on replay`，不会改写旧测试或证明旧策略已修复。

打开 `.local/worker/witness.json`，只取 `reduction.attempts` 中 `accepted=true` 的记录，剩余行数应为 **21、11、6、3**。最后保留零基索引 `[38, 39, 40]`。手工逐一删行，删除末行会破坏真值差异，删除任一前行会触发防膨胀回退。分别对应拒绝原因 `oracle` 与 `clear`。完整推导见[架构走读](ARCHITECTURE_AND_WALKTHROUGH.md)。

## 第三天 · 从原始记录重算一个结论

### 实验 4　复核缩减结果和模型账本

```powershell
cutwitness bench-cpu --check --verify-minima
cutwitness bench-llm --check
python -c "
import json
with open('benchmarks/real_llm_results.json', encoding='utf-8') as f:
    rows = [r for r in json.load(f)['rows'] if r['filter'] == 'field_aware_v1']
total = sum(t['response']['usage']['total_tokens'] for r in rows for t in r['turns'])
good = sum(r['correct'] for r in rows)
print(len(rows), total, good, total / good, sum(len(r['turns']) - 1 for r in rows))
"
```

三条退出码均为 **0**。CPU 检查会重跑 184 对 × 6 个过滤器，核对记录和每个反例的单行最小性。它允许重现归档中的碰撞。7B 检查按固定题序复算 400 条首答，仅读取归档。

最后一条输出 `80 39089 50 781.78 0`。该组 80 道单侧题答对 50 道，每答对一道消耗 781.78 token，补读 0 次。配回 40 对后只有 20 对两侧全对。`head_tail` 为 19 对。按模板配对的 95% 区间为 **−12.5 至 +17.5 个百分点**，无法断言有提升。

**完成标准**　能用同一份证据解释三个现象。CPU 严格碰撞能证明某些判断信息已丢失。没有严格碰撞仍可能答错。多答对一对也可能落在抽样波动之内。继续核对[预注册协议](PROTOCOL.md)和[技术问答](INTERVIEW_PLAYBOOK.md)。
