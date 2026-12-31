import {Fragment,useState} from 'react'
import {ArrowRight, ChevronDown} from 'lucide-react'
import {data,percent,type Turn} from './data'
import {num,pp,range,strategies,type Arm,type Base,type Bill,type Population,type RecordV3} from './v3'

const llm=data.v3.llm
const labels={input:'输入 token',output:'输出 token',ms:'热时延 ms'}
type Metric=keyof typeof labels
const direction=(n:number)=>(n>0?'+':'')+num(n)
const answer=(n:boolean|null)=>n===null?'无效':n?'YES':'NO'
const cost=(t:Turn|undefined,k:Metric)=>!t?0:k==='ms'?t.elapsed_ms:t.response.usage[k==='input'?'prompt_tokens':'completion_tokens']
const key=(s:RecordV3)=>s.id+'/'+s.side+'/'+s.base
const pick=(r:RecordV3[],name:string)=>r.filter(s=>s.policy===name)

function Waterfall({bills,rows}:{bills:Record<string,Bill>;rows:RecordV3[]}){
  const [metric,set]=useState<Metric>('input')
  const byKey=new Map(pick(rows,'gate').map(s=>[key(s),s]))
  const removed=pick(rows,'host').reduce((total,s)=>total+(byKey.get(key(s))!.turns.length===1?cost(s.turns[1],metric):0),0)
  const host=bills.host_vs_first[metric],gate=bills.gate_vs_first[metric]
  const first=bills.marked_vs_first[metric]
  const mid=host-removed
  const vals=[0,host,mid,mid+first,gate,0]
  const min=Math.min(...vals),max=Math.max(...vals)
  const pos=(x:number)=>8+(x-min)/(max-min||1)*76
  return <section className="v3-card">
    <div className="v3-caption"><h2>补读成本瀑布</h2>
      <select aria-label="瀑布图指标" value={metric} onChange={e=>set(e.target.value as Metric)}>
        {Object.entries(labels).map(([k,name])=><option key={k} value={k}>{name}</option>)}
      </select>
    </div>
    <p>两端都相对同一批未加标首答。中间三项是从 v2 宿主切到门控的账单变化。</p>
    <div className="v3-falls" aria-label="v2 复跑与 v3 的增量账单">
      {['v2 复跑','免去二轮','首答变化','其余二轮','v3 门控'].map((label,i)=>{
        const a=vals[i],b=vals[i+1],v=i===4?a:b-a,total=i===0||i===4
        return <div key={label}>
          <div><span style={{bottom:pos(Math.max(a,b))+'%'}}>{total?num(v):direction(v)}</span>
            <i className={total?'total':v>=0?'cost':'cut'}
              style={{bottom:pos(Math.min(a,b))+'%',height:Math.max(.6,Math.abs(pos(a)-pos(b)))+'%'}}/>
            {i<4&&<em style={{bottom:pos(b)+'%'}}/>}
          </div>
          <small>{label}</small>
        </div>
      })}
    </div>
    <p>免去二轮指只有 v2 触发的补读。首答包含异质标记开销。其余二轮合计双方都补读的差额与门控新增的请求。</p>
  </section>
}

function Balance({bill,title}:{bill:Bill;title:string}){
  const ci=bill.ci.input_per_net
  return <div className="v3-balance">
    <div className="v3-caption"><h3>{title}</h3><strong>{bill.after}/{bill.n} · {percent(bill.rate)}</strong></div>
    <p>救回 {bill.gained}，误改 {bill.lost}，净变化 {direction(bill.net)} 对 · {pp(bill.delta)} pp {range(bill.ci.delta,true)}</p>
    <div className="v3-unit">
      <span>输入<b>{num(bill.input_per_net)}</b></span>
      <span>输出<b>{num(bill.output_per_net)}</b></span>
      <span>热时延<b>{bill.ms_per_net===null?'—':num(bill.ms_per_net)+' ms'}</b></span>
    </div>
    <small>{bill.net<=0?'净收益非正，单价无定义。':ci?'输入单价 95% 区间 ['+ci.map(v=>num(v)).join(', ')+']':bill.nonpositive_draws+' / 5,000 次重抽净收益非正，单价区间不可估。'}</small>
  </div>
}

function Effects({bills,arm}:{bills:Record<string,Bill>;arm:Arm}){
  const rows=[
    ['host_vs_first','宿主 vs 首答'],['marked_vs_first','加标 vs 首答'],['gate_vs_marked','门控 vs 加标'],
    ['gate_vs_first','门控 vs 首答'],['gate_vs_host','门控 vs 宿主'],
    ...(arm==='rtk_log_ref'?[['auto_vs_first','自动规则 vs 首答'],['auto_vs_host','自动规则 vs 宿主'],['gate_vs_auto','门控 vs 自动规则']]:[])
  ]
  return <section className="v3-card v3-effects">
    <div className="v3-caption"><h2>同题配对</h2><small>5,000 次 Bootstrap · 95% 区间</small></div>
    <div className="v3-table"><table>
      <thead><tr>{['策略 vs 参照','全对组数','变化 / pp','救回 / 误改','单题误改','Δ 输入','Δ 输出','Δ 热时延 ms'].map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{rows.map(([k,title])=>{
        const b=bills[k]
        return <tr key={k}><td>{title}</td><td>{b.before} → {b.after} / {b.n}</td><td>{pp(b.delta)} {range(b.ci.delta,true)}</td>
          <td>{b.gained} / {b.lost}</td><td>{b.single_lost}</td><td>{direction(b.input)}</td><td>{direction(b.output)}</td><td>{direction(b.ms)}</td></tr>
      })}</tbody>
    </table></div>
    <p>首答是未加标的基座回答。加标是门控组补读前的回答。宿主与门控都取最后一次回答。选 RTK Log Ref 可检查自动规则的独立首答。</p>
  </section>
}

function Side({host,gate,auto}:{host:RecordV3;gate:RecordV3;auto?:RecordV3}){
  const rows=auto?[host,gate,auto]:[host,gate]
  return <div className="v3-side">
    <div className="v3-strip"><b>{host.side.toUpperCase()} · 真值 {answer(host.truth)}</b>
      <span>门控 {gate.groups.length} 组 · +{gate.marker_tokens} tok</span></div>
    {rows.map(r=><div key={r.policy} className="v3-prediction">
      <span>{{host:'宿主',gate:'门控',auto:'自动规则'}[r.policy]}</span>
      <code className={r.initial_correct?'v3-right':'v3-wrong'}>{answer(r.initial)}</code>
      {r.turns.length>1?<><ArrowRight size={14}/><code className={r.correct?'v3-right':'v3-wrong'}>{answer(r.answer)}</code></>:<span>仅首答</span>}
      <small>{r.read_tokens} tok 原文</small>
    </div>)}
    {gate.extra?<><div className="v3-strip">门控选中原文 · 第 {gate.indices.map(v=>v+1).join('、')} 行</div><pre>{gate.extra}</pre></>:
      <p>门控未补读。{!gate.groups.length?'没有折叠组。':!gate.groups.some(g=>g.variable.length)?'组内未检测到异质字段。':'没有满足查询与预算的未展示行。'}</p>}
    <details><summary>折叠标记与宿主补读 <ChevronDown size={14}/></summary>
      <pre>{gate.turns[0].messages[1].content}</pre>
      {gate.groups.map((g,i)=><p key={i}>{g.mark} · {g.members.length} 行 · {g.variable.join(', ')||'同质'} · 候选 {g.eligible.length} 行</p>)}
      <pre>{host.extra||'宿主未补读'}</pre>
    </details>
    <details><summary>输入消息与原始响应 JSON <ChevronDown size={14}/></summary><pre>{JSON.stringify(rows,null,2)}</pre></details>
  </div>
}

function Ledger({rows,initial,split}:{rows:RecordV3[];initial?:string;split:Population}){
  const [filter,setFilter]=useState('all')
  const [chosen,set]=useState(initial||'')
  const groups=new Map<string,RecordV3[]>()
  for(const r of rows){
    if(r.policy==='auto')continue
    const k=r.id+'~'+r.base
    if(!groups.has(k))groups.set(k,[])
    groups.get(k)!.push(r)
  }
  const items=[...groups.entries()].map(([id,group])=>{
    const host=pick(group,'host'),gate=pick(group,'gate')
    const before=host.every(r=>r.initial_correct),after=gate.every(r=>r.correct)
    const effect=after&&!before?'gain':before&&!after?'loss':'same'
    return {id,host,gate,effect,read:gate.some(r=>r.turns.length>1)}
  }).filter(r=>filter==='all'||filter===r.effect||filter==='read'&&r.read||filter==='skip'&&!r.read)
    .sort((a,b)=>a.id.localeCompare(b.id))
  const active=items.find(r=>r.id===chosen)??items.find(r=>r.read)??items[0]
  const row=active?.host[0]
  return <section className="v3-card v3-ledger">
    <div className="v3-caption"><h2>逐对回查 · {items.length} 组</h2>
      <div className="v3-selects">
        <select aria-label="门控结果" value={filter} onChange={e=>setFilter(e.target.value)}>
          <option value="all">全部</option><option value="gain">门控救回</option><option value="loss">门控误改</option>
          <option value="read">发生补读</option><option value="skip">两侧都跳过</option>
        </select>
        <select aria-label="7B 配对样本" value={active?.id||''} onChange={e=>set(e.target.value)}>
          {items.map(g=><option value={g.id} key={g.id}>{g.host[0].id} · {strategies[g.host[0].base]}</option>)}
        </select>
      </div>
    </div>
    {active?<Fragment>
      <div className="v3-strip">{row.question}<code>{row.strict?'原始严格碰撞':'原始可区分'} · {{gain:'救回',loss:'误改',same:'全对状态不变'}[active.effect]}</code></div>
      <div className="v3-two">{['a','b'].map(s=><Side key={s} host={active.host.find(r=>r.side===s)!}
        gate={active.gate.find(r=>r.side===s)!} auto={rows.find(r=>r.id===row.id&&r.side===s&&r.policy==='auto'&&r.base===row.base)}/>)}</div>
      <div className="v3-links"><a href={'#/synthesis/recovery/'+split+'/'+active.id}>此组链接</a>
        <a href={'#/scope/'+row.id+'/'+row.base}>打开显微镜 →</a></div>
    </Fragment>:<p>没有匹配的配对记录。</p>}
  </section>
}

export default function Recovery({subset,item}:{subset?:string;item?:string}){
  const split:Population=subset==='real'?'real':'recovery'
  const preferred=item?.split('~')[1] as Base
  const [arm,set]=useState<Arm>(preferred&&Object.hasOwn(strategies,preferred)?preferred:'pooled')
  const summary=llm.summary[split].comparisons
  const bills=summary[arm],host=bills.host_vs_first,gate=bills.gate_vs_first
  const auto=summary.rtk_log_ref.auto_vs_first
  const rows=llm.rows.filter(r=>r.split===split&&(arm==='pooled'||r.base===arm))
  const reads=(policy:string)=>pick(rows,policy).filter(r=>r.turns.length===2).length
  const old=data.v2.recovery.summary[arm].all
  return <div className="v3-recovery">
    <div className="v3-controls">
      <div className="study-tabs">
        <a href="#/synthesis/recovery" aria-current={split==='recovery'?'page':undefined}>同批翻转 · 20 对</a>
        <a href="#/synthesis/recovery/real" aria-current={split==='real'?'page':undefined}>工具实采 · 24 对</a>
      </div>
      <select aria-label="补读基座" value={arm} onChange={e=>set(e.target.value as Arm)}>
        {Object.entries(strategies).map(([k,title])=><option key={k} value={k}>{title}</option>)}
      </select>
    </div>
    <div className="v3-deck">
      <div><b>同题、同提示，补读请求 {reads('host')} → {reads('gate')} 次</b>
        <p>{split==='recovery'?'v2 历史同组每净救回一对多用 '+num(old.input_per_net)+' 输入 token。':'v2 实采原来只做 Evidence-First，本表重新采集二元对照。'}以下为本轮实测，自动规则仅在 RTK 上运行。</p></div>
      <div><small>基座首答</small><strong>{host.before} / {host.n}</strong></div>
      <div><small>门控最终</small><strong>{gate.after} / {gate.n}</strong></div>
      <button type="button" onClick={()=>set('rtk_log_ref')}><small>自动规则 · RTK</small><strong>{auto.after} / {auto.n}</strong></button>
    </div>
    <div className="v3-two">
      <Waterfall bills={bills} rows={rows}/>
      <section className="v3-card">
        <h2>每净救回一对 · 增量成本</h2>
        <Balance title="v2 复跑 · 宿主 128" bill={host}/>
        <Balance title="v3 · 门控 ≤ 96" bill={gate}/>
      </section>
    </div>
    <Effects bills={bills} arm={arm}/>
    <Ledger key={arm} rows={rows} initial={item} split={split}/>
    <p className="v3-foot">{llm.server.device} · {llm.rows.length} 次首答，{llm.rows.filter(r=>r.turns.length===2).length} 次续问，预热另记。时延包含本机 HTTP 往返。完整账本另存含准备开销的时延差。</p>
  </div>
}
