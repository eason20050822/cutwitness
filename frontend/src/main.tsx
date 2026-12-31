import {useEffect, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {ChartNoAxesCombined, ChevronRight, CircleDot, ExternalLink, Grid2X2, ScanLine, SquareTerminal} from 'lucide-react'
import './style.css'
import {data,filters,type FilterName} from './data'
import Microscope from './Microscope'
import Guide from './Guide'
import Matrix from './Matrix'
import Lab from './Lab'
import {GitBranch, ScanSearch} from 'lucide-react'
import Generalization from './Generalization'
import Synthesis from './Synthesis'

const nav = [
  ['scope','反例显微镜',ScanLine],['matrix','审计矩阵',Grid2X2],
  ['synthesis','规则合成',GitBranch],['v4','泛化验证',ScanSearch],['lab','7B 实验室',ChartNoAxesCombined],['cli','CLI 与 CI',SquareTerminal],
] as const
const repo = 'https://github.com/eason20050822/cutwitness'

function Brand(){
  return <a className="brand" href="#/scope" aria-label="CutWitness 首页">
    <svg width="35" height="32" viewBox="0 0 36 32" aria-hidden>
      <path d="M19 4H9L2 16l7 12h10" fill="none" stroke="#b5a2ff" strokeWidth="4" strokeLinejoin="round"/>
      <path d="M14 10l6 12 5-10 5 10 5-12" fill="none" stroke="#6ee8cf" strokeWidth="3.5" strokeLinejoin="round"/>
    </svg>
    CutWitness
  </a>
}

function App(){
  const [route,setRoute] = useState(location.hash)
  const [key,id,filter,caseId] = route.replace(/^#\/?/,'').split('/')
  const active=nav.find(n=>n[0]===key)??nav[0]
  const sample=data.samples.find(s=>s.id===id)??data.samples[0]
  const mode=filters.find(f=>f===filter)??'rtk_log_ref'
  useEffect(()=>{
    const onHash=()=>setRoute(location.hash)
    window.addEventListener('hashchange',onHash)
    return ()=>window.removeEventListener('hashchange',onHash)
  },[])
  useEffect(()=>{
    document.title=active[1]+' · CutWitness'
    window.scrollTo(0,0)
  },[active])
  const openCase=(caseId:string, name:FilterName)=>{location.hash='/scope/'+caseId+'/'+name}
  return <>
    <header className="mast">
      <div className="site-frame mast-row">
        <Brand/>
        <nav aria-label="主面板">
          {nav.map(([slug,label,Icon])=><a key={slug} href={'#/'+slug} aria-current={slug===active[0]?'page':undefined}>
            <Icon size={17}/>{label}
          </a>)}
        </nav>
        <div className="build-info">
          <span><i/>{location.protocol==='file:'?'离线版':'实测数据'}</span>
          <a href={repo} target="_blank" rel="noreferrer">GitHub <ExternalLink size={14}/></a>
        </div>
      </div>
    </header>
    <main className="site-frame page">
      {active[0]==='v4'?<Generalization tab={id} subset={filter} item={caseId}/>:active[0]==='synthesis'?<Synthesis tab={id} subset={filter} item={caseId}/>:active[0]==='matrix'?<Matrix openCase={openCase}/>:active[0]==='lab'?<Lab study={id} strategy={filter} caseId={caseId}/>:active[0]==='cli'?<Guide/>:
        <Microscope key={sample.id+mode} sample={sample} filter={mode} openCase={openCase}/>}
    </main>
    <footer className="site-frame foot">
      <span><CircleDot size={12}/> CutWitness <ChevronRight size={12}/><a href={repo+'/tree/'+data.tag} target="_blank" rel="noreferrer">{data.tag}</a>
      <a href={repo+'/tree/v2-study-freeze'} target="_blank" rel="noreferrer">v2-study-freeze</a>
      <a href={repo+'/tree/v3-study-freeze'} target="_blank" rel="noreferrer">v3-study-freeze</a>
      <a href={repo+'/tree/v4-generalization-freeze'} target="_blank" rel="noreferrer">v4-generalization-freeze</a></span>
      <span>SHA256 {data.freeze.slice(0,12)} · MIT</span>
    </footer>
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)
