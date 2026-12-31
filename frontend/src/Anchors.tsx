import {useState} from 'react'
import {ChevronDown, FileSearch, ReceiptText} from 'lucide-react'
import {data,percent} from './data'
import {num,pp,range,strategies,type Base,type Arm} from './v3'
import {answer,bases,keys,methods,populations,reasons,type Bounds,type Capture,type Population} from './v4'

const {llm,captures,bounds,cpu}=data.v4
const tools=[...new Set(captures.map(c=>c.tool))]
const records=llm.rows
const colors=['#8795b4','#b5a1fc','#63dcc1']
const policies=keys(methods)
const costKeys=['input_per_net','output_per_net','total_per_net','ms_per_net'] as const

function Details({title,value}:{title:string;value:unknown}){
  return <details><summary>{title}<ChevronDown size={15}/></summary><pre>{typeof value==='string'?value:JSON.stringify(value,null,2)}</pre></details>
}

const fmt=(ci:Bounds|null)=>ci?'['+ci.map(x=>x===null?'∞':num(x)).join(', ')+']':'无有限区间'

function Bills({split,arm}:{split:Population;arm:Arm}){
  const dataset=llm.summary[split]
  const group=dataset.comparisons[arm]
  const [field,setField]=useState<'input'|'ms'>('input')
  const max=Math.max(...policies.map(k=>group[k+'_vs_first'][field]),1)
  const base=group.host_vs_first
  const gap=group.anchor_vs_host
  return <>
    <section className="v3-card v4-bars">
      <div className="v3-caption"><h2><ReceiptText size={18}/>相对未加标首答 · {base.before}/{base.n} 组全对</h2>
        <div className="s-switch"><button aria-pressed={field==='input'} onClick={()=>setField('input')}>增量输入</button><button aria-pressed={field==='ms'} onClick={()=>setField('ms')}>热时延</button></div></div>
      {policies.map((m,i)=>{
        const b=group[m+'_vs_first']
        return <div className="v4-bar" key={m}><span>{methods[m]}</span>
          <div><i style={{width:Math.abs(b[field]/max)*100+'%',backgroundColor:colors[i]}}/></div>
          <code>{num(b[field])} {field==='input'?'tok':'ms'}</code><span>全对 {b.after}/{b.n}</span>
        </div>
      })}
      <p>v4 相对 v2 的全对率差 {pp(gap.delta)} 个百分点，95% CI {range(gap.ci.delta,true)}。输入差 {num(gap.input)} tok，95% CI {fmt(gap.ci.input)}。</p>
    </section>
    <div className="v4-bills">{policies.map((m,i)=>{
      const b=group[m+'_vs_first']
      const rows=records.filter(r=>r.split===split&&r.policy===(m==='gate'?'gate':'host')&&(arm==='pooled'||r.base===arm))
      const reads=rows.filter(r=>m==='anchor'?r.anchor.turn:r.turns.length>1).length
      return <section className="v3-card" key={m}>
        <div className="v3-caption"><h2 style={{color:colors[i]}}>{methods[m]}</h2><small>{reads} / {rows.length} 次补读</small></div>
        <strong>{percent(b.rate)}</strong><small> 全对 · {range(b.ci.rate)}%</small>
        <div className="v4-timeline">
          <div><small>救回</small><b className="ok">{b.gained}</b><small>{fmt(b.ci.gained)}</small></div>
          <div><small>误伤</small><b className={b.lost?'bad':''}>{b.lost}</b><small>{fmt(b.ci.lost)}</small></div>
          <div><small>净增</small><b>{b.net}</b><small>{fmt(b.ci.net)}</small></div>
        </div>
        <p>每净救回一组</p>
        {costKeys.map((k,j)=><div className="v4-line" key={k}><span>{['输入 tok','输出 tok','合计 tok','热时延 ms'][j]}</span>
          <code>{b[k]===null?'无定义':num(b[k])}</code></div>)}
        <details><summary>95% 区间与单侧误伤 <ChevronDown size={14}/></summary>
          <p>单侧改错 {b.single_lost} 题 {fmt(b.ci.single_lost)}，两侧同时答对才计一组。净增非正的抽样有 {num(b.nonpositive_draws)} / 5,000 次。</p>
          {costKeys.map((k,j)=><div key={k} className="v4-interval">
            <b>{['输入','输出','合计','毫秒'][j]}</b> {fmt(b.ci[k])}
            {!b.ci[k]&&arm==='pooled'&&<p>含失败的补充区间 {fmt(bounds[split][m][k])}</p>}
          </div>)}
          <p>输入增量 {fmt(b.ci.input)} · 输出增量 {fmt(b.ci.output)} · 热时延增量 {fmt(b.ci.ms)} ms</p>
        </details>
      </section>
    })}</div>
    <div className="v3-note">三种策略对同一未加标首答计净增。v3 有独立的加标首答。按题对配对重抽，实采先抽工具。主分析遇到非正净增就不报有限单价区间，补充区间把失败抽样记为 ∞。零误伤只描述本批。</div>
  </>
}

function Trials({split,id,base}:{split:Population;id:string;base:Base}){
  const rows=records.filter(r=>r.split===split&&r.id===id&&r.base===base)
  return <div className="v3-two" key={id+base}>{['a','b'].map(side=>{
    const h=rows.find(r=>r.side===side&&r.policy==='host')!
    const g=rows.find(r=>r.side===side&&r.policy==='gate')!
    const a=h.anchor
    const d=a.decision
    const price=a.turn?.response.usage
    return <section key={side} className="v4-side">
      <div className="v3-strip"><b>样本 {side.toUpperCase()} · 真值 {answer(h.truth)}</b><code>{h.strict?'原基座严格碰撞':'原基座无严格碰撞'}</code></div>
      <div className="v4-timeline">{[h.initial,h.answer,g.initial,g.answer,a.answer].map((v,j)=><div key={j}>
        <small>{['首答','v2','加标','v3','v4'][j]}</small><strong className={v===h.truth?'ok':'bad'}>{answer(v)}</strong>
      </div>)}</div>
      <div className="v3-strip"><b>{reasons[d.reason]}</b><span>补回 {d.tokens} tok · 追加输入 {num(price?.prompt_tokens??0)} tok</span></div>
      <p>锚点 <code>{d.query.entity||'未识别'}</code> · {d.query.order} · {d.query.actions.join(' / ')||'动作未知'} · 隐藏命中 {d.hidden_hits}</p>
      {d.extra&&<pre>{d.indices.map(i=>'L'+(i+1)).join(' · ')}{'\n'}{d.extra}</pre>}
      <Details title={'对照补读 · v2 '+h.read_tokens+' / v3 '+g.read_tokens+' tok'} value={'v2\n'+(h.extra||'跳过')+'\n\nv3\n'+(g.extra||'跳过')}/>
      <Details title="原始请求、回答与 usage" value={{sharedFirst:h.turns[0],v2:h.turns[1]??null,v3:g.turns,v4:a}}/>
    </section>
  })}</div>
}

function BaseChoice({base,choose}:{base:Base;choose:(v:Base)=>void}){
  return <select aria-label="逐例压缩基座" value={base} onChange={e=>choose(e.target.value as Base)}>
    {bases.map(k=><option key={k} value={k}>{strategies[k]}</option>)}
  </select>
}

export function Recovery({subset,item}:{subset?:string;item?:string}){
  const split=subset==='recovery'||subset==='real'?subset:'new'
  const [arm,set]=useState<Arm>('pooled')
  const [idx,b]=item?.split('~')??[]
  const base=bases.find(v=>v===b)??'rtk_log_ref'
  const entries=records.filter(r=>r.split===split&&r.policy==='host'&&r.side==='a'&&r.base===base).sort((a,b)=>a.id.localeCompare(b.id))
  const example=entries.find(e=>e.id===idx)??entries[0]
  const route=(id:string,filter:Base)=>{location.hash='/v4/recovery/'+split+'/'+id+'~'+filter}
  return <>
    <div className="v3-caption">
      <div className="study-tabs" aria-label="7B 样本集">{keys(populations).map(s=><a href={'#/v4/recovery/'+s} key={s} aria-current={s===split?'page':undefined}>{populations[s]}</a>)}</div>
      <select aria-label="成本统计范围" value={arm} onChange={e=>set(e.target.value as Arm)}>
        {keys(strategies).map(k=><option key={k} value={k}>{strategies[k]}</option>)}
      </select>
    </div>
    <Bills arm={arm} split={split}/>
    <section className="v3-card v4-detail">
      <div className="v3-caption"><h2><FileSearch size={17}/>逐例核账</h2><div className="v3-selects">
        <select aria-label="7B 核账样本" value={example.id} onChange={e=>route(e.target.value,base)}>{entries.map(e=><option key={e.id}>{e.id}</option>)}</select>
        <BaseChoice base={base} choose={v=>route(example.id,v)}/>
      </div></div>
      <p className="v3-query">{example.question}</p>
      <Trials id={example.id} split={split} base={base}/>
      {split==='new'&&<a className="v3-link" href={'#/v4/blind/'+example.id+'/'+base}>查看工具原始输出 →</a>}
    </section>
  </>
}

function hits(row:Capture){
  return bases.filter(base=>records.filter(r=>r.base===base&&r.id===row.id&&r.policy==='host'&&r.split==='new')
    .every(r=>r.anchor.answer===r.truth)).length
}

function Raw({current}:{current:Capture}){
  return <div className="v3-two" key={current.id}>{current.sides.map((s,i)=>{
    const target=s.events.find(e=>e.target)!
    const channel=s.stderr?'stderr':'stdout'
    const text=s[channel]
    return <section key={i} className="v4-side">
      <div className="v3-strip"><b>样本 {i?'B':'A'} · {answer(target.truth)}</b><span>{channel} · exit {s.exit} · {s.events.length} 条事件</span></div>
      <pre className="v4-raw">L{target.line+1} · {text.split(/\r?\n/)[target.line]}</pre>
      <Details title="stdout / stderr 原始文本" value={'stdout\n'+(s.stdout||'∅')+'\n\nstderr\n'+(s.stderr||'∅')}/>
      <Details title="事件表与重复采集摘要" value={{events:s.events,replica:s.replica}}/>
    </section>
  })}</div>
}

export function Blind({id,arm}:{id?:string;arm?:string}){
  const c=captures.find(r=>r.id===id)??captures[0]
  const base=bases.find(v=>v===arm)??'rtk_log_ref'
  const row=cpu.new.items.find(v=>v.id===c.id)!
  const [misses,set]=useState(false)
  return <>
    <div className="v3-deck">
      <div><b>六种命令，五个目标位置</b><p>每侧执行两次。两种状态的总数不变，只交换目标与干扰项。每格显示 v4 锚定后 A / B 都答对的基座数。</p></div>
      <div><small>v4 CPU 碰撞</small><strong>{cpu.new.summary.cegis_generic_v2.strict} / {captures.length}</strong></div>
      <div><small>v4 锚定全对</small><strong><em>{llm.summary.new.comparisons.pooled.anchor_vs_first.after}</em> / 90</strong></div>
      <div><small>v2 普遍补读</small><strong>{llm.summary.new.comparisons.pooled.host_vs_first.after} / 90</strong></div>
    </div>
    <section className="v3-card v4-detail">
      <div className="v3-caption"><h2>新实采 · real_blind_v4</h2>
        <label><input type="checkbox" checked={misses} onChange={e=>set(e.target.checked)}/> 只看有错答的题</label>
      </div>
      <div className="v4-board">{tools.map(tool=><div key={tool}><b>{tool}</b>{captures.filter(r=>r.tool===tool).map((r,i)=>{
        const n=hits(r)
        return misses&&n===3?<span key={r.id}>·</span>:<a href={'#/v4/blind/'+r.id+'/'+base} key={r.id} aria-label={r.id} aria-current={r===c?'true':undefined} className={n===3?'full':'partial'}>
          <small>0{i+1}</small><code>{n}/3</code>
        </a>
      })}</div>)}</div>
    </section>
    <section className="v3-card v4-detail">
      <div className="v3-caption"><h2>{c.id}</h2><small>CEGIS 碰撞等级 · {row.before} → {row.grade}</small></div>
      <p className="v3-query">{c.question}</p>
      <Raw current={c}/>
      <div key={c.id}>
        <Details title="版本与命令参数" value={c.version+'\n'+JSON.stringify(c.argv)}/>
        <Details title="v4 CPU 压缩输出 · 与 7B 门控分开评估" value={'A\n'+row.views[0]+'\n\nB\n'+row.views[1]}/>
      </div>
      <div className="v3-caption v4-margin"><h2>同题 7B 对照</h2><BaseChoice base={base} choose={v=>{location.hash='/v4/blind/'+c.id+'/'+v}}/></div>
      <Trials id={c.id} split="new" base={base}/>
    </section>
    <div className="v3-note">展示行号从 1 开始，事件 JSON 从 0 开始。工具实际运行于受控夹具。CPU 输出可区分时，也可能没有保留足够语义。</div>
  </>
}
