import type {Grade,Turn} from './data'
import type {Base,Bill,CI} from './v3'

export const splits={dev:'开发集',blind:'合成留出',real:'旧实采',new:'新盲测'}
export const populations={recovery:'旧恢复题',real:'旧实采',new:'新盲测'}
export const names={rtk_log_ref:'RTK Log Ref',head_tail:'Head+Tail',field_aware_v1:'Field Aware',cegis_auto_v1:'v3 · 字面键',cegis_generic_v2:'v4 · 结构槽'}
export const methods={host:'v2 普遍补读',gate:'v3 异质门控',anchor:'v4 主体锚定'}
export const bases:Base[]=['rtk_log_ref','head_tail','context_mode_ref']
export const reasons:Record<string,string>={
  unresolved_entity:'主体未解析',no_hidden_target:'无隐藏目标行',visible_support:'可见证据已支持',
  no_new_binding:'没有新增绑定',already_agrees:'与首答一致',unfolded:'未折叠',over_budget:'完整行超限',read:'补回原行'
}
export type Split=keyof typeof splits
export type Population=keyof typeof populations
export type Method=keyof typeof methods
type Measure={limit:number;strict:number;rate:number;saving:number;visible:number;flips:number;raw:number}
type Example={id:string;question:string;before:Grade;grade:Grade;diff:[string,string][];views:string[];kind:string}
type Series={summary:Record<string,Measure&{ci:Record<string,CI>}>;curve:Measure[];frontier:Measure[];items:Example[]}
type Evidence={index:number;text:string;shown:boolean;target:boolean;decisive:boolean}
type ErrorTrace={id:string;base:Base;target:string;stage:string;question:string;rule:string;sides:{
  truth:boolean;initial:boolean;marked:boolean;final:boolean;evidence:Evidence[];retrieved:Evidence[];
  current:{first:boolean;anchor:boolean;gate:boolean;reason:string;extra:string}
}[]}
type Stream={stdout:string;stderr:string;exit:number;events:{line:number;subject:string;target:boolean;state:string;truth:boolean}[];replica:string[]}
export type Capture={id:string;tool:string;target:string;version:string;question:string;argv:string[];sides:Stream[]}
type Decision={query:{entity:string;actions:string[];order:string};tokens:number;extra:string;indices:number[];reason:string;hidden_hits:number;visible_hits:number}
export type Trial={id:string;side:string;base:Base;split:Population;policy:'gate'|'host';truth:boolean;question:string;initial:boolean|null;
  answer:boolean|null;turns:Turn[];strict:boolean;extra:string;read_tokens:number
  anchor:{answer:boolean|null;turn:Turn|null;decision:Decision}}
type Summary={comparisons:Record<Base|'pooled',Record<string,Omit<Bill,'original_strict'>&{total_per_net:number|null}>>;
  costs:Record<Method,{initial:number;reads:number;max_payload:number;over384:number}>}
export type Bounds=[number|null,number|null]
export type StudyV4={
  commit:string;captures:Capture[];cpu:Record<Split,Series>;harms:ErrorTrace[];
  bounds:Record<Population,Record<Method,Record<string,Bounds>>>;
  llm:{summary:Record<Population,Summary>;rows:Trial[]};
  certificate:{folds:{held:string;held_ids:string[];baseline:number;remaining:number;rules:string[]}[];support:Record<string,number>}
}
export const keys=<T extends object>(o:T)=>Object.keys(o) as Array<keyof T>
export const answer=(b:boolean|null)=>b===null?'未解析':b?'YES':'NO'
