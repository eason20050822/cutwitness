import type {Archive, Grade, Turn} from './data'

export type Split = 'blind'|'real'|'dev'
export type Population = 'recovery'|'real'
export type Base = 'head_tail'|'rtk_log_ref'|'context_mode_ref'
export type Arm = Base|'pooled'
export type Strategy = 'host'|'gate'|'auto'
export type CI = [number, number]
export type Measure = {
  strict:number; rate:number; saving:number; rate_ci:CI; saving_ci:CI; pairs:number
  flips:number; drift:number; visible_tokens:number; raw_tokens:number
}
export type Point = {rules:string[];tokens:number;extra_mean:number;saving:number;strict:number;rate:number}
export type Trial = {key:string;delta:number;gain:string[];verified:boolean}
type Proof = {
  id:string; question:string; kept:number[]; attempts:number; diff:string[][]
  candidates:string[];previous:string;kept_views:string[]
}
type Audit = {
  id:string;question:string;kind:string;before:Grade;after:Grade;visible:number[]
  raw:number[];change:string[][];views:string[]
}
export type Bill = {
  n:number;before:number;after:number;gained:number;lost:number;net:number;delta:number
  input:number;output:number;ms:number;rate:number;before_rate:number
  input_per_net:number|null;output_per_net:number|null;ms_per_net:number|null
  end_ms:number;single_lost:number;single_gained:number;accuracy:number
  nonpositive_draws:number;ci:Record<string,CI|null>
  original_strict:{n:number;before:number;after:number;gained:number;lost:number}
}
export type RecordV3 = {
  id:string;side:'a'|'b';base:Base;split:Population;policy:Strategy;tool:string
  question:string;strict:boolean;truth:boolean;initial:boolean|null;answer:boolean|null
  initial_correct:boolean;correct:boolean;cause:string;extra:string;read_tokens:number
  groups:{members:number[];shown:number[];variable:string[];mark:string;eligible:number[]}[]
  indices:number[];marker_tokens:number;turns:Turn[];prep_ms:number
}
export type StudyV3 = {
  certificate:{
    base:string;limit:number;flips:number;path:Point[];pareto:Point[];selected:Point
    search:{order:string[];tested:number;feasible:number}
  }
  transitions:{key:string;delta:number;examples:Proof[];trials:Trial[]}[]
  cpu:Record<Split,{summary:Record<string,Measure>;items:Audit[]}>
  llm:{
    server:Archive['server'];rows:RecordV3[]
    summary:Record<Population,{comparisons:Record<Arm,Record<string,Bill>>}>
  }
}
export const num = (x:number|null, digits=1) => x===null?'—':x.toLocaleString('en-US',{maximumFractionDigits:digits})
export const pp = (x:number) => (x>0?'+':'')+(100*x).toFixed(1)
export const range = (v:CI|null, delta=false) => v ? '['+v.map(x=>delta?pp(x):(x*100).toFixed(1)).join(', ')+']' : '—'
export const strategies:Record<Arm,string> = {
  pooled:'三基座汇总', head_tail:'Head+Tail', rtk_log_ref:'RTK Log Ref',context_mode_ref:'Context Mode Ref'
}
export const cpuArms:Record<string,string> = {
  rtk_log_ref:'RTK Log Ref',head_tail:'Head+Tail',field_aware_v1:'Field Aware',cegis_auto_v1:'CEGIS Auto'
}
