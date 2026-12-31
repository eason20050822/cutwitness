import { gunzipSync, strFromU8 } from 'fflate'
import payload from './evidence.b64?raw'
import type {Studies} from './Study'
import type {StudyV3} from './v3'
import type {StudyV4} from './v4'

export const filters = [
  'identity', 'head_tail', 'error_grep', 'rtk_log_ref', 'context_mode_ref', 'field_aware_v1',
] as const
export type FilterName = typeof filters[number]
export const labels: Record<FilterName, string> = {
  identity: '全文', head_tail: '首尾截断', error_grep: 'Error grep',
  rtk_log_ref: 'RTK Log', context_mode_ref: 'Context Mode', field_aware_v1: 'Field Aware',
}
export type Grade = 'clear' | 'strict' | 'canonical' | 'invariant_break'
export type Frame = {
  kept: number[]
  visible: [string,string]
  tokens: [number,number]
  bytes: [number,number]
  removed: number[]
  ms: number
}
export type Run = {
  grade: Grade; saved: number; frames: Frame[]; witness: unknown
  pytest: string; attempts: number; elapsed_ms: number
}
export type Sample = {
  id: string; split: 'dev'|'blind'|'real'; template: string; suite: string
  question: string; kind: 'flip'|'invariant'; source: string
  input: [string[],string[]]; truth: [boolean,boolean]; tokens: [number,number]
  runs: Record<FilterName,Run>
}
export type Cell = {
  pairs:number; flips:number; strict:number; canonical:number; drift:number
  saved:number; shrink:number|null
}
export type Arm = Exclude<FilterName,'error_grep'>
export type Scores = {
  n:number; pairs:number; exact:number; ci:[number,number]; first_exact:number
  raw_exact:number; invariant_break:number; wrong_assertion:number; invalid:number
  full_also_wrong:number; lost_vs_full:number; recovered_vs_full:number; correct:number
  reads:number; initial_correct:number; over_budget:number; tokens:number
  tokens_per_correct:number|null; p95_ms:number; warm_p95_ms:number
  transitions:Record<string,number>; delta:number; delta_ci:[number,number]
}
export type Turn = {
  messages: {role:string;content:string}[]; elapsed_ms:number
  response: {choices:{message:{content:string}}[];usage:{prompt_tokens:number;completion_tokens:number;total_tokens:number}}
}
export type Trial = {
  id:string; template:string; side:'a'|'b'; kind:string; filter:Arm
  truth:boolean; answer:boolean|null; over_budget:boolean; first_correct:boolean
  correct:boolean; view_tokens:number; read_tokens:number; tokens:number; turns:Turn[]
  elapsed_ms:number; cold:boolean
}
export type Archive = {
  summary:Record<Arm,Scores>; rows:Trial[]; resamples:number
  server:{model:string;sha256:string;device:string;startup_ms:number}
}
type Dataset = {
  samples:Sample[]; matrix:Record<'blind'|'real',Record<FilterName,Cell>>
  llm:Archive; v2: Studies; v3: StudyV3; v4: StudyV4; tag:string; freeze:string
}
export const data:Dataset = JSON.parse(strFromU8(gunzipSync(
  Uint8Array.from(atob(payload.trim()), c=>c.charCodeAt(0))
)))
export const percent = (x:number) => (x*100).toFixed(1)+'%'
