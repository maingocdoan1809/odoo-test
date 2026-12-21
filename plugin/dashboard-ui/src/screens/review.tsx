import { useState } from 'react';
import { Alert, Checkbox, Chip, Paper } from '@mui/material';
import FactCheckRounded from '@mui/icons-material/FactCheckRounded';
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded';
import { actions, useRefresh } from '../api';
import type { RecipeCase, RequestInfo, SessionDetail } from '../model';
import { Control, Next, NumberTile, State } from '../ui';
import { AgentWork, Empty, Heading } from './shared';

const filters=[['all','Tất cả'],['selected','Đã chọn'],['writes','Có lệnh ghi'],['todo','Chưa chuẩn bị']] as const;
type Props={detail:SessionDetail;requests:RequestInfo[];agent:boolean;onRun:()=>void;onCopy:(command:string)=>void;onNotice:(text:string)=>void};
// The user confirms which testcases to test. This is not a test run and not a second approval: the system prepares what the cases need
// (the agent writes their recipes) and the user presses Chạy when it is ready.
export function ReviewView({detail,agent,onRun,onCopy,onNotice}:Props){
 const ready=detail.cases.filter(c=>c.verdict==='ready');
 const [picked,setPicked]=useState<string[]|null>(null);
 const [filter,setFilter]=useState<(typeof filters)[number][0]>('all');
 const [busy,setBusy]=useState(false);
 const refresh=useRefresh();
 const selected=picked??detail.confirmed??ready.map(c=>c.id);
 const chosen=ready.filter(c=>selected.includes(c.id));
 const preparing=detail.requests.find(r=>r.type==='start');
 const working=preparing&&(preparing.status==='pending'||preparing.status==='running');
 const prepared=chosen.filter(c=>c.approved);
 const shown=ready.filter(c=>filter==='all'||(filter==='selected'&&selected.includes(c.id))||(filter==='writes'&&c.writes>0)||(filter==='todo'&&!c.approved));
 const confirm=async()=>{
  setBusy(true);
  try{
   const made=await actions.confirm(detail.id,chosen.map(c=>c.id));
   await refresh();
   if(!made.prepare)onRun();                                  // everything chosen is already prepared
  }catch(failure){onNotice(failure instanceof Error?failure.message:String(failure))}finally{setBusy(false)}
 };
 if(!ready.length)return <Empty title="Xác nhận testcase" text="Phiên này chưa có case sẵn sàng." command={'oqa analyze show '+detail.analysis} onCopy={onCopy}/>;
 const commands=prepared.reduce((sum,c)=>sum+c.commands,0),writes=prepared.reduce((sum,c)=>sum+c.writes,0);
 return <>
  <Heading title="Xác nhận testcase" sub={<><code>{detail.source}</code> · {ready.length} case sẵn sàng</>}
   action={<div className="heading-actions">
    {(prepared.length>0||detail.confirmed?.length)&&<Control tone="tonal" startIcon={<PlayArrowRounded/>} onClick={onRun}>Sang màn Chạy</Control>}
    <Control tone="filled" startIcon={<FactCheckRounded/>} disabled={!chosen.length||busy||Boolean(working)} onClick={confirm}>Xác nhận và chuẩn bị ({chosen.length} case)</Control>
   </div>}/>
  {preparing&&<AgentWork request={preparing} agent={agent}/>}
  <div className="product-grid plan-grid">
   <Paper elevation={0} className="product-card plan-list">
    <div className="product-card-top"><h2>Case sẽ test</h2><small>{shown.length} case</small></div>
    <div className="plan-toolbar"><div className="filters">{filters.map(([key,label])=><Chip key={key} label={label} clickable aria-pressed={filter===key} color={filter===key?'primary':'default'} onClick={()=>setFilter(key)}/>)}</div>
     <Control onClick={()=>setPicked(chosen.length===ready.length?[]:ready.map(c=>c.id))}>{chosen.length===ready.length?'Bỏ chọn tất cả':'Chọn tất cả'}</Control></div>
    {shown.map(c=><CaseRow key={c.id} c={c} checked={selected.includes(c.id)} locked={Boolean(working)} onChange={on=>setPicked(on?[...selected,c.id]:selected.filter(id=>id!==c.id))}/>)}
    {!shown.length&&<p className="muted">Không có case trong bộ lọc này.</p>}
   </Paper>
   <aside className="plan-aside" aria-label="Tóm tắt">
    <Paper elevation={0} className="product-card plan-summary">
     <div className="product-card-top"><h2>Phạm vi kiểm thử</h2><FactCheckRounded className="mi"/></div>
     <div className="plan-totals"><NumberTile kind="ok" label="Case sẽ test" value={chosen.length}/><NumberTile kind="idle" label="Đã chuẩn bị" value={prepared.length}/>
      <NumberTile kind="block" label="Lệnh có thể ghi" value={writes}/></div>
     <div className="plan-actions"><small className="muted">{commands} lệnh đã chuẩn bị cho {prepared.length} case. Khi bấm Chạy, AI sẽ tiếp tục những case còn thiếu script.</small></div>
    </Paper>
    {detail.cases.some(c=>c.changed)&&<Alert severity="warning">Recipe đã đổi sau khi chuẩn bị: {detail.cases.filter(c=>c.changed).map(c=>c.id).join(', ')}. Xác nhận lại để chuẩn bị lại.</Alert>}
   </aside>
  </div>
  <Next text="Xác nhận testcase, chuẩn bị xong thì chạy." command={'oqa run '+detail.id} onCopy={onCopy}/>
 </>;
}
function RecipeRow(c:RecipeCase){
 if(!c.recipe)return <State kind="idle">AI điều khiển nếu thiếu script</State>;
 if(c.problems.length)return <State kind="fail">{c.problems.length} lỗi</State>;
 if(c.changed)return <State kind="block">Đổi sau chuẩn bị</State>;
 if(c.handoff)return <State kind="info">{c.commands} lệnh rồi AI tiếp tục</State>;
 return c.approved?<State kind="ok">{c.commands} lệnh · {c.writes} ghi</State>:<State kind="idle">Đang chuẩn bị</State>;
}
function CaseRow({c,checked,locked,onChange}:{c:RecipeCase;checked:boolean;locked:boolean;onChange:(on:boolean)=>void}){
 return <div className="case-row"><Checkbox size="small" checked={checked} disabled={locked} inputProps={{'aria-label':'Chọn '+c.id}} onChange={(_,on)=>onChange(on)}/>
  <details><summary><span className="chevron"/><code>{c.id}</code><strong>{c.title}</strong>{RecipeRow(c)}</summary>
   <div className="expansion">{c.problems.map(p=><Alert key={p} severity="error">{p}</Alert>)}
    {c.steps.map(s=><div key={s.n} className="plan-step"><strong>{s.n}. {s.action}</strong>{s.expected&&<p className="muted">Mong đợi: {s.expected}</p>}</div>)}</div>
  </details></div>;
}
