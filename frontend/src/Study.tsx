import {useState} from 'react'
import {ArrowRight, ChevronDown, ExternalLink, Search} from 'lucide-react'
import {data,labels,percent,type Arm,type Archive,type Turn} from './data'
import './Study.css'

type Answer = boolean | null
type CI = [number,number] | null
type Base = {
  id:string; side:'a'|'b'; question:string; truth:boolean; strict:boolean
  filter:Arm; turns:Turn[]; tokens:number; view_tokens:number; cold:boolean
}
type Capture = Base & {
  tool:string; answer:Answer; correct:boolean; quote:string; verified:boolean; quote_tokens:number
}
type Readback = Base & {
  cause:'host'|'self'|'none'; marker:string|null; read_tokens:number; extra:string
  self_answer:Answer; host_answer:Answer; self_correct:boolean; host_correct:boolean
}
type RealStats = {
  passed:number;correct:number;verified:number;verified_pairs:number;grounded:number
  exact:number;exact_ci:CI;accuracy:number;accuracy_ci:CI;cost:number|null;cost_ci:CI
  delta:number;delta_ci:CI;tools:Record<string,number>
}
type Balance = {
  pairs:number;before:number;after:number;gained:number;lost:number;net:number
  delta:number|null;conditional_delta_ci?:CI;extra_input:number;extra_output:number;extra_ms:number
  input_per_net:number|null; output_per_net:number|null; ms_per_net:number|null
}
type RecStats = {inputs:number;markers:number;self_reads:number;host_reads:number;all:Balance;strict:Balance}
const compressed = ['head_tail','rtk_log_ref','context_mode_ref'] as const
type Compression = typeof compressed[number]
type StudyData<T,S> = {server:Archive['server'];rows:T[];summary:S}
export type Studies = {
  real:StudyData<Capture,Record<Arm,RealStats>>
  recovery:StudyData<Readback,Record<Compression|'pooled',RecStats>>
}
const arms:Arm[] = ['identity',...compressed,'field_aware_v1']
const tools:Record<string,string> = {pytest:'pytest',vite:'Vite',git:'Git',sqlite:'SQLite',fastapi:'FastAPI',nginx:'Nginx'}
const strategyName = (a:Arm) => labels[a] + (a.endsWith('_ref')?' Ref':'')
const num = (x:number|null) => x===null?'—':x.toLocaleString('en-US',{maximumFractionDigits:1})
const signed = (x:number) => (x>0?'+':'') + num(x)
const answer = (v:Answer) => v===null?'无效':v?'YES':'NO'
const ci = (x:CI|undefined, scale=100) => x?'['+num(x[0]*scale)+', '+num(x[1]*scale)+']':'—'
const tint = (ok:boolean) => ok?'s-pass':'s-fail'

function Captures({arm}:{arm:Arm}){
  const stats = data.v2.real.summary, s = stats[arm]
  return <>
    <section className="lab-panel study-results">
      <div className="lab-title"><h2>真实工具输出 · 24 对</h2><span>先摘录证据，再答 YES / NO</span></div>
      <div className="s-grid s-capture s-columns"><span>策略</span><span>成对全对率 · 95% CI</span><span>单题准确率</span><span>引用合格</span><span>Token / 答对一题</span></div>
      {arms.map(a=>{
        const r=stats[a]
        return <a className="s-grid s-capture" key={a} href={'#/lab/real/'+a} aria-current={a===arm?'true':undefined}>
          <b>{strategyName(a)}</b>
          <span className="s-bar"><i><em style={{width:percent(r.exact)}}/></i>{r.passed}/24 · {percent(r.exact)} <small>{ci(r.exact_ci)}%</small></span>
          <span data-label="单题准确率">{r.correct}/48 · {percent(r.accuracy)}</span>
          <span data-label="引用合格">{r.verified}/48</span><span data-label="Token / 答对一题">{num(r.cost)}</span>
        </a>
      })}
      <p className="s-note">按工具、样本对两级配对重采样 5,000 次。点击策略可查看六个来源的通过数与逐题摘录。</p>
    </section>
    <section className="lab-panel s-breakdown">
      <div><h2>{strategyName(arm)} · 各工具成对全对数</h2>
        <div className="s-tool-list">{Object.keys(tools).map(t=><div key={t}>
          <span>{tools[t]}</span><b>{s.tools[t]} / 4</b>
          <div>{[1,2,3,4].map(j=><i className={s.tools[t]>=j?'filled':''} key={j}/>)}</div>
        </div>)}</div>
      </div>
      <div><h2>证据核验</h2>
        <p className="s-note">同时答对并引用合格 <b>{s.grounded}/48</b> 题，两侧都合格 <b>{s.verified_pairs}/24</b> 对。引用需满足两行格式、≤24 token、原文和首屏均可逐字匹配。</p>
        <p className="s-note">相对首尾截断 {signed(s.delta*100)} pp，95% CI {ci(s.delta_ci)}。单题准确率区间 {ci(s.accuracy_ci)}%，单位成本区间 {ci(s.cost_ci,1)}。</p>
      </div>
    </section>
  </>
}

function Readbacks({arm,strict,setStrict}:{arm:Compression;strict:boolean;setStrict:(b:boolean)=>void}){
  const stats=data.v2.recovery.summary
  const chosen=stats[arm]
  const subset = strict?'strict':'all'
  const r=chosen[subset]
  const total=stats.pooled[subset]
  return <>
    <section className="lab-panel study-results">
      <div className="lab-title"><h2>宿主补读 · 同一首答分两条路径</h2>
        <div className="s-switch">{['全部翻转对','仅严格碰撞'].map((s,i)=>
          <button key={s} aria-pressed={strict===!!i} onClick={()=>setStrict(!!i)}>{s}</button>)}</div>
      </div>
      <div className="s-grid s-read s-columns"><span>策略</span><span>Self-Only → Host</span><span>救回 / 损失</span><span>净增</span><span>差值 pp · 95% CI</span></div>
      {([...compressed,'pooled'] as const).map(a=>{
        const b=stats[a][subset]
        const line=<><b>{a==='pooled'?'合计':strategyName(a)}</b>
          <span data-label="Self → Host">{b.pairs?<>{b.before}/{b.pairs} <ArrowRight size={14}/> {b.after}/{b.pairs}</>:'无样本'}</span>
          <span data-label="救回 / 损失"><strong className="s-pass">{b.gained}</strong> / <strong className="s-fail">{b.lost}</strong></span>
          <span data-label="净增">{signed(b.net)}</span>
          <span data-label="差值 pp">{b.delta===null?'—':signed(b.delta*100)} <small>{ci(b.conditional_delta_ci)}</small></span></>
        return a==='pooled'?<div key={a} className="s-grid s-read s-total">{line}</div>:
          <a className="s-grid s-read" key={a} href={'#/lab/recovery/'+a+(strict?'/strict':'')} aria-current={a===arm?'true':undefined}>{line}</a>
      })}
      <p className="s-note">按原始样本对重采样 5,000 次，合计按样本对 × 策略计数。严格子集区间只用非空抽样。宿主只看可见标记，无法提前识别碰撞。</p>
    </section>
    <section className="lab-panel">
      <div className="lab-title"><h2>{strategyName(arm)} · {strict?'严格子集':'完整策略'}开销</h2>
      <span>全组 {chosen.inputs} 次首答 · {chosen.markers} 个标记 · 主动补读 {chosen.self_reads} · 宿主补读 {chosen.host_reads}</span></div>
      <div className="s-costs">
        <div>新增输入 token<b>{num(r.extra_input)}</b></div><div>新增生成 token<b>{num(r.extra_output)}</b></div>
        <div>新增热时延<b>{num(r.extra_ms)} ms</b></div>
        <div>每净增一对 · 输入 + 生成 / 热时延<b>{r.net>0?num(r.input_per_net)+' + '+num(r.output_per_net)+' / '+num(r.ms_per_net)+' ms':'—'}</b></div>
      </div>
      <p className="s-note">{r.net>0?'计入全部宿主追加轮次的历史重送和生成。':'净增不为正，单位成本不可计算。'} 两条路径共享首答，每个输入最多补读一次，最多返回 128 token。</p>
      <p className="s-note s-combined">三组合计 · 新增输入 <b>{num(total.extra_input)}</b>，生成 <b>{num(total.extra_output)}</b>，热时延 <b>{num(total.extra_ms)} ms</b>。
        {total.net>0&&<> 每净增一对消耗 <b>{num(total.input_per_net)} + {num(total.output_per_net)} token</b>，增加 <b>{num(total.ms_per_net)} ms</b>。</>}</p>
    </section>
  </>
}

type Row = Capture | Readback
function RecordView({row}:{row:Row}){
  return <section className="s-side">
    <div className="s-heading">
      <b>输入 {row.side.toUpperCase()}</b><span>真值 {answer(row.truth)}</span><span>首屏 {row.view_tokens} token</span>
    </div>
    {'quote' in row?<div>
      <p>ANSWER <b className={tint(row.correct)}>{answer(row.answer)}</b>
        <span className="s-quote">引用 {row.quote_tokens} token · {row.verified?'逐字匹配':'未通过核验'}</span></p>
      <pre className="s-evidence">{row.turns[0].response.choices[0].message.content}</pre>
    </div>:<div>
      <p>Self-Only <b className={tint(row.self_correct)}>{answer(row.self_answer)}</b>
        <ArrowRight size={14}/> Host <b className={tint(row.host_correct)}>{answer(row.host_answer)}</b></p>
      <small>{row.cause==='host'?'宿主补读':row.cause==='self'?'模型主动补读':'未触发'} · {row.marker??'无省略标记'} · {row.read_tokens} token</small>
      {row.extra&&<pre className="s-evidence">{row.extra}</pre>}
    </div>}
    {row.turns.map((t,i)=>{
      const usage=t.response.usage
      return <details key={i} className="s-raw"><summary><ChevronDown size={13}/>{i?'补读':'首答'} · 输入 {usage.prompt_tokens} + 生成 {usage.completion_tokens} · {num(t.elapsed_ms)} ms{!i && row.cold?' · 冷请求':''}</summary>
        <pre>{JSON.stringify(t,null,2)}</pre>
      </details>
    })}
  </section>
}

function Ledger({rows,caseId,kind,arm}:{rows:Row[];caseId?:string;kind:string;arm:Arm}){
  const [needle,setNeedle]=useState(caseId||'')
  const [subset,setSubset]=useState('all')
  const [expanded,setExpanded]=useState<string|undefined>(caseId)
  const ids=[...new Set(rows.map(r=>r.id))].sort()
  const records=ids.map(id=>{
    const sides=rows.filter(r=>r.id===id).sort((a,b)=>a.side.localeCompare(b.side))
    const before=sides.every(r=>'self_correct' in r && r.self_correct)
    const after=sides.every(r=>'host_correct' in r && r.host_correct)
    const n=sides.filter(r=>'correct' in r && r.correct).length
    const key=kind==='real'?n===2?'pass':'fail':before===after?'same':after?'gain':'loss'
    const caption=kind==='real'?n+' / 2 答对':key==='gain'?'救回':key==='loss'?'损失':after?'保持全对':'仍未全对'
    const change=kind==='real'?sides.map(r=>'answer' in r?answer(r.answer):'').join(' / '):
      sides.map(r=>'host_answer' in r?answer(r.self_answer)+' → '+answer(r.host_answer):'').join('  ·  ')
    return {id,sides,key,caption,change,after}
  }).filter(p=>(subset==='all'||p.key===subset)&&
    (p.id+' '+p.sides[0].question).toLowerCase().includes(needle.trim().toLowerCase()))
  return <section className="lab-panel s-ledger">
    <div className="lab-title">
      <h2>{kind==='real'?'逐对摘录':'补读前后'} <code>{records.length} / {ids.length}</code></h2>
      <div className="lab-tools"><label><Search size={14}/>
        <input aria-label="检索样本对" value={needle} placeholder="样本 ID 或问题" onChange={e=>setNeedle(e.target.value)}/>
      </label>
      <select aria-label="筛选结果" value={subset} onChange={e=>setSubset(e.target.value)}>
        <option value="all">全部结果</option>
        {kind==='real'?<><option value="pass">两侧全对</option><option value="fail">未全对</option></>:
          <><option value="gain">救回</option><option value="loss">损失</option><option value="same">通过状态不变</option></>}
      </select></div>
    </div>
    {records.map(({id,sides,key,caption,change,after})=>
      <div className="s-pair" key={id}>
        <button data-pair={id} aria-expanded={expanded===id} onClick={()=>setExpanded(expanded===id?undefined:id)}>
          <code><ChevronDown size={13}/>{id}</code>
          <span>{sides[0].question}</span><small>{change}</small>
          <b className={key==='pass'||key==='gain'||after?'s-pass':key==='loss'?'s-fail':''}>{caption}</b>
        </button>
        {expanded===id&&<div className="s-open">
          <div className="s-links"><span>{sides[0].strict?'首屏严格碰撞':'首屏可区分'}</span>
            <a href={'#/scope/'+id+'/'+arm}>打开反例显微镜 <ExternalLink size={12}/></a>
            <a href={'#/lab/'+kind+'/'+arm+'/'+id}>单对链接</a>
          </div>
          <div className="s-compare">{sides.map(r=><RecordView key={r.side} row={r}/>)}</div>
        </div>}
      </div>)}
    {!records.length&&<p className="s-note">当前条件下没有样本对。</p>}
  </section>
}

export default function Study({kind,strategy,caseId}:{
  kind:'real'|'recovery';strategy?:string;caseId?:string
}){
  const [strict,setStrict] = useState(caseId==='strict')
  const realArm = arms.find(a=>a===strategy)??'identity'
  const recArm = compressed.find(a=>a===strategy)??'rtk_log_ref'
  const arm=kind==='real'?realArm:recArm
  const rows:Row[]=data.v2[kind].rows.filter(r=>r.filter===arm&&(!strict||r.strict))
  return <>
    {kind==='real'?<Captures arm={realArm}/>:<Readbacks arm={recArm} strict={strict} setStrict={setStrict}/>}
    <Ledger key={String(strict)} rows={rows} arm={arm} kind={kind} caseId={caseId==='strict'?undefined:caseId}/>
  </>
}
