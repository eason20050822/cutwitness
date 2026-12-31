import { useState } from 'react'
import { ArrowDown, ChevronDown, ChevronLeft, ChevronRight, Cpu, Search } from 'lucide-react'
import {
  Bar, BarChart, CartesianGrid, ErrorBar, Funnel, FunnelChart, ResponsiveContainer, Scatter, ScatterChart,
  Tooltip, XAxis, YAxis, usePlotArea, useXAxisScale, useYAxisScale,
} from 'recharts'
import { data, labels, percent, type Arm, type Trial } from './data'
import './Lab.css'
import Study from './Study'

const { summary, rows, resamples } = data.llm
const questions = new Map(data.samples.map(s => [s.id, s.question]))
const arms: Arm[] = ['identity', 'head_tail', 'rtk_log_ref', 'context_mode_ref', 'field_aware_v1']
const compact: Record<Arm, string> = {
  identity: labels.identity, head_tail: labels.head_tail, rtk_log_ref: 'RTK Ref',
  context_mode_ref: 'Ctx Ref', field_aware_v1: 'Field',
}
const color: Record<Arm, string> = {
  identity: '#8f9eb7', head_tail: '#61b5ff', rtk_log_ref: '#f3b875',
  context_mode_ref: '#57dbc0', field_aware_v1: '#ac9bff',
}
const metrics = {
  exact: '成对全对率', first_exact: '首答成对全对率', raw_exact: '忽略超限全对率',
  invariant_break: '不变对误翻率', wrong_assertion: '错误断言率', p95_ms: 'P95 时延',
}
type Metric = keyof typeof metrics
const dots = arms.flatMap(arm => {
  const cost = summary[arm].tokens_per_correct
  return cost === null ? [] : [{ arm, cost, exact: summary[arm].exact }]
})
const frontier = dots.filter(p => !dots.some(q =>
  q.cost <= p.cost && q.exact >= p.exact && (q.cost < p.cost || q.exact > p.exact)
)).sort((a, b) => a.cost - b.cost)
const rates = dots.map(p => p.exact)
const rateDomain: [number, number] = rates.length ? [
  Math.max(0, (Math.floor(Math.min(...rates) * 20) - 1) / 20),
  Math.min(1, (Math.ceil(Math.max(...rates) * 20) + 1) / 20),
] : [0, 1]
const barMargin = { top: 5, right: 56, bottom: 4, left: 0 }
const signed = (n: number) => (n > 0 ? '+' : '') + (n * 100).toFixed(1)
const pct = (n: number) => Math.round(n * 100) + '%'
const axis = { tick: { fill: '#959eb0', fontSize: 11 }, tickLine: false, axisLine: false }
const number = (n: number) => n.toLocaleString('en-US', { maximumFractionDigits: 1 })

// Keep labels away from both neighboring points and the plot boundary on narrow screens.
function PlotLabels() {
  const box = usePlotArea(), x = useXAxisScale(), y = useYAxisScale()
  if (!box || !x || !y) return null
  const points = dots.map(p => ({ ...p, cx: x(p.cost) ?? 0, cy: y(p.exact) ?? 0 }))
  const occupied = points.map(p => ({ x: p.cx, y: p.cy, r: 10 }))
  return <g pointerEvents="none">
    <polyline stroke="#57dbc0" opacity=".72" strokeDasharray="4 4" fill="none"
      points={frontier.map(p => x(p.cost) + ',' + y(p.exact)).join(' ')} />
    {points.map(p => {
      const radius = Math.max(compact[p.arm].length * 3.6, 19)
      for (const dy of [-21, 21, 0, -42, 42, -63, 63]) {
        for (const dx of [0, radius + 15, -radius - 15]) {
          const tx = Math.min(box.x + box.width - radius, Math.max(box.x + radius, p.cx + dx))
          const ty = p.cy + dy
          if (ty < box.y - 4 || ty > box.y + box.height - 4) continue
          if (occupied.some(o => Math.abs(tx - o.x) < o.r + radius + 2 && Math.abs(ty - o.y) < 19)) continue
          occupied.push({ x: tx, y: ty, r: radius })
          return <g key={p.arm}>
            {(dx !== 0 || Math.abs(dy) > 22) && <line x1={p.cx} y1={p.cy} x2={tx} y2={ty} stroke={color[p.arm]} opacity=".5" />}
            <text x={tx} y={ty + 4} fill={color[p.arm]} fontSize={11} fontWeight={600}
              textAnchor="middle" stroke="#13161d" strokeWidth={4} paintOrder="stroke">{compact[p.arm]}</text>
          </g>
        }
      }
      return null
    })}
  </g>
}

function Charts({ arm, choose }: { arm: Arm; choose: (next: Arm) => void }) {
  const [metric, setMetric] = useState<Metric>('exact')
  const duration = metric === 'p95_ms'
  const scores = arms.map(key => {
    const s = summary[key]
    return { arm: key, value: s[metric], errors: [s.exact - s.ci[0], s.ci[1] - s.exact] }
  })
  return <div className="lab-charts">
    <section className="lab-panel">
      <div className="lab-title"><h2>成本与成对全对率</h2><span className="lab-frontier">非支配解</span></div>
      <div className="lab-chart">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 13, right: 15, bottom: 4, left: 1 }}>
            <CartesianGrid stroke="#2b303b" strokeDasharray="3 5" />
            <XAxis {...axis} type="number" dataKey="cost" tickFormatter={number} tickCount={5} height={23} />
            <YAxis {...axis} type="number" dataKey="exact" tickFormatter={pct} domain={rateDomain} tickCount={6} width={40} />
            <PlotLabels />
            <Tooltip cursor={{ stroke: '#505769', strokeDasharray: '4 4' }} content={({ active, payload }) => {
              const point: typeof dots[number] | undefined = payload?.[0]?.payload
              return active && point ? <div className="lab-tip">{point.arm}<br />
                {number(point.cost)} token · {percent(point.exact)}</div> : null
            }} />
            <Scatter data={dots} isAnimationActive={false} shape={({ cx, cy, index }) => {
              const key = dots[index].arm
              return <g className="lab-dot" onClick={() => choose(key)}>
                <circle cx={cx} cy={cy} r={11} fill={color[key]} fillOpacity={arm === key ? .22 : .05}
                  stroke={frontier.some(p => p.arm === key) ? '#57dbc0' : 'none'} />
                <circle cx={cx} cy={cy} r={5} fill={color[key]} />
              </g>
            }} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
      <p className="lab-note">横轴为总 token ÷ 答对题数，纵轴为成对全对率。左上更优。</p>
    </section>
    <section className="lab-panel">
      <div className="lab-title">
        <h2>策略对比</h2>
        <select aria-label="对比指标" value={metric} onChange={e => setMetric(e.target.value as Metric)}>
          {Object.entries(metrics).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
        </select>
      </div>
      <div className="lab-chart">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={scores} layout="vertical" margin={barMargin}>
            <CartesianGrid horizontal={false} stroke="#2b303b" strokeDasharray="3 5" />
            <XAxis {...axis} type="number" domain={duration ? [0, 'auto'] : [0, 1]}
              tickFormatter={duration ? number : pct} tickCount={5} height={23} />
            <YAxis {...axis} type="category" dataKey="arm" tickFormatter={(key: Arm) => compact[key]} width={63} />
            <Tooltip cursor={{ fill: '#ffffff06' }} content={({ active, payload }) => {
              const bar: typeof scores[number] | undefined = payload?.[0]?.payload
              return active && bar ? <div className="lab-tip">{bar.arm}<br />
                {duration ? number(bar.value) + ' ms' : percent(bar.value)}
                {metric === 'exact' && ' · 95% CI ' + summary[bar.arm].ci.map(percent).join(' – ')}</div> : null
            }} />
            <Bar dataKey="value" barSize={17} isAnimationActive={false} shape={({ x, y, width, height, index, parentViewBox }) => {
              const score = scores[index]
              const trackWidth = parentViewBox.width - barMargin.right - x
              return <g className="lab-dot" onClick={() => choose(score.arm)}>
                <rect x={x} y={y} width={trackWidth} height={height} fill="#1e222d" rx={3} />
                <rect x={x} y={y} width={width} height={height} fill={color[score.arm]} opacity={arm === score.arm ? 1 : .72} rx={3} />
                <text x={x + trackWidth + 9} y={y + height/2 + 4} fill="#dadfea" fontSize={11}>
                  {duration ? number(score.value) : percent(score.value)}
                </text>
              </g>
            }}>
              {metric === 'exact' && <ErrorBar dataKey="errors" direction="x" stroke="#f1f3f8" strokeWidth={1.5} width={4} isAnimationActive={false}/>}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="lab-note">{metric === 'exact'
        ? '每组 ' + summary[arm].pairs + ' 对，按模板重采样 ' + number(resamples) + ' 次。白线为 95% 置信区间。'
        : duration ? '每题端到端时延 P95，单位毫秒，含首答与可能的补读。'
          : metrics[metric] + '。全文不限额，RTK 与 Context Mode 使用参考实现。'}</p>
    </section>
  </div>
}

function Recovery({ arm }: { arm: Arm }) {
  const s = summary[arm], [low, high] = s.delta_ci
  const stages = [
    { name: '首答请求', value: s.n, fill: '#a99afa' },
    { name: '发起补读', value: s.reads, fill: '#61b5ff' },
    { name: '补读后答对', value: s.transitions.wrong_right ?? 0, fill: '#57dbc0' },
  ]
  return <section className="lab-panel lab-recovery">
    <div>
      <h2>首答与补读 <code>{arm}</code></h2>
      <div className="lab-flow">
        <div className="lab-funnel" aria-hidden="true">
          <ResponsiveContainer width="100%" height="100%">
            <FunnelChart margin={{ top: 0, bottom: 0, left: 0, right: 0 }}>
              <Funnel data={stages} dataKey="value" stroke="#13161d" isAnimationActive={false} />
            </FunnelChart>
          </ResponsiveContainer>
        </div>
        {stages.map(({ name, value }, i) => <div key={name} className="lab-stage">
          <span>{i > 0 && <ArrowDown size={13} />}{name}</span>
          {value === 0 && <i/>}
          <b>{value}</b>
        </div>)}
      </div>
        <p className="lab-note">首答正确 {s.initial_correct} 题，最终正确 {s.correct} 题。{s.reads === 0 && '未触发补读，无法估计收益。'}</p>
    </div>
    <div>
      <h2>相对首尾截断 <code>Δ Pair EM</code></h2>
      <div className="lab-delta">
        <strong>{signed(s.delta)} pp</strong>
        <span>95% CI [{signed(low)}, {signed(high)}]</span>
      </div>
      <p className="lab-note">
        {arm === 'identity' ? '全文不受首屏限额约束，仅作参照。' : arm === 'head_tail' ? '当前为同预算基线。' :
          low > 0 ? '区间下界大于零，该组有提升。' : high < 0 ? '区间上界小于零，该组表现更差。' :
            '区间包含零，未证明显著优于基线。'}
      </p>
    </div>
    <dl>{[
      ['错误断言率', percent(s.wrong_assertion)], ['不变对误翻率', percent(s.invariant_break)],
      ['原文也答错', s.full_also_wrong + ' 题'], ['首屏超限', s.over_budget + ' 题'],
      ['P95 时延', number(s.p95_ms) + ' ms'], ['总 token', number(s.tokens)],
    ].map(([k, value]) => <div key={k}><dt>{k}</dt><dd>{value}</dd></div>)}</dl>
  </section>
}

const answer = (value: boolean | null) => value === null ? '无效' : value ? 'YES' : 'NO'

function Entry({ row }: { row: Trial }) {
  return <details className="lab-entry">
    <summary>
      <code><ChevronDown size={14}/>{row.id} · {row.side.toUpperCase()}</code>
      <span>{questions.get(row.id)}</span>
      <b>{answer(row.truth)}</b><b className={row.correct ? 'lab-good' : 'lab-bad'}>
        {row.over_budget ? '超限' : answer(row.answer)}
      </b>
      <b>{number(row.tokens)}</b><b>{number(row.elapsed_ms)}</b>
    </summary>
    <div className="lab-inspect">
      <p>{row.kind === 'flip' ? '翻转对' : '不变对'} · {row.cold ? '冷请求' : '热请求'} · 首屏 {row.view_tokens} token · 补读 {row.read_tokens} token · 终答 {answer(row.answer)}</p>
      {row.turns.map((t, i) => <div className="lab-turn" key={i}>
        <h3>{i ? '补读' : '首答'} · {number(t.elapsed_ms)} ms</h3>
        <p>输入 {t.response.usage.prompt_tokens} + 输出 {t.response.usage.completion_tokens} = {t.response.usage.total_tokens} token</p>
        <pre>{t.response.choices[0].message.content}</pre>
        <details><summary>输入消息与原始响应 JSON</summary>
          <pre>{JSON.stringify(t, null, 2)}</pre>
        </details>
      </div>)}
    </div>
  </details>
}

const pageSize = 8
function Ledger({ arm }: { arm: Arm }) {
  const [query, setQuery] = useState(''), [mode, setMode] = useState('all'), [page, setPage] = useState(0)
  const matches = rows.filter(r => r.filter === arm &&
    (mode === 'all' || (mode === 'wrong' && !r.correct) || (mode === 'read' && r.turns.length > 1) ||
      (mode === 'over' && r.over_budget)) &&
    (r.id + ' ' + questions.get(r.id)).toLowerCase().includes(query.toLowerCase().trim()))
  const pages = Math.max(1, Math.ceil(matches.length / pageSize))
  return <section className="lab-panel lab-ledger">
    <div className="lab-title">
      <h2>逐题账本 <code>{matches.length} / {summary[arm].n}</code></h2>
      <div className="lab-tools">
        <label><Search size={14}/><input aria-label="检索题目" type="search" value={query} placeholder="样本 ID 或题目"
          onChange={e => { setPage(0); setQuery(e.target.value) }}/></label>
        <select value={mode} aria-label="筛选记录" onChange={e => { setPage(0); setMode(e.target.value) }}>
          <option value="all">全部记录</option><option value="wrong">未通过</option>
          <option value="read">触发补读</option><option value="over">预算超限</option>
        </select>
      </div>
    </div>
    <div className="lab-columns"><span>样本</span><span>问题</span><span>真值</span><span>终答</span><span>Token</span><span>时延 ms</span></div>
    {matches.slice(page*pageSize, (page+1)*pageSize).map(row => <Entry key={row.id+row.side} row={row}/>)}
    {!matches.length && <div className="lab-empty">没有匹配记录</div>}
    <div className="lab-pages">
      <button aria-label="上一页" disabled={!page} onClick={() => setPage(page-1)}><ChevronLeft size={16}/></button>
      <span>{page+1} / {pages}</span>
      <button aria-label="下一页" disabled={page+1 >= pages} onClick={() => setPage(page+1)}><ChevronRight size={16}/></button>
    </div>
  </section>
}

export default function Lab({study,strategy,caseId}:{study?:string;strategy?:string;caseId?:string}) {
  const [arm, choose] = useState<Arm>('field_aware_v1')
  const version = study === 'real' || study === 'recovery' ? study : 'v1'
  const archive = version==='v1' ? data.llm : data.v2[version]
  const info = archive.server
  return <div className="lab">
    <div className="lab-head">
      <div>
        <h1>7B 实验室</h1>
        <p>{info.model} <span>{archive.rows.length} 次首答 · {archive.rows.filter(r => r.turns.length > 1).length} 次补读</span></p>
      </div>
      <details><summary><Cpu size={15}/>{info.device}<ChevronDown size={14}/></summary>
        <code>SHA256 {info.sha256}<br />启动 {number(info.startup_ms)} ms</code></details>
    </div>
    <div className="study-tabs" aria-label="实验版本">
      <a href="#/lab" aria-current={version==='v1'?'page':undefined}>v1 · 合成盲测</a>
      <a href="#/lab/real" aria-current={version==='real'?'page':undefined}>v2A · 工具实采</a>
      <a href="#/lab/recovery" aria-current={version==='recovery'?'page':undefined}>v2B · 宿主补读</a>
      <a href="#/synthesis/recovery">v3 · 选择性补读</a>
      <a href="#/v4/recovery/new">v4 · 锚定补读</a>
    </div>
    {version==='v1' ? <>
    <div className="lab-choices">
      {arms.map(key => <button type="button" key={key} data-arm={key} aria-pressed={arm === key} onClick={() => choose(key)}>
        <i style={{ background: color[key] }}/>{labels[key]}{key.endsWith('_ref') && ' Ref'}
        <b>{percent(summary[key].exact)}</b>
      </button>)}
    </div>
    <Charts arm={arm} choose={choose} />
    <Recovery arm={arm} />
    <Ledger key={arm} arm={arm} />
    </> : <Study key={[version,strategy,caseId].join('/')} kind={version} strategy={strategy} caseId={caseId}/>}
  </div>
}
