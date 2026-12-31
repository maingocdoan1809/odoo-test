import { useState, type ReactNode } from 'react';
import { ButtonBase } from '@mui/material';
import CheckRounded from '@mui/icons-material/CheckRounded';
import ExpandMoreRounded from '@mui/icons-material/ExpandMoreRounded';
import { actualText, checkText, commandLine, duration, labels, outputLine, type Check, type Logged, type Status,type StepDef } from './model';
import { State, symbols } from './ui';

// One step of a case, drawn the same way on every screen. An operation is one line; a check opens "Mong đợi" beside what the tool will check or what it saw.
export type StepView={n:number;action:string;expected:string;state?:Status;resultLabel?:string;result?:ReactNode;checks?:Check[];judgedBy?:'tool'|'ai';log?:Logged[];extra?:ReactNode;origin?:StepDef;source?:{ref:string;quote:string}|null};

// The comparisons made by the tool, so the user can see whether they prove the expected result.
function Checks({items}:{items:Check[]}){
 return <ul className="checks">{items.map((item,i)=><li key={i} data-ok={item.ok} title={item.op+' '+JSON.stringify(item.args)}>{checkText(item)}</li>)}</ul>;
}
export function StepLog({entries}:{entries:Logged[]}){
 const [open,setOpen]=useState(false);
 return <div className="step-log">
  <ButtonBase className="step-log-toggle" aria-expanded={open} onClick={()=>setOpen(!open)}><ExpandMoreRounded className="mi"/>{open?'Ẩn lệnh':'Xem '+entries.length+' lệnh gần nhất'}</ButtonBase>
  {open&&entries.map(entry=><LogRow key={entry.command+entry.at} entry={entry}/>)}
 </div>;
}
export function LogRow({entry}:{entry:Logged}){
 return <div className={'log-row'+(entry.running||entry.ok?'':' bad')}><code>{commandLine(entry.op,entry.input)}</code>
  <small>{outputLine(entry)}{duration(entry.ms)?' · '+duration(entry.ms):''}</small></div>;
}
function Marker({n,state='idle'}:{n:number;state?:Status}){
 const Icon=symbols[state];
 return <span className={'step-marker '+state} aria-label={'Bước '+n+' · '+labels[state]}>{state==='ok'?<CheckRounded className="mi"/>:state==='idle'?null:<Icon className="mi"/>}</span>;
}
export function resultOf(actual:unknown,fallback:string){return actual===null||actual===undefined||actual===''?fallback:actualText(actual)}

// `openStep` folds the list to one open step (the run screen); without it every step is open.
export function StepList({steps,openStep,onOpen}:{steps:StepView[];openStep?:number;onOpen?:(n:number)=>void}){
 return <ol className="steps-list">{steps.map(s=>{
  const body=Boolean(s.expected||s.checks?.length||s.extra||s.log?.length||s.origin);
  const open=body&&(!onOpen||openStep===s.n);
  const head=<><Marker n={s.n} state={s.state}/><small className="step-n">Bước {s.n}</small><strong>{s.action}</strong>{s.source&&<code className="step-source" title={s.source.quote}>{s.source.ref}</code>}
   {s.judgedBy==='ai'&&<State kind="info">AI đánh giá</State>}{onOpen&&body&&<ExpandMoreRounded className="mi step-caret"/>}</>;
  return <li key={s.n} className={'step-item'+(s.expected?' check':'')} data-state={s.state} data-open={open}>
   {onOpen?<ButtonBase className="step-head" aria-current={s.state==='live'?'step':undefined} aria-expanded={open} onClick={()=>onOpen(open?-1:s.n)}>{head}</ButtonBase>:<div className="step-head">{head}</div>}
   {open&&<div className="step-body">
    {s.origin&&<div className="step-origin">{[s.origin.action_source,s.origin.expected_source].filter((o,i,all)=>o&&!(i&&o.ref===all[0]?.ref&&o.quote===all[0]?.quote)).map((o,i)=>o&&<div key={i}><code>{o.ref}</code> {o.quote}</div>)}</div>}
    {(s.expected||s.checks?.length)&&<dl className="step-facts">
     <div><dt>Mong đợi</dt><dd>{s.expected}</dd></div>
     {(s.result||Boolean(s.checks?.length))&&<div><dt>{s.resultLabel??'Thực tế'}</dt><dd>{s.result}{Boolean(s.checks?.length)&&<Checks items={s.checks!}/>}</dd></div>}
    </dl>}
    {s.extra}
    {s.log&&s.log.length>0&&<StepLog entries={s.log}/>}
   </div>}
   {!open&&s.state==='live'&&s.log?.at(-1)&&<div className="step-body"><LogRow entry={s.log.at(-1)!}/></div>}
  </li>;
 })}</ol>;
}
