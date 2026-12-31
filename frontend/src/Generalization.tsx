import {useEffect, useState} from 'react'
import {ChevronDown, ChartNoAxesCombined, Grid2X2, ScanSearch} from 'lucide-react'
import {data, percent} from './data'
import {num, range, strategies} from './v3'
import {keys, names, splits, answer, reasons, type Split} from './v4'
import {Blind,Recovery} from './Anchors'
import './Synthesis.css'
import './Generalization.css'

const {cpu,certificate,harms}=data.v4
const panels={matrix:'泛化矩阵',blind:'30 对盲测',harms:'误伤复盘',recovery:'7B 成本'}
const link='https://github.com/eason20050822/cutwitness/tree/v4-generalization-freeze'

function Curve({split}:{split:Split}){
  const [index,pick]=useState(16)
  const {curve,frontier}=cpu[split]
  const p=curve[index]
  const min=Math.floor(Math.min(...curve.map(p=>p.saving))*1000)/10-.1
  const max=Math.ceil(Math.max(...curve.map(p=>p.saving))*1000)/10+.1
  const x=(s:number)=>52+370*(100*s-min)/(max-min)
  const y=(n:number)=>165-144*n/p.flips
  const zero=curve.find(v=>!v.strict)
  const active=frontier.some(v=>v.visible===p.visible&&v.strict===p.strict)
  return <section className="v3-card v4-curve">
    <div className="v3-caption"><h2><ChartNoAxesCombined size={17}/>预算与前沿</h2><span>{splits[split]} · 17 档</span></div>
    <svg viewBox="0 0 460 211" className="v3-plot" role="img" aria-label="横轴为节省率，纵轴为严格碰撞率，连线为非支配点">
      {[0,.25,.5,.75,1].map(r=><g key={r}><path d={'M50 '+y(r*p.flips)+'H427'}/><text x="40" y={y(r*p.flips)+4} textAnchor="end">{r*100}%</text></g>)}
      {[0,1,2,3,4].map(i=><text key={i} x={52+370*i/4} y={185} textAnchor="middle">{(min+(max-min)*i/4).toFixed(1)}%</text>)}
      <text x={238} y={207} textAnchor="middle">节省率 →</text>
      <polyline points={frontier.map(v=>[x(v.saving),y(v.strict)].join(',')).join(' ')}/>
      {curve.map((v,i)=><circle key={v.limit} cx={x(v.saving)} cy={y(v.strict)} r={4.6}
        fill={frontier.some(q=>q.visible===v.visible&&q.strict===v.strict)?'#60dbc0':'#73778e'} onClick={()=>pick(i)}><title>+{v.limit} tok · {v.strict} 对碰撞</title></circle>)}
      <path className="v3-cross" d={'M50 '+y(p.strict)+'H'+x(p.saving)+'V165'}/>
      <circle className="v3-focus" cx={x(p.saving)} cy={y(p.strict)} r={6}/>
    </svg>
    <label className="v3-slider">增量上限<input type="range" min={0} max={64} step={4} value={p.limit} aria-label="v4 增量上限" onChange={e=>pick(Number(e.target.value)/4)}/><b>+{p.limit} tok</b></label>
    <div className="v3-picked"><div><small>严格碰撞</small><strong>{p.strict}/{p.flips}</strong></div><div><small>节省率</small><strong>{(p.saving*100).toFixed(2)}%</strong></div>
      <div><small>{active?'位于前沿':'被其他点支配'}</small><strong>{num(p.visible)} tok</strong></div></div>
    <p>{zero?'网格内首次零碰撞在 +'+zero.limit+' tok。':'全部预算仍有碰撞。'}固定成绩取 +64，滑动只回看已测点。</p>
  </section>
}

function Matrix({split}:{split:Split}){
  const [mode,setMode]=useState<'strict'|'saving'>('strict')
  const s=cpu[split].summary.cegis_generic_v2
  const prior=cpu[split].summary.cegis_auto_v1
  const [only,setOnly]=useState(!!s.strict)
  const list=cpu[split].items.filter(p=>p.kind==='flip'&&(!only||p.grade==='strict'))
  const [id,pick]=useState('')
  const p=list.find(x=>x.id===id)??list[0]
  return <>
    <div className="v4-grid">
      <section className="v3-card v4-matrix">
        <div className="v3-caption"><h2><Grid2X2 size={17}/>跨格式泛化矩阵</h2>
          <div className="s-switch">{(['strict','saving'] as const).map(k=><button key={k} onClick={()=>setMode(k)} aria-pressed={mode===k}>{k==='strict'?'碰撞数':'节省率'}</button>)}</div>
        </div>
        <div className="v4-heat">
          <div><small>压缩策略</small>{keys(splits).map(k=><a key={k} href={'#/v4/matrix/'+k} aria-current={k===split?'true':undefined}>{splits[k]}<small>{cpu[k].summary.cegis_generic_v2.flips} 对</small></a>)}</div>
          {keys(names).map(key=><div key={key}><span>{names[key]}</span>{keys(splits).map(k=>{
            const v=cpu[k].summary[key]
            const ratio=mode==='strict'?v.rate:v.saving
            const color=mode==='strict'&&v.strict?'255 137 123':'97 230 193'
            return <a key={k} href={'#/v4/matrix/'+k} aria-current={k===split?'true':undefined}
              style={{backgroundColor:'rgb('+color+' / '+(.055+.23*ratio)+')'}}
              title={names[key]+' · '+splits[k]+' · '+v.strict+'/'+v.flips+' · 节省 '+percent(v.saving)}>
              {mode==='strict'?v.strict:percent(v.saving)}</a>
          })}</div>)}
        </div>
        <div className="v4-result"><strong>{splits[split]} · {prior.strict} → {s.strict} <small>/ {s.flips} 对</small></strong><span>v4 节省 {(s.saving*100).toFixed(2)}%</span></div>
        <p>v4 碰撞率 95% CI {range(s.ci.rate)}%，节省率 {range(s.ci.saving)}%。碰撞只计翻转题，节省率含全部输出。{s.strict?'点击列切换数据集。':'零碰撞的重抽区间会退化，不代表总体风险为零。'}</p>
      </section>
      <Curve key={split} split={split}/>
    </div>
    <section className="v3-card v4-detail">
      <div className="v3-caption"><h2><ScanSearch size={18}/>逐对检查 · 固定 64 tok</h2>
        <div className="v3-selects">
          <select aria-label="碰撞筛选" value={only?'bad':'all'} onChange={e=>{setOnly(e.target.value==='bad');pick('')}}>
            <option value="all">全部翻转题</option><option value="bad">仍碰撞 · {s.strict}</option>
          </select>
          <select aria-label="泛化样本" value={p?.id??''} disabled={!p} onChange={e=>pick(e.target.value)}>
            {list.map(i=><option key={i.id}>{i.id}</option>)}</select>
        </div>
      </div>
      {p?<><div className="v3-strip"><p className="v3-query">{p.question}</p><code>{p.before} → {p.grade}</code></div>
        <div className="v3-diff">{p.diff.map((ab,j)=>ab.map((text,i)=><div key={j+'-'+i}><b>{i?'B':'A'}</b><code>{text}</code></div>))}</div>
        <div className="v3-two">{p.views.map((text,i)=><div key={i}><div className="v3-strip">v4 压缩输出 {i?'B':'A'}</div><pre>{text}</pre></div>)}</div>
        {split==='new'&&<a className="v3-link" href={'#/v4/blind/'+p.id}>查看真实命令、事件与 7B 答案 →</a>}
      </>:<p>此批没有观察到严格碰撞。相同结论不能直接外推至其他日志。</p>}
    </section>
    <details className="v3-card"><summary>开发集留一格式验证 · {certificate.folds.length} 折 <ChevronDown size={16}/></summary>
      <p>80 对开发样本与 10 对语法探针。主体 × 状态在 {certificate.support.joint} 个格式族有效，无状态短行在 {certificate.support.untyped} 个格式族有效。候选至少要在两个族有效。此处的留出结果仍参与筛选。</p>
      {certificate.folds.map(f=><div className="v3-trial" key={f.held}><code>{f.held}</code><span>{f.held_ids.length} 对</span><span>{f.baseline} → {f.remaining}</span><span>{f.rules.join(' + ')}</span></div>)}
    </details>
  </>
}

function Harms({item}:{item?:string}){
  const failure=harms.find(h=>h.id+'-'+h.base===item)??harms[0]
  const first=harms.filter(h=>h.stage==='marked').length
  return <>
    <div className="v3-deck"><div><b>错误最早出现在哪一轮</b><p>相对未加标首答筛出 v3 丢掉的 {harms.length} 组。逐侧展示当时的证据和本次重跑，不能据此分离提示和注意力的因果效应。</p></div>
      <div><small>加标首答已错</small><strong>{first} 组</strong></div><div><small>续答才错</small><strong>{harms.length-first} 组</strong></div>
      <div><small>v4 保持全对</small><strong><em>{harms.filter(h=>h.sides.every(s=>s.current.anchor===s.truth)).length} / {harms.length}</em></strong></div>
    </div>
    <div className="v4-picks">{harms.map(h=><a key={h.id+h.base} aria-current={h===failure?'true':undefined} href={'#/v4/harms/'+h.id+'-'+h.base}>
      <code>{h.id}</code><small>{h.base==='head_tail'?'Head+Tail':'Context Mode'}</small><span>{h.stage==='marked'?'首答':'续答'}</span>
    </a>)}</div>
    <div className="v3-card v4-detail" key={failure.id+failure.base}>
      <div className="v3-caption"><h2>{failure.question}</h2><code>{strategies[failure.base]} · {failure.rule}</code></div>
      <div className="v3-two">{failure.sides.map((s,i)=><section className="v4-side" key={i}>
        <div className="v3-strip"><b>样本 {i?'B':'A'} · 真值 {answer(s.truth)}</b><span>目标 {failure.target}</span></div>
        <div className="v4-timeline">{[s.initial,s.marked,s.final,s.current.anchor].map((v,j)=><div key={j}>
          <small>{['未加标','v3 加标','v3 最终','v4 最终'][j]}</small><strong className={v===s.truth?'ok':'bad'}>{answer(v)}</strong>
        </div>)}</div>
        <p>原事件表 · 决定性记录</p>
        {s.evidence.map(e=><pre key={e.index}>L{e.index+1} · {e.shown?'原视图可见':'原视图隐藏'}{'\n'}{e.text}</pre>)}
        <p>v3 实际补回</p>
        {s.retrieved.length?s.retrieved.map(e=><pre key={e.index}>L{e.index+1} · {e.target?'同主体，非决定事件':'其他主体'}{'\n'}{e.text}</pre>):<pre>没有触发补读</pre>}
        <p>本次同题重跑 · v3 {answer(s.current.gate)} · v4 {answer(s.current.first)} → {answer(s.current.anchor)}</p>
        <pre>{reasons[s.current.reason]} {s.current.extra}</pre>
      </section>)}</div>
      <a className="v3-link" href={'#/v4/recovery/recovery/'+failure.id+'~'+failure.base}>核对这一组的模型请求与用量 →</a>
    </div>
  </>
}

export default function Generalization({tab,subset,item}:{tab?:string;subset?:string;item?:string}){
  const section=tab==='blind'||tab==='harms'||tab==='recovery'?tab:'matrix'
  const split=subset==='blind'||subset==='dev'||subset==='real'?subset:'new'
  useEffect(()=>{window.scrollTo(0,0)},[section])
  return <div className="synth v4">
    <div className="v3-head">
      <div><h1>跨格式泛化与锚定补读</h1><p>Study v4 <span>/</span> <a href={link} target="_blank" rel="noreferrer">冻结 8f102cb</a> <span>/</span> RTX 5060 · Qwen 7B</p></div>
      <div className="study-tabs" aria-label="v4 面板">{keys(panels).map(k=><a key={k} href={'#/v4/'+k} aria-current={k===section?'page':undefined}>{panels[k]}</a>)}</div>
    </div>
    {section==='matrix'?<Matrix key={split} split={split}/>:section==='harms'?<Harms item={subset}/>:section==='blind'?<Blind id={subset} arm={item}/>:<Recovery subset={subset} item={item}/>}
  </div>
}
