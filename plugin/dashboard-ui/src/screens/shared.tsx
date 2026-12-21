import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Alert, CircularProgress, LinearProgress, Paper } from '@mui/material';
import CheckCircleRounded from '@mui/icons-material/CheckCircleRounded';
import CheckRounded from '@mui/icons-material/CheckRounded';
import ErrorRounded from '@mui/icons-material/ErrorRounded';
import PsychologyRounded from '@mui/icons-material/PsychologyRounded';
import { clock, shortTime, type RequestInfo, type SessionDetail } from '../model';
import { Control } from '../ui';
import { Next } from '../ui';

export function Heading({title,sub,action}:{title:string;sub?:ReactNode;action?:ReactNode}){
 return <div className="heading"><div><h1>{title}</h1>{sub&&<p className="muted">{sub}</p>}</div>{action}</div>;
}
export function Empty({title,text,command,onCopy}:{title:string;text:string;command:string;onCopy:(command:string)=>void}){
 return <><Heading title={title}/><p className="panel">{text}</p><Next text="Tiếp tục trong CLI." command={command} onCopy={onCopy}/></>;
}
// [while it works, when it is done, when it failed]
const titles:Record<RequestInfo['type'],[string,string,string]>={
 bd:['Đang phân tích Basic Design','Đã phân tích Basic Design','Chưa phân tích được Basic Design'],
 analyze:['Đang phân tích testcase','Đã phân tích xong','Không phân tích được'],
 answer:['Đang phân tích lại theo câu trả lời','Đã phân tích lại','Không phân tích lại được'],
 start:['Đang soạn recipe','Đã soạn recipe xong','Không soạn được recipe'],
 repair:['Đang sửa lệnh bị dừng','Đã gửi bản sửa','Không sửa được lệnh'],
};
// Re-render every second while something is running, so the elapsed time moves.
function useNow(active:boolean){
 const [now,setNow]=useState(()=>Date.now());
 useEffect(()=>{
  if(!active)return;
  const timer=window.setInterval(()=>setNow(Date.now()),1000);
  return ()=>window.clearInterval(timer);
 },[active]);
 return now;
}
// Work an agent is doing for the page: a loading bar, the steps it reports, and the thoughts it shares as it goes.
// The agent is the Claude, Codex or agy session that ran /odoo-test:dashboard; it writes these lines with `oqa dashboard note`.
export function AgentWork({request,agent,children,compact}:{request:RequestInfo;agent:boolean;children?:ReactNode;compact?:boolean}){
 const labels=request.params.mode==='drive'?['AI đang điều khiển','AI đã ghi kết quả','AI chưa hoàn thành case']:titles[request.type];
 const active=request.status==='pending'||request.status==='running';
 const now=useNow(active);
 const feed=useRef<HTMLDivElement>(null);
 const logged=request.messages.filter(m=>m.kind!=='thought');
 const steps=request.status==='failed'?logged.slice(0,-1):logged;        // the last line of a failure is the error box below
 const thoughts=request.messages.filter(m=>m.kind==='thought');
 useEffect(()=>{feed.current?.scrollTo({top:feed.current.scrollHeight,behavior:'smooth'})},[thoughts.length]);
 const seconds=Math.max(0,Math.floor(((active?now:request.updated*1000)-request.created*1000)/1000));
 const status=request.status==='pending'?(agent?'Đang chờ agent nhận việc':'Chưa có agent'):request.status==='running'?'Agent đang làm việc':request.status==='done'?'Hoàn tất':'Thất bại';
 const Icon=request.status==='done'?CheckCircleRounded:request.status==='failed'?ErrorRounded:null;
 if(compact){
  const last=thoughts.at(-1)?.text??logged.at(-1)?.text;
  const note=request.status==='pending'&&!agent?'Gọi /odoo-test:dashboard trong Claude, Codex hoặc agy để agent nhận việc.':request.status==='failed'?request.messages.at(-1)?.text:last;
  return <Paper elevation={0} className={'agent-compact '+request.status} aria-live="polite" aria-busy={active}>
   <span className="work-icon">{Icon?<Icon/>:<CircularProgress size={16} thickness={6}/>}</span>
   <strong>{labels[request.status==='done'?1:request.status==='failed'?2:0]}</strong>
   <small>{status} · {clock(seconds)}</small>
   {note&&<span className="agent-compact-note" title={note}>{note}</span>}
  </Paper>;
 }
 return <Paper elevation={0} className={'product-card agent-work '+request.status} aria-live="polite" aria-busy={active}>
  <div className="work-head">
   <span className="work-icon">{Icon?<Icon/>:<CircularProgress size={26} thickness={5}/>}</span>
   <div><h3>{labels[request.status==='done'?1:request.status==='failed'?2:0]}</h3><small>{status} · {clock(seconds)}</small></div>
  </div>
  {active&&<LinearProgress className="work-bar"/>}
  {request.status==='pending'&&!agent&&<Alert severity="warning">Chưa có agent. Trong Claude, Codex hoặc agy, gọi <code>/odoo-test:dashboard</code> để agent nhận việc từ trang này.</Alert>}
  {steps.length>0&&<ol className="work-steps">{steps.map((m,i)=>{
   const current=active&&i===steps.length-1;
   return <li key={m.at+m.text} className={current?'current':'done'}>{current?<CircularProgress size={14} thickness={6}/>:<CheckRounded className="mi"/>}<span>{m.text}</span><small>{shortTime.format(m.at*1000)}</small></li>;
  })}</ol>}
  {(thoughts.length>0||active)&&<div className="thought-block">
   <div className="thought-title"><PsychologyRounded className="mi"/>Suy nghĩ của agent</div>
   <div className="thought-feed" ref={feed}>
    {thoughts.map(m=><p key={m.at+m.text} className="thought-line">{m.text}</p>)}
    {active&&<p className="thought-line typing" aria-hidden="true"><span/><span/><span/></p>}
    {!thoughts.length&&!active&&<p className="muted">Agent không ghi chú gì.</p>}
   </div>
  </div>}
  {request.status==='failed'&&request.messages.at(-1)&&<Alert severity="error">{request.messages.at(-1)!.text}</Alert>}
  {!active&&children&&<div className="work-actions">{children}</div>}
 </Paper>;
}

// The cases of a session that are ready but have no approved recipe are not tested yet: this asks the agent to write them.
export function MissingRecipes({detail,agent,onAsk,asked}:{detail:SessionDetail;agent:boolean;onAsk:()=>void;asked?:RequestInfo}){
 const left=detail.cases.filter(c=>detail.unapproved.includes(c.id)&&!c.changed&&(!c.recipe||c.problems.length>0)).length;
 const working=asked&&(asked.status==='pending'||asked.status==='running');
 if(working)return <AgentWork request={asked} agent={agent}/>;
 if(!left)return null;
 return <Alert className="missing-recipes" severity="warning" action={<Control tone="tonal" onClick={onAsk}>Chuẩn bị script cho các case còn lại</Control>}>
  <strong>{left} case chưa có script.</strong> Vẫn chạy được: khi chạy, AI tự điều khiển các case này. Chuẩn bị trước để chạy ổn định hơn.
 </Alert>;
}
