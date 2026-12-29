import {useEffect, useRef, useState} from 'react'
import {AlertTriangle, ArrowDownToLine, Braces, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronsUpDown, CircleCheck, Columns2, Copy, FileText, FoldVertical, Layers3, ListFilter, Pause, Play, RotateCcw, ScanSearch, ScissorsLineDashed, TextSearch, UnfoldVertical} from 'lucide-react'
import {copyText} from './clipboard'
import {data, filters, labels, percent, type FilterName,type Grade,type Sample} from './data'

const icons = [FileText, ScissorsLineDashed, TextSearch, Layers3, ScanSearch, Braces]
const origin={dev:'开发集',blind:'盲测集',real:'工具实采'}
const suites:Record<string,string>={logs:'服务日志',ci:'构建重试',files:'文件路径',jsonl:'结构化事件',real:'实采'}
const verdicts = {
  strict:['严格碰撞','Strict Witness','输出逐字节相同，真值相反','平衡二选一准确率上限'],
  canonical:['去句柄碰撞','Canonical Witness','仅回查句柄存在差异','规范化后相同'],
  invariant_break:['不变对漂移','Invariant Break','真值未变，输出大幅变化','需要人工复核'],
  clear:['未发生碰撞','Distinguishable','两侧输出可区分','保留可见差异'],
}

function Wave({grade}:{grade:Grade}){
  const hit=grade==='strict'||grade==='canonical'
  return <svg className="trace-art" viewBox="0 0 350 76" preserveAspectRatio="xMidYMid meet" aria-hidden>
    <defs>
      <pattern width="10" height="10" patternUnits="userSpaceOnUse" id="points">
        <circle cx="5" cy="5" r=".7" fill="currentColor" opacity=".4"/>
      </pattern>
      <linearGradient id="fade"><stop stopColor="#bda6ff" stopOpacity="0"/><stop offset=".23" stopColor="#bda6ff"/><stop offset=".58" stopColor="currentColor"/><stop offset="1" stopColor="currentColor" stopOpacity="0"/></linearGradient>
    </defs>
    <rect x="0" y="0" width="350" height="76" fill="url(#points)"/>
    {[-1,1].map(dir=><g key={dir} transform={dir<0?'translate(0 76) scale(1 -1)':undefined}>
      {[0,1,2,3,4,5].map(i=>{
        const y=13+i*3.2
        return <path key={i} fill="none" stroke="url(#fade)" strokeWidth={i===2?1.6:.95} opacity={i===2?1:.46}
          d={'M0 '+y+' H68 C131 '+y+' 122 '+(hit?38:y)+' 176 '+(hit?38:y)+' S226 '+(hit?38:y)+' 251 '+(hit?38:y)+' H350'}/>
      })}
      <circle cx="68" cy="19.4" r="3" fill={dir>0?'#bda6ff':'#71decb'}/>
    </g>)}
    {hit&&<g><circle cx="176" cy="38" r="17" fill="currentColor" opacity=".12"/>
      <circle cx="176" cy="38" r="11" fill="currentColor" opacity=".25"/>
      <circle cx="176" cy="38" r="5.2" fill="currentColor" stroke="white" strokeWidth="1.4"/></g>}
  </svg>
}

function Verdict({grade,invariant}:{grade:Grade;invariant:boolean}){
  const [title,tag,info,conclusion]=verdicts[grade]
  const ok=grade==='clear'
  const Icon=ok?CircleCheck:AlertTriangle
  return <div className={'verdict '+grade} role="status">
    <div className="verdict-text"><span className="status-icon"><Icon size={23}/></span>
      <div><h2>{ok&&invariant?'不变对稳定':title} <small>{ok&&invariant?'Invariant':tag}</small></h2>
        <p>{ok&&invariant?'真值一致，未检出剧烈漂移':info}</p></div>
    </div>
    <Wave grade={grade}/>
    <div className="limit">{grade==='strict'?<><span>补读前 · 平衡二选一<br/><b>理论准确率上限</b></span><strong>50%</strong></>:<b>{ok&&invariant?'无告警':conclusion}</b>}</div>
  </div>
}

function highlight(text:string){
  return text.split(/(\b(?:ERROR|WARN|INFO|PASS|FAIL|FATAL)\b|\b\d+\b|\[×\d+\])/gi).map((x,i)=>
    i%2===0?x:<span key={i} className={/^(error|fail|fatal)$/i.test(x)?'err':/^warn$/i.test(x)?'warn':/^\d/.test(x)?'num':'info'}>{x}</span>)
}

function lineDiff(left:string,right:string){
  if(left===right) return highlight(left)
  let start=0,end=0
  while(start<left.length&&left[start]===right[start]) start++
  while(end<Math.min(left.length,right.length)-start&&left.at(-end-1)===right.at(-end-1)) end++
  while(start>0&&/\w/.test(left[start-1])&&/\w/.test(left[start]??'')) start--
  const stop=left.length-end
  return <>{highlight(left.slice(0,start))}<mark>{left.slice(start,stop)||'∅'}</mark>{highlight(left.slice(stop))}</>
}

function Compare({sample,kept,kind,view,bytes,tokens,expanded,focus}:{
  sample:Sample;kept:number[];kind:'input'|'output';view:string[];bytes:number[];tokens:number[];
  expanded:boolean;focus:boolean
}){
  const left=useRef<HTMLDivElement>(null),right=useRef<HTMLDivElement>(null)
  const original=kind==='input'
  const raw=original?sample.input.map(lines=>kept.map(i=>lines[i])):
    view.map(s=>s.replace(/\n$/,'').split('\n'))
  const diff=(i:number)=>raw[0][i]!==raw[1][i]
  const all=Array.from({length:Math.max(...raw.map(v=>v.length))},(_,i)=>i)
  const changed=all.filter(diff)
  const compact=original&&!expanded&&all.length>7
  const sel=all.filter(i=>!original||(focus&&changed.length?diff(i):
    !compact||i===0||i===all.length-1||Math.abs(i-changed[0])<=2||i===1))
  function sync(source:HTMLDivElement,other:HTMLDivElement|null){
    if(other){
      if(other.scrollTop!==source.scrollTop)other.scrollTop=source.scrollTop
      if(other.scrollLeft!==source.scrollLeft)other.scrollLeft=source.scrollLeft
    }
  }
  return <div className={'editors '+kind}>
    {[0,1].map(side=>{
      const name=side===0?'A':'B'
      return <article className={'editor side-'+name} key={name}>
        <header>
          <b className="side-letter">{name}</b><strong>{original?'原始输入':'可见输出'} {name}</strong>
          <span className="code-stat">{original?kept.length+' 行':bytes[side]+' B'}{original&&kept.length!==sample.input[side].length?'':' · '+tokens[side]+' tokens'}</span>
          {original?<span className={'truth '+(sample.truth[side]?'yes':'no')}>真值 <b>{sample.truth[side]?'YES':'NO'}</b></span>:<span className="stream">stdout</span>}
        </header>
        <div ref={side?right:left} className="code-scroll" tabIndex={0}
          aria-label={(original?'原始输入 ':'过滤输出 ')+name}
          onScroll={e=>sync(e.currentTarget,side?left.current:right.current)}>
          <div className="code-inner">
            {sel.map((i,j)=>{
              const gap=j>0?i-sel[j-1]-1:0
              const line=raw[side][i]
              return <div key={i}>
                {gap>0&&!focus&&<div className="fold-line"><i>···</i><span>折叠 {gap} 行</span></div>}
                <div className={'log-line'+(diff(i)?' changed':'')}>
                  <i>{original?kept[i]+1:i+1}</i>
                  <code>{line===undefined?'':!original&&!view[side]?<em>空输出 · 0 B</em>:lineDiff(line,raw[1-side][i]??'')}</code>
                </div>
              </div>
            })}
          </div>
        </div>
      </article>
    })}
  </div>
}

type Props={sample:Sample;filter:FilterName;openCase:(id:string,f:FilterName)=>void}
export default function Microscope({sample,filter,openCase}:Props){
  const [step,setStep]=useState(0)
  const [playing,setPlaying]=useState(false)
  const [expanded,setExpanded]=useState(false)
  const [focus,setFocus]=useState(false)
  const [copied,setCopied]=useState('')
  const run=sample.runs[filter]
  const frame=run.frames[step]
  const max=run.frames.length-1
  const current=data.samples.indexOf(sample)
  const delta=frame.kept.filter(i=>sample.input[0][i]!==sample.input[1][i])
  useEffect(()=>{
    if(!playing)return
    const timer=window.setTimeout(()=>{
      if(step===max){setPlaying(false);return}
      setStep(step+1)
      if(step+1===max)setPlaying(false)
    },800)
    return ()=>window.clearTimeout(timer)
  },[playing,step,max])
  useEffect(()=>{
    if(!copied)return
    const timer=window.setTimeout(()=>setCopied(''),2250)
    return ()=>window.clearTimeout(timer)
  },[copied])
  function move(by:number){
    const next=data.samples[(current+by+data.samples.length)%data.samples.length]
    openCase(next.id,filter)
  }
  function save(){
    const url=URL.createObjectURL(new Blob([JSON.stringify(run.witness,null,2)+'\n'],{type:'application/json'}))
    const el=document.createElement('a')
    el.href=url;el.download=sample.id+'-'+filter+'-witness.json'
    el.click();setTimeout(()=>URL.revokeObjectURL(url),5000)
  }
  const comparison={sample,kept:frame.kept,view:frame.visible,bytes:frame.bytes,expanded,focus}
  return <div className="scope">
    <div className="scope-title">
      <div className="flex items-center flex-wrap gap-3">
        <h1>反例显微镜</h1>
        <div className="switch-case">
          <button aria-label="上一个样本" onClick={()=>move(-1)}><ChevronLeft size={16}/></button>
          <label><span>{sample.id}</span><ChevronDown size={14}/>
            <select aria-label="选择样本" value={sample.id} onChange={e=>openCase(e.target.value,filter)}>
              {(['dev','blind','real'] as const).map(g=><optgroup key={g} label={origin[g]}>
                {data.samples.filter(s=>s.split===g).map(s=><option key={s.id} value={s.id}>{s.id} · {s.question}</option>)}
              </optgroup>)}
            </select></label>
          <button aria-label="下一个样本" onClick={()=>move(1)}><ChevronRight size={16}/></button>
        </div>
      </div>
      <div className="actions">
        <button className="cw-button" onClick={save}><ArrowDownToLine size={16}/>下载 Witness JSON</button>
        <button className="cw-button primary" disabled={!run.pytest} title={run.pytest?'以完整缩减结果生成分离断言':'不变对不适用分离断言'} onClick={async()=>{
          try{await copyText(run.pytest);setCopied('已复制用例')}catch{setCopied('剪贴板不可用')}
        }}>{copied?<Check size={16}/>:<Copy size={16}/>}{copied||'复制 pytest 用例'}</button>
      </div>
    </div>
    <div className="question">
      <span>{origin[sample.split]} · {suites[sample.suite]}</span><span>{sample.kind==='flip'?'翻转对':'不变对'}</span>
      <p>{sample.question}</p>
    </div>
    {sample.source&&<p className="src-detail">{sample.source}</p>}
    <div className="filters" aria-label="切换过滤器">
      <div><ListFilter size={16}/>过滤器</div>
      {filters.map((f,i)=>{
        const Icon=icons[i]
        return <button key={f} aria-pressed={filter===f} data-filter={f} title={f} onClick={()=>openCase(sample.id,f)}>
          <Icon size={15}/>{labels[f]}{f.endsWith('_ref')&&<small>REF</small>}
        </button>
      })}
    </div>
    <div className="inspector">
      <div className="section-head">
        <div><Columns2 size={16}/>输入对比 <small>{delta.length} 行差异</small></div>
        <div className="quick-switch">
          <button onClick={()=>{setFocus(!focus);setExpanded(false)}} aria-pressed={focus}><ChevronsUpDown size={14}/>仅差异</button>
          <button onClick={()=>{setExpanded(!expanded);setFocus(false)}} disabled={frame.kept.length<=7}>
            {expanded?<FoldVertical size={14}/>:<UnfoldVertical size={14}/>}{expanded?'折叠':'展开全部'}
          </button>
        </div>
      </div>
      <Compare {...comparison} tokens={sample.tokens} kind="input"/>
      <Verdict grade={run.grade} invariant={sample.kind==='invariant'}/>
      <Compare {...comparison} tokens={frame.tokens} kind="output"/>
    </div>
    <section className="playback" aria-label="ddmin 缩减轨迹">
      <div className="transport">
        <button className="play" type="button" aria-label={playing?'暂停缩减':'播放 ddmin 缩减步骤'} disabled={!max} onClick={()=>{
          if(step===max)setStep(0)
          setPlaying(!playing);setExpanded(false);setFocus(false)
        }}>{playing?<Pause size={16}/>:<Play size={16} fill="currentColor"/>}</button>
        <div><h2>ddmin 缩减</h2><small>{max?run.attempts+' 次尝试 · '+run.elapsed_ms.toFixed(2)+' ms':'当前结果无需缩减'}</small></div>
      </div>
      <div className="timeline">
        <div className="timeline-label"><span>步骤 {step} / {max}</span>
          <strong>{sample.input[0].length} → {frame.kept.length} 行</strong></div>
        <div className="timeline-track">
          <div className="rail"><div style={{width: (max?step/max*100:0)+'%'}}/>
            {run.frames.map((_,i)=><i key={i} className={i<=step?'reached':''} style={{left:(max?i/max*100:0)+'%'}}/>)}
          </div>
          <input type="range" aria-label="缩减步骤" min="0" max={max} value={step} disabled={!max}
            onChange={e=>{setPlaying(false);setStep(Number(e.target.value))}}/>
        </div>
      </div>
      <button className="restart" aria-label="重置缩减" disabled={!max} onClick={()=>{setPlaying(false);setStep(0)}}><RotateCcw size={16}/></button>
      <div className="reduced"><span>{step===0?'原始对节省':'当前缩减倍率'}</span>
        <strong>{step===0?percent(run.saved):(sample.input[0].length/frame.kept.length).toFixed(1)+'×'}</strong>
      </div>
    </section>
    <div className="scope-note">
      <span>{filter} · {filter.endsWith('_ref')?'参考实现 · ':''}stdout / stderr / exit code</span>
      <span>{max?'导出包含原始证据及最终缩减结果':'导出当前输入对'} · {sample.id}</span>
    </div>
  </div>
}
