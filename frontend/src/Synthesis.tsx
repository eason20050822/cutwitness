import {useState} from 'react'
import {ArrowRight, Check, ChevronDown, Download, GitBranch, SlidersHorizontal} from 'lucide-react'
import {data,percent} from './data'
import {cpuArms,num,range,type Point,type Split} from './v3'
import Recovery from './Recovery'
import './Synthesis.css'

const {certificate:c,transitions,cpu}=data.v3
const sets:Record<Split,string>={dev:'开发集',blind:'合成盲测',real:'工具实采'}
const names:Record<string,string>={state:'服务状态',exit:'退出码',result:'任务结果','@verdict':'状态词',request_id:'请求标识','@http':'HTTP 状态码','@mode':'文件模式','@path':'路径'}
const countPct=(x:number)=>(x*100).toFixed(2)+'%'
const tag='https://github.com/eason20050822/cutwitness/tree/v3-study-freeze'

function Delta({a,b}:{a:string;b:string}){
  let left=0,right=0
  const n=Math.min(a.length,b.length)
  while(left<n&&a[left]===b[left])left++
  while(right<n-left&&a[a.length-right-1]===b[b.length-right-1])right++
  const end=a.length-right
  return <code>{a.slice(0,left)}<mark>{a.slice(left,end)}</mark>{a.slice(end)}</code>
}

function exportPatch(p:Point){
  const data={schema_id:'cutwitness/preservation-v1',base:c.base,rules:p.rules,limit:c.limit}
  const file=new Blob([JSON.stringify(data,null,2)+'\n'],{type:'application/json'})
  const href=URL.createObjectURL(file)
  const a=document.createElement('a')
  a.href=href
  a.download='patch.json'
  a.click()
  window.setTimeout(()=>URL.revokeObjectURL(href),2000)
}

function Frontier(){
  const points=c.pareto
  const [index,choose]=useState(points.length-1)
  const selected=points[index]
  const x=(p:Point)=>52+(p.saving-.835)/.025*462
  const y=(p:Point)=>208-p.rate/.9*184
  const plus=(v:number)=>v.toFixed(3).replace(/0+$/,'').replace(/\.$/,'')
  return <section className="v3-card v3-frontier">
    <div className="v3-caption"><h2><SlidersHorizontal size={17}/>Pareto 前沿</h2><small>{points.length} 个可选预算</small></div>
    <p>{c.search.order.length} 个候选按固定优先级枚举，复验了 {c.search.tested} 个子集。越靠右越省，越靠下碰撞越少。</p>
    <svg viewBox="0 0 540 255" className="v3-plot" role="img" aria-label="开发集严格碰撞率与 token 节省率的非支配前沿">
      {[0,30,60,90].map(v=><g key={v}>
        <path d={'M52 '+(208-v/90*184)+'h462'}/>
        <text x={43} y={212-v/90*184} textAnchor="end">{v}%</text></g>)}
      {[83.5,84,84.5,85,85.5,86].map((v,i)=><g key={v}>
        <path d={'M'+(52+462*i/5)+' 24v184'}/>
        <text x={52+462*i/5} y={228} textAnchor="middle">{v}%</text></g>)}
      <text x="52" y="13">严格碰撞率</text><text x="283" y="250" textAnchor="middle">Token 节省率</text>
      <polyline points={points.map(p=>x(p)+','+y(p)).join(' ')}/>
      <path className="v3-cross" d={'M52 '+y(selected)+'H'+x(selected)+'V208'}/>
      {points.map((p,i)=><g key={i} onClick={()=>choose(i)}>
        <circle cx={x(p)} cy={y(p)} r={8} fill="transparent"><title>{countPct(p.saving)} · {p.strict}/{c.flips}</title></circle>
        <circle cx={x(p)} cy={y(p)} r={3.5} className="v3-dot"/>
      </g>)}
      <circle cx={x(selected)} cy={y(selected)} r={7} className="v3-focus"/>
    </svg>
    <div className="v3-slider"><label htmlFor="budget">每条平均新增</label>
      <input type="range" id="budget" aria-label="前沿预算点" min={0} max={points.length-1} value={index}
        aria-valuetext={String(selected.extra_mean)+' tokens'} onChange={e=>choose(+e.target.value)}/>
      <b>+{plus(selected.extra_mean)} tok</b>
    </div>
    <div className="v3-picked" aria-live="polite">
      <div><small>严格碰撞</small><strong>{selected.strict}/{c.flips}</strong></div>
      <div><small>节省率</small><strong>{countPct(selected.saving)}</strong></div>
      <div><small>保留规则</small><strong>{selected.rules.length} 条</strong></div>
      <button type="button" className="cw-button primary" onClick={()=>exportPatch(selected)}><Download size={15}/>下载配置</button>
    </div>
    <div className="v3-keys">{selected.rules.length?selected.rules.map(k=><code key={k}>{k}</code>):<code>RTK 原样输出</code>}</div>
    <p>{index===points.length-1?'冻结点 · 用于后续 CPU 和 7B 验收。':'当前点仅在开发集复验，验收结果仍使用冻结点。'} 每侧硬上限 +{c.limit} token。</p>
    <details><summary>如何使用 patch.json <ChevronDown size={14}/></summary>
      <pre>cutwitness audit --filter rtk_log_ref --patch patch.json --split dev</pre>
    </details>
  </section>
}

function Rounds(){
  const [idx,set]=useState(0)
  const [caseIdx,select]=useState(0)
  const step=transitions[idx],example=step.examples[caseIdx]
  const next=c.path[idx+1],before=c.path[idx]
  return <div>
    <div className="v3-rounds" aria-label="合成轮次">
      {transitions.map((s,i)=><button type="button" key={s.key} aria-pressed={idx===i}
        aria-label={'第 '+(i+1)+' 轮 '+s.key} onClick={()=>{set(i);select(0)}}>
        <small>0{i+1}<span>−{s.examples.length} 对</span></small><code>{s.key}</code>
        <i style={{width:100*(1-c.path[i+1].strict/c.path[0].strict)+'%'}}/>
      </button>)}
    </div>
    <div className="v3-two">
      <section className="v3-card">
        <div className="v3-caption"><h2><GitBranch size={17}/>第 {idx+1} 轮 · {names[step.key]}</h2>
          <select value={caseIdx} aria-label="本轮修复的反例" onChange={e=>select(+e.target.value)}>
            {step.examples.map((s,i)=><option key={s.id} value={i}>{s.id}</option>)}
          </select></div>
        <p className="v3-query">{example.question}</p>
        <div className="v3-strip">ddmin · {example.attempts} 次尝试，剩 {example.kept.length} 行<span>差异原文</span></div>
        {example.diff.map((both,i)=><div key={i} className="v3-diff">{both.map((v,j)=>
          <div key={j}><b>{j?'B':'A'}</b><Delta a={v} b={both[1-j]}/></div>)}</div>)}
        <div className="v3-strip">提取候选 <code>{example.candidates.join(' · ')}</code></div>
        <div className="v3-change">
          <span>加入 <code>{step.key}</code></span>
          <strong>{before.strict}<ArrowRight size={16}/>{next.strict} 对</strong>
          <span>开发集共 +{num(step.delta)} token</span>
        </div>
        <div className="v3-strip">缩减例中新增的可见证据<span>按原始顺序</span></div>
        <div className="v3-diff">{example.kept_views.map((value,i)=><div key={i}><b>{i?'B':'A'}</b>
          <code>{value.slice(example.previous.length).trim()||'无新增字段'}</code></div>)}</div>
        <details><summary>查看加入前两侧相同的输出 <ChevronDown size={14}/></summary><pre>{example.previous}</pre></details>
        <details><summary>本轮候选与边际成本 <ChevronDown size={14}/></summary>
          {step.trials.map(trial=><div className="v3-trial" key={trial.key}><code>{trial.key}</code>
            <span>{trial.gain.length} 对</span><span>+{trial.delta} tok</span>
            <span>{trial.gain.length?num(trial.delta/trial.gain.length)+' tok/对':'无收益'}</span></div>)}
        </details>
      </section>
      <Frontier/>
    </div>
    <div className="v3-note"><Check size={16}/><span>贪心路径用了 {transitions.length} 条规则。子集复验后，{c.selected.rules.length} 条就能分开开发集全部翻转对。<a href="#/synthesis/cpu">查看泛化落差 →</a></span></div>
  </div>
}

function Audit({split,initial}:{split:Split;initial?:string}){
  const {summary,items}=cpu[split]
  const [kind,change]=useState('all')
  const filtered=items.filter(x=>kind==='all'||(kind==='fixed'?x.before==='strict'&&x.after==='clear':x.after==='strict'))
  const [selected,select]=useState(initial||items.find(r=>r.after==='strict')?.id||items[0].id)
  const current=filtered.find(t=>t.id===selected)??filtered[0]
  const auto=summary.cegis_auto_v1
  return <>
    <div className="v3-controls">
      <div className="study-tabs">{(Object.keys(sets) as Split[]).map(k=><a key={k} href={'#/synthesis/cpu/'+k}
        aria-current={k===split?'page':undefined}>{sets[k]} · {cpu[k].items.length}</a>)}</div>
      <p>{auto.flips} 对翻转 · {auto.pairs-auto.flips} 对不变 · 按{split==='real'?'工具与样本对':'模板'}聚类的 95% 区间</p>
    </div>
    <div className="v3-results">{Object.entries(cpuArms).map(([key,title])=>{
      const s=summary[key]
      return <section className="v3-card" key={key} data-cpu={key}>
        <h2>{title}</h2>
        <div className="v3-meter"><span>严格碰撞</span><b>{s.strict}/{s.flips}</b></div>
        <div className="v3-track"><i style={{width:percent(s.rate)}}/></div>
        <p>{percent(s.rate)} · {range(s.rate_ci)} %</p>
        <div className="v3-meter"><span>节省率</span><b>{countPct(s.saving)}</b></div>
        <div className="v3-track saved"><i style={{width:percent(s.saving)}}/></div>
        <p>{num(s.visible_tokens)} / {num(s.raw_tokens)} tok<br/>{range(s.saving_ci)} %</p>
      </section>
    })}</div>
    <div className="v3-note">碰撞率只统计翻转对，节省率按全部输出加总。可见内容不同仍可能答错。{split==='dev'?'开发集参与合成，区间不包含重新拟合的误差。':'留出集在 v1 / v2 已公开，本次合成没有读取。'}</div>
    <section className="v3-card">
      <div className="v3-caption"><h2>冻结补丁 · 逐对复验</h2><div className="v3-selects">
        <select value={kind} aria-label="筛选补丁效果" onChange={e=>change(e.target.value)}>
          <option value="all">全部样本</option><option value="failed">仍有碰撞</option><option value="fixed">已分开</option>
        </select>
        <select value={current?.id||''} aria-label="查看复验样本" onChange={e=>select(e.target.value)}>
          {filtered.map(item=><option key={item.id}>{item.id}</option>)}</select>
      </div></div>
      {!current?<p>没有匹配样本。</p>:<>
        <div className="v3-strip"><span>{current.question}</span><code>{current.before} → {current.after}</code></div>
        <div className="v3-diff">{current.change.map((diff,i)=>diff.map((line,j)=>
          <div key={i+'-'+j}><b>{j?'B':'A'}</b><Delta a={line} b={diff[1-j]}/></div>))}</div>
        <div className="v3-two">{current.views.map((v,i)=><div key={i}>
          <div className="v3-strip">补丁后输出 {i?'B':'A'}<span>{current.raw[i]} → {current.visible[i]} tok</span></div><pre>{v}</pre>
        </div>)}</div>
        {split!=='dev'&&<a className="v3-link" href={'#/scope/'+current.id+'/rtk_log_ref'}>回看原始 RTK 输出和缩减过程 →</a>}
      </>}
    </section>
  </>
}

export default function Synthesis({tab,subset,item}:{tab?:string;subset?:string;item?:string}){
  const section=tab==='cpu'||tab==='recovery'?tab:'rules'
  const split=subset==='dev'||subset==='real'?subset:'blind'
  return <div className="synth">
    <div className="v3-head">
      <div><h1>规则合成实验室</h1>
        <p>CEGIS · RTK Log Ref <span>/</span> <a href={tag} target="_blank" rel="noreferrer">v3 · 2d49f78</a></p>
      </div>
      <div className="study-tabs" aria-label="v3 面板">
        <a href="#/synthesis" aria-current={section==='rules'?'page':undefined}>规则与前沿</a>
        <a href="#/synthesis/cpu" aria-current={section==='cpu'?'page':undefined}>CPU 泛化</a>
        <a href="#/synthesis/recovery" aria-current={section==='recovery'?'page':undefined}>7B 补读账本</a>
        <a href="#/v4">v4 · 跨格式</a>
      </div>
    </div>
    {section==='rules'?<>
      <div className="v3-deck">
        <div><b>开发集修复 {c.path[0].strict} 对，盲测仍有 {cpu.blind.summary.cegis_auto_v1.strict} 对碰撞</b>
          <p>每轮选取修复一对所需 token 最少的字段。点选轮次查看最小反例，切换数据集检查补丁遗漏。</p></div>
        {(Object.keys(sets) as Split[]).map(k=>{
          const a=cpu[k].summary
          return <a href={'#/synthesis/cpu/'+k} key={k}><small>{sets[k]} · 严格碰撞</small>
            <strong>{a.rtk_log_ref.strict} → <em>{a.cegis_auto_v1.strict}</em> / {a.cegis_auto_v1.flips}</strong></a>
        })}
      </div>
      <Rounds/></>:section==='cpu'?<Audit key={split+(item||'')} split={split} initial={item}/>:<Recovery key={(subset||'')+(item||'')} subset={subset} item={item}/>}
  </div>
}
