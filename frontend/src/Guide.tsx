import { useEffect, useState } from 'react'
import { Check, CircleAlert, Copy, FileCode2, GitPullRequest, SlidersHorizontal, Terminal } from 'lucide-react'
import { copyText } from './clipboard'
import { filters, type FilterName } from './data'
import './Guide.css'

const suites = {
  all: '全部场景', logs: '服务日志', ci: 'CI 构建', files: '文件与路径', jsonl: 'JSONL', real: '真实工具',
}
const examples = {
  Python: {
    file: 'filter.py',
    body: `import sys

rows = sys.stdin.buffer.read().splitlines()
count = sum(b"ERROR" in row for row in rows)
sys.stdout.buffer.write(str(count).encode() + b"\\n")`,
    command: 'python filter.py',
    build: '',
  },
  TypeScript: {
    file: 'filter.ts',
    body: String.raw`import { readFileSync } from 'node:fs'

const rows: string[] = readFileSync(0, 'utf8').split(/\r?\n/)
console.log(String(rows.filter(row => row.includes('ERROR')).length))`,
    command: 'node --experimental-strip-types filter.ts',
    build: '',
  },
  Rust: {
    file: 'filter.rs',
    body: `use std::io::{self, Read};

fn main() -> io::Result<()> {
    let mut text = String::new();
    io::stdin().read_to_string(&mut text)?;
    let n = text.lines().filter(|row| row.contains("ERROR")).count();
    println!("{n}");
    Ok(())
}`,
    command: './filter',
    build: 'rustc filter.rs\n',
  },
}
const languages = Object.keys(examples) as (keyof typeof examples)[]
const workflow = `name: Compression audit
on: [push, pull_request]
permissions:
  contents: read
jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.11"
      - run: pip install git+https://github.com/eason20050822/cutwitness.git@main
      - run: cutwitness audit --cmd "python filter.py" --suite logs --timeout 5 --junit-xml artifacts/audit.xml --github-annotations`
const install = `git clone https://github.com/eason20050822/cutwitness.git
cd cutwitness
python -m pip install -e ".[dev]"`
const verify = `cutwitness bench-cpu --check --verify-minima
cutwitness bench-llm --check
cutwitness bench-v2 --check
cutwitness bench-v3 --check
cutwitness bench-v4 --check
cutwitness export-demo --check`
const ownLogs = `cutwitness check-pair --a examples/worker-a.log --b examples/worker-b.log --question "Did worker=1002 ever emit ERROR?" --filter rtk_log_ref --shrink --export-ci artifacts/worker --report-html artifacts/worker/report.html --junit-xml artifacts/pair.xml --github-annotations`
const externalLogs = `cutwitness check-pair --a before.log --b after.log --stderr-a before.err --stderr-b after.err --exit-a 0 --exit-b 0 --question "Did the retry fail?" --cmd "python filter.py" --shrink --export-ci artifacts/retry`
const replay = `cutwitness shrink --witness cases/witness.json --filter rtk_log_ref
python -m pytest -q cases/test_cutwitness_regression.py`
const exits = [
  ['0', '无严格碰撞，警告不阻断'],
  ['1', '检出严格碰撞'],
  ['2', '参数无效'],
  ['3', '执行失败、超时或校验不符'],
  ['130', '用户中断'],
]

function Snippet({ title, code }: {title: string; code: string}) {
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (!message) return
    const timer = window.setTimeout(() => setMessage(''), 2000)
    return () => window.clearTimeout(timer)
  }, [message])
  useEffect(() => setMessage(''), [code])
  async function copy() {
    try {
      await copyText(code)
      setMessage('已复制')
    } catch {
      setMessage('请手动选取')
    }
  }
  return <div className="cg-snippet">
    <div>
      <span>{title}</span>
      <button type="button" onClick={copy} aria-live="polite" aria-label={'复制 ' + title}>
        {message === '已复制' ? <Check size={14} /> : <Copy size={14} />}{message || '复制'}
      </button>
    </div>
    <pre tabIndex={0}><code>{code}</code></pre>
  </div>
}

export default function Guide() {
  const [filter, setFilter] = useState<FilterName>('rtk_log_ref')
  const [suite, setSuite] = useState('all')
  const [exportCi, setExportCi] = useState(true)
  const [report, setReport] = useState(true)
  const [shrink, setShrink] = useState(true)
  const [junit, setJunit] = useState(false)
  const [annotations, setAnnotations] = useState(false)
  const [language, setLanguage] = useState<keyof typeof examples>('Python')
  const sample = examples[language]
  const audit = [
    'cutwitness audit --filter', filter, '--suite', suite, shrink && '--shrink',
    exportCi && '--export-ci cases', report && '--report-html report.html',
    junit && '--junit-xml artifacts/audit.xml', annotations && '--github-annotations',
  ].filter(Boolean).join(' ')
  const external = sample.build + 'cutwitness audit --cmd "' + sample.command
    + '" --split dev --pair d01-f0 --timeout 5 --shrink'
  return <div className="cg-root">
    <h1>CLI 与 CI</h1>
    <p>命令在本机终端执行。浏览器只生成命令和配置，不运行外部程序。</p>
    <div className="cg-columns">
      <div>
        <section>
          <h2><SlidersHorizontal size={17} />审计命令</h2>
          <div className="cg-fields">
            <label>过滤器<select value={filter} onChange={e => setFilter(e.target.value as FilterName)}>
              {filters.map(name => <option key={name}>{name}</option>)}
            </select></label>
            <label>样本集<select value={suite} onChange={e => setSuite(e.target.value)}>
              {Object.entries(suites).map(([key, value]) => <option key={key} value={key}>{value}</option>)}
            </select></label>
          </div>
          <div className="cg-opts">
            <label><input type="checkbox" checked={shrink} onChange={e => {
              setShrink(e.target.checked)
              if (!e.target.checked) setExportCi(false)
            }} />同步缩减</label>
            <label><input type="checkbox" checked={exportCi} onChange={e => {
              setExportCi(e.target.checked)
              if (e.target.checked) setShrink(true)
            }} />导出回归用例</label>
            <label><input type="checkbox" checked={report} onChange={e => setReport(e.target.checked)} />HTML 报告</label>
            <label><input type="checkbox" checked={junit} onChange={e => setJunit(e.target.checked)} />JUnit XML</label>
            <label><input type="checkbox" checked={annotations} onChange={e => setAnnotations(e.target.checked)} />GitHub 注释</label>
          </div>
          <Snippet title="audit" code={audit} />
          <p>默认读取盲测集，all 同时包含实采。导出时仅为严格碰撞和去句柄碰撞生成用例，并自动缩减。建议每次使用空目录。</p>
        </section>
        <section>
          <h2><FileCode2 size={17} />外部过滤器</h2>
          <p>进程从 stdin 读取 UTF-8 原文。CutWitness 对比 stdout、stderr 与退出码。单次调用默认限时 5 秒，缩减过程中会重复执行。只接入可信、无副作用的命令。</p>
          <div className="cg-langs">{languages.map(key =>
            <button type="button" key={key} aria-pressed={key === language} onClick={() => setLanguage(key)}>{key}</button>)}
          </div>
          <Snippet title={sample.file} code={sample.body} />
          <Snippet title="audit --cmd" code={external} />
          <p>将代码保存为 {sample.file}，在同一目录执行。{language === 'TypeScript' && '使用支持类型擦除的 Node.js 运行。'}
            示例只统计 ERROR 行数，丢失机器编号。两侧都返回 40，预期审计退出码为 1。</p>
        </section>
        <section>
          <h2><Terminal size={17} />最小反例回放</h2>
          <p>先导出开发集的固定反例。第一条命令会返回 1，之后可单独复跑。原过滤器仍丢失证据时，pytest 应失败。</p>
          <Snippet title="导出固定反例" code="cutwitness audit --split dev --pair d01-f0 --filter rtk_log_ref --export-ci cases" />
          <Snippet title="shrink / pytest" code={replay} />
        </section>
      </div>
      <div>
        <section>
          <h2><Terminal size={17} />本地安装</h2>
          <p>Python 3.10+ · 在独立虚拟环境中安装。CPU 审计和已有推理档案的校验都不加载模型。</p>
          <Snippet title="安装" code={install} />
          <Snippet title="校验归档" code={verify} />
        </section>
        <section>
          <h2><FileCode2 size={17}/>自己的日志 · BYOL</h2>
          <p>在仓库根目录复现 41 行缩到 3 行的反例。两份日志的最后一行归属不同，分组后输出相同。退出码为 1，打开 artifacts/worker/report.html 查看差异。</p>
          <Snippet title="check-pair" code={ownLogs} />
          <p>换成自己的 UTF-8 文件和外部程序。原始 stderr、退出码单独保留，任一不同都能区分两侧。缩减只保证原文仍有差异，业务真值需人工核对。</p>
          <Snippet title="check-pair 外部命令" code={externalLogs} />
          <p>--export-ci 同时保存原文、缩减轨迹、pytest 和离线报告。日志可能含敏感字段，分享前先脱敏。</p>
        </section>
        <section>
          <h2><Terminal size={17} />合成保留规则</h2>
          <p>从开发集拟合，或传入自己的 witness.json。预算单位为每条可见输出平均新增的 Qwen token。未修完返回 1，已修样本的回归测试和剩余清单会照常写出。</p>
          <Snippet title="synthesize" code={'cutwitness synthesize --filter rtk_log_ref --split dev --max-extra-tokens 15 --output repair\ncutwitness audit --filter rtk_log_ref --patch repair/patch.json --split dev\npython -m pytest -q repair'} />
          <Snippet title="自带反例" code="cutwitness synthesize --filter rtk_log_ref --witness artifacts/worker/witness.json --output local-repair" />
          <p>多个反例重复传 --witness。外部命令需要显式传 --cmd，配置不携带可执行命令。分享前请检查导出目录中的原始日志与命令。</p>
          <Snippet title="apply" code={'cutwitness apply --filter rtk_log_ref --patch local-repair/patch.json --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?"'} />
          <p>省略 --input 即从 stdin 读。apply 只输出过滤结果，透传过滤器的 stderr 和退出码。</p>
          <Snippet title="gate" code={'cutwitness gate --filter rtk_log_ref --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?"'} />
          <p>v4 在开发集上重新合成跨格式规则。给定首答后，可以单独看门控选择的原行、行号与跳过原因。两条路径独立运行。</p>
          <Snippet title="跨格式规则" code={'cutwitness synthesize --generic --filter rtk_log_ref --output generic\ncutwitness apply --filter cegis_generic_v2 --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?"'} />
          <Snippet title="锚定补读" code={'cutwitness gate --anchored --first NO --filter rtk_log_ref --input examples/worker-b.log --question "Did worker=1002 ever emit ERROR?"'} />
          <p>查看 [H] / [L]、命中的原文行和补读 token。行号从 0 开始。该命令不调用模型。</p>
        </section>
        <section>
          <h2><CircleAlert size={17} />退出码</h2>
          <dl>{exits.map(([code, meaning]) => <div key={code}><dt>{code}</dt><dd>{meaning}</dd></div>)}</dl>
        </section>
        <section>
          <h2><GitPullRequest size={17} />GitHub Actions</h2>
          <p>在目标仓库根目录提供 filter.py，或将最后一行替换为实际入口。严格碰撞返回 1，检查失败。示例计数器会触发阻断。</p>
          <Snippet title=".github/workflows/audit.yml" code={workflow} />
        </section>
      </div>
    </div>
  </div>
}
