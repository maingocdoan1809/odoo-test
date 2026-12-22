import { useState } from 'react';
import { Alert, Checkbox, Paper } from '@mui/material';
import FactCheckRounded from '@mui/icons-material/FactCheckRounded';
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded';
import { actions, errorText, useRefresh } from '../api';
import { isActive, type RecipeCase, type SessionDetail } from '../model';
import { Control, FilterChips, Next, NumberTile, State } from '../ui';
import { StepList } from '../steps';
import { AgentWork, Empty, Heading } from './shared';

const filters=[['all','Tất cả'],['selected','Đã chọn'],['writes','Có lệnh ghi'],['todo','Chưa chuẩn bị']] as const;
type Props={detail:SessionDetail;agent:boolean;onRun:()=>void;onCopy:(command:string)=>void;onNotice:(text:string)=>void};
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
 const working=isActive(preparing);
 const prepared=chosen.filter(c=>c.approved);
 const shown=ready.filter(c=>filter==='all'||(filter==='selected'&&selected.includes(c.id))||(filter==='writes'&&c.writes>0)||(filter==='todo'&&!c.approved));
 const confirm=async()=>{
  setBusy(true);
  try{
   const made=await actions.confirm(detail.id,chosen.map(c=>c.id));
   await refresh();
   if(!made.prepare)onRun();                                  // everything chosen is already prepared
  }catch(failure){onNotice(errorText(failure))}finally{setBusy(false)}
 };
 if(!ready.length)return <Empty title="Xác nhận testcase" text="Phiên này chưa có case sẵn sàng." command={'oqa analyze show '+detail.analysis} onCopy={onCopy}/>;
 const commands=prepared.reduce((sum,c)=>sum+c.commands,0),writes=prepared.reduce((sum,c)=>sum+c.writes,0);
 return <>
  <Heading title="Xác nhận testcase" sub={<><code>{detail.source}</code> · {ready.length} case sẵn sàng</>}
   action={<div className="heading-actions">
    {(prepared.length>0||detail.confirmed?.length)&&<Control tone="tonal" startIcon={<PlayArrowRounded/>} onClick={onRun}>Sang màn Chạy</Control>}
    <Control tone="filled" startIcon={<FactCheckRounded/>} disabled={!chosen.length||busy||working} onClick={confirm}>Xác nhận và chuẩn bị ({chosen.length} case)</Control>
   </div>}/>
  {preparing&&<AgentWork request={preparing} agent={agent}/>}
  {detail.cases.some(c=>c.changed)&&<Alert severity="warning" sx={{mb:2}}>Recipe đã đổi sau khi chuẩn bị: {detail.cases.filter(c=>c.changed).map(c=>c.id).join(', ')}. Xác nhận lại để chuẩn bị lại.</Alert>}
  <div className="totals"><NumberTile kind="ok" label="Case sẽ test" value={chosen.length}/><NumberTile kind="info" label="AI cần đánh giá" value={chosen.filter(c=>!c.approved||c.handoff).length}/>
   <NumberTile kind="idle" label="Lệnh đã chuẩn bị" value={commands}/><NumberTile kind="block" label="Lệnh có thể ghi" value={writes}/></div>
   <Paper elevation={0} className="product-card plan-list">
    <div className="product-card-top"><h2>Case sẽ test</h2><small>{shown.length} case</small></div>
    <div className="plan-toolbar"><FilterChips options={filters} value={filter} onChange={setFilter}/>
     <Control onClick={()=>setPicked(chosen.length===ready.length?[]:ready.map(c=>c.id))}>{chosen.length===ready.length?'Bỏ chọn tất cả':'Chọn tất cả'}</Control></div>
    {shown.map(c=><CaseRow key={c.id} c={c} checked={selected.includes(c.id)} locked={working} onChange={on=>setPicked(on?[...selected,c.id]:selected.filter(id=>id!==c.id))}/>)}
    {!shown.length&&<p className="muted">Không có case trong bộ lọc này.</p>}
   </Paper>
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
    <StepList steps={c.steps.map(s=>{
     const checks=c.checks.filter(x=>x.step===s.n);
     return {n:s.n,action:s.action,expected:s.expected,checks,resultLabel:'Cách kiểm tra',
      result:s.expected&&!checks.length?(c.recipe?'Chưa có lệnh kiểm tra, AI sẽ đánh giá khi chạy.':'Chưa có script, AI sẽ đánh giá khi chạy.'):undefined};
    })}/></div>
  </details></div>;
}
