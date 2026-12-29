import { useState } from 'react'
import { ArrowUpRight, ChevronLeft, ChevronRight, Database, Layers3, Search, X } from 'lucide-react'
import { data, filters, labels, percent, type FilterName, type Grade } from './data'
import './Matrix.css'

type Split = 'blind' | 'real'
type OpenCase = (id: string, filter: FilterName) => void
const splits = ['blind', 'real'] as const
const sets = { blind: '合成盲测', real: '工具实采' }
const grades: Record<Grade, string> = {
  strict: '严格碰撞', canonical: '去句柄碰撞', invariant_break: '不变对漂移', clear: '无告警',
}
const order = Object.keys(grades) as Grade[]
const sources: Record<string, string> = {
  jsonl: 'JSONL', logs: '服务日志', ci: 'CI 构建', files: '文件与路径',
}
const pageSize = 10

function Table({ split, active, choose, showRatio }: {
  split: Split; active: FilterName | null; choose: (name: FilterName) => void; showRatio: boolean
}) {
  const { pairs, flips } = data.matrix[split].identity
  const invariants = pairs - flips
  const Icon = split === 'blind' ? Layers3 : Database
  const metric = showRatio ? '压缩比' : '节省率'
  return <section className="mx-card" aria-label={sets[split]}>
    <header>
      <Icon size={17} />
      <h2>{sets[split]}</h2>
      <span>{pairs} 对</span>
      <small>{flips} 翻转{invariants > 0 && ' · ' + invariants + ' 不变'}</small>
    </header>
    <div className="mx-grid mx-head">
      <span>过滤器</span><span>严格碰撞</span><span>去句柄</span>
      <span>漂移</span><span>{metric}</span><span>缩减倍率</span>
    </div>
    {filters.map(name => {
      const cell = data.matrix[split][name]
      const strict = cell.strict / flips
      return <button type="button" key={name} className="mx-grid mx-row"
        aria-pressed={name === active} onClick={() => choose(name)}
        aria-label={sets[split] + ' ' + name + ' 查看样本'}>
        <span className="mx-name">{labels[name]}
          {name.endsWith('_ref') && <em>REF</em>}
        </span>
        <span className={strict ? 'mx-alert' : ''} data-label="严格碰撞"
          title={cell.strict + ' / ' + flips}>
          <i style={{width: percent(strict)}} />{percent(strict)}
        </span>
        <span data-label="去句柄" title={cell.canonical + ' / ' + flips}>{percent(cell.canonical / flips)}</span>
        <span data-label="漂移">{invariants ? cell.drift + '/' + invariants : '—'}</span>
        <span data-label={metric} className="mx-saving">{percent(showRatio ? 1 - cell.saved : cell.saved)}</span>
        <span data-label="缩减倍率">{cell.shrink == null ? '—' : cell.shrink.toFixed(1) + '×'}</span>
      </button>
    })}
  </section>
}

export default function Matrix({ openCase }: {openCase: OpenCase}) {
  const [split, setSplit] = useState<Split>('blind')
  const [filter, setFilter] = useState<FilterName>('rtk_log_ref')
  const [showRatio, setShowRatio] = useState(false)
  const [status, setStatus] = useState('all')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const needle = query.trim().toLowerCase()
  const rows = data.samples.filter(s => s.split === split
    && (status === 'all' || s.runs[filter].grade === status)
    && [s.id, s.question, s.suite, s.source, sources[s.suite]].join(' ').toLowerCase().includes(needle)
  ).sort((a, b) => order.indexOf(a.runs[filter].grade) - order.indexOf(b.runs[filter].grade))
  const pages = Math.ceil(rows.length / pageSize)

  function choose(dataset: Split, name: FilterName) {
    setSplit(dataset)
    setFilter(name)
    setQuery('')
    setStatus('all')
    setPage(0)
  }
  return <div className="mx-root">
    <h1>审计矩阵</h1>
    <div className="mx-summary">
      <p>CPU 全量审计 · 选择表中任一行，查看该过滤器的逐对结果。REF 表示源码参考实现。</p>
      <div className="mx-switch" role="group" aria-label="Token 指标">
        <button type="button" aria-pressed={!showRatio} onClick={() => setShowRatio(false)}>节省率</button>
        <button type="button" aria-pressed={showRatio} onClick={() => setShowRatio(true)}>压缩比</button>
      </div>
    </div>
    <div className="mx-tables">
      {splits.map(key => <Table key={key} split={key} active={key === split ? filter : null}
        showRatio={showRatio} choose={name => choose(key, name)} />)}
    </div>
    <p className="mx-info">碰撞率只计翻转对。漂移只计不变对的可见输出变化。压缩比按每对输出与输入的 Token 数之比取均值，节省率为 1 减去压缩比。缩减倍率为碰撞对原始行数与局部最小行数之比的均值。</p>
    <section className="mx-card" aria-label="样本明细">
      <div className="mx-tools">
        <div className="mx-switch">{splits.map(key => <button type="button" key={key} aria-pressed={split === key}
          onClick={() => choose(key, filter)}>{sets[key]}</button>)}</div>
        <select aria-label="筛选过滤器" value={filter} onChange={e => choose(split, e.target.value as FilterName)}>
          {filters.map(key => <option key={key}>{key}</option>)}
        </select>
        <select aria-label="筛选判定" value={status} onChange={e => {setStatus(e.target.value); setPage(0)}}>
          <option value="all">全部判定</option>
          {order.map(key => <option key={key} value={key}>{grades[key]}</option>)}
        </select>
        <label className="mx-search"><Search size={15} />
          <input type="text" aria-label="搜索样本" placeholder="ID、来源或问题" value={query}
            onChange={e => {setQuery(e.target.value); setPage(0)}} />
          {query && <button type="button" aria-label="清空搜索" onClick={() => {setQuery(''); setPage(0)}}><X size={14} /></button>}
        </label>
      </div>
      {rows.slice(page * pageSize, (page + 1) * pageSize).map(s => {
        const run = s.runs[filter]
        const last = run.frames[run.frames.length - 1]!
        return <button type="button" className="mx-sample" key={s.id} onClick={() => openCase(s.id, filter)}>
          <span className="mx-id">{s.id}</span>
          <span className="mx-detail">{s.question}
            <small>{s.source || sources[s.suite] || s.suite} · {s.kind === 'flip' ? '翻转对' : '不变对'}</small>
          </span>
          <span className="mx-lines">{s.input[0].length} {run.frames.length > 1 && '→ ' + last.kept.length} 行</span>
          <span className={'mx-grade mx-' + run.grade}>{grades[run.grade]}</span>
          <ArrowUpRight size={16} />
        </button>
      })}
      {!rows.length && <div className="mx-empty">没有符合条件的样本。<button type="button" onClick={() => choose(split, filter)}>重置筛选</button></div>}
      <footer>
        <span aria-live="polite">共 {rows.length} 对</span>
        <button type="button" aria-label="上一页" disabled={!page} onClick={() => setPage(page-1)}><ChevronLeft size={16} /></button>
        <span>{pages ? page+1 : 0} / {pages}</span>
        <button type="button" aria-label="下一页" disabled={page+1 >= pages} onClick={() => setPage(page+1)}><ChevronRight size={16} /></button>
      </footer>
    </section>
  </div>
}
