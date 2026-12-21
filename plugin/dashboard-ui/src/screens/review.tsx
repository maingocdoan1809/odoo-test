import { useState } from 'react';
import { Alert, Checkbox, Chip, Paper } from '@mui/material';
import FactCheckRounded from '@mui/icons-material/FactCheckRounded';
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded';
import { actions, useJob, useRefresh } from '../api';
import type { RecipeCase, RequestInfo, SessionDetail } from '../model';
import { Control, Next, NumberTile, State } from '../ui';
import { AgentWork, Empty, Heading, MissingRecipes } from './shared';

const filters=[['all','Tất cả'],['selected','Đã chọn'],['writes','Có lệnh ghi'],['problems','Có lỗi']] as const;
type Props={detail:SessionDetail;requests:RequestInfo[];agent:boolean;onRun:()=>void;onCopy:(command:string)=>void;onNotice:(text:string)=>void};
// The user's decision: look at each recipe (commands, which ones may write data, what the check found) and approve. Nothing runs here.
export function ReviewView({detail,requests,agent,onRun,onCopy,onNotice}:Props){
 const ready=detail.cases.filter(c=>c.verdict==='ready');
 const [picked,setPicked]=useState<string[]|null>(null);
 const [filter,setFilter]=useState<(typeof filters)[number][0]>('all');
 const [jobId,setJob]=useState<string>();
 const job=useJob(jobId).data;
 const refresh=useRefresh();
 const withRecipe=ready.filter(c=>c.recipe);
 const selected=picked??withRecipe.filter(c=>!c.approved).map(c=>c.id).concat(picked===null&&withRecipe.every(c=>c.approved)?withRecipe.map(c=>c.id):[]);
 const chosen=withRecipe.filter(c=>selected.includes(c.id));
 const shown=ready.filter(c=>filter==='all'||(filter==='selected'&&selected.includes(c.id))||(filter==='writes'&&c.writes>0)||(filter==='problems'&&c.problems.length>0));
 const asked=requests.find(r=>r.type==='start'&&r.params.analysis===detail.analysis);
 const go=async(action:'check'|'approve')=>{
  try{setJob((await actions.session(detail.id,action,{cases:chosen.map(c=>c.id)})).id);void refresh()}catch(failure){onNotice(failure instanceof Error?failure.message:String(failure))}
 };
 const ask=async()=>{
  try{await actions.request('start',{workspace:detail.workspace,analysis:detail.analysis,session:detail.id});await refresh()}catch(failure){onNotice(failure instanceof Error?failure.message:String(failure))}
 };
 if(!ready.length)return <Empty title="Duyệt recipe" text="Phiên này chưa có case sẵn sàng." command={'oqa analyze show '+detail.analysis} onCopy={onCopy}/>;
 const commands=chosen.reduce((sum,c)=>sum+c.commands,0),writes=chosen.reduce((sum,c)=>sum+c.writes,0);
 const running=job?.status==='running';
 return <>
  <Heading title="Duyệt recipe" sub={<><code>{detail.source}</code> · {ready.length} case sẵn sàng</>}
   action={detail.approved?<Control tone="filled" startIcon={<PlayArrowRounded/>} onClick={onRun}>Sang màn Chạy</Control>:
    <Control tone="filled" startIcon={<FactCheckRounded/>} disabled={!chosen.length||running||chosen.some(c=>c.problems.length>0)} onClick={()=>go('approve')}>Duyệt recipe</Control>}/>
  {asked&&!withRecipe.length&&<AgentWork request={asked} agent={agent}/>}
  {withRecipe.length>0&&<MissingRecipes detail={detail} agent={agent} asked={detail.requests.find(r=>r.type==='start')} onAsk={ask}/>}
  <div className="product-grid plan-grid">
   <Paper elevation={0} className="product-card plan-list">
    <div className="product-card-top"><h2>Danh sách recipe</h2><small>{shown.length} case</small></div>
    <div className="plan-toolbar"><div className="filters">{filters.map(([key,label])=><Chip key={key} label={label} clickable aria-pressed={filter===key} color={filter===key?'primary':'default'} onClick={()=>setFilter(key)}/>)}</div>
     <Control onClick={()=>setPicked(selected.length===withRecipe.length?[]:withRecipe.map(c=>c.id))}>{selected.length===withRecipe.length?'Bỏ chọn tất cả':'Chọn tất cả'}</Control></div>
    {shown.map(c=><RecipeRow key={c.id} c={c} checked={selected.includes(c.id)} onChange={on=>setPicked(on?[...selected,c.id]:selected.filter(id=>id!==c.id))}/>)}
    {!shown.length&&<p className="muted">Không có case trong bộ lọc này.</p>}
   </Paper>
   <aside className="plan-aside" aria-label="Tóm tắt phê duyệt">
    <Paper elevation={0} className="product-card plan-summary">
     <div className="product-card-top"><h2>Phạm vi kiểm thử</h2><FactCheckRounded className="mi"/></div>
     <div className="plan-totals"><NumberTile kind="ok" label="Case được chọn" value={chosen.length}/><NumberTile kind="idle" label="Tổng lệnh" value={commands}/>
      <NumberTile kind="block" label="Lệnh có thể ghi" value={writes}/></div>
     <div className="plan-approval"><State kind={detail.approved?'ok':'idle'}>{detail.approved?'Đã duyệt':'Chưa duyệt'}</State>{detail.approvedAt&&<small>{detail.approvedAt}</small>}</div>
     <div className="plan-actions">
      <Control tone="tonal" disabled={!chosen.length||running} onClick={()=>go('check')}>{running?'Đang kiểm tra':'Kiểm tra recipe'}</Control>
      <small className="muted">Kiểm tra chạy mô phỏng form bằng onchange của Odoo (2-3 giây mỗi form) để bắt field bắt buộc còn thiếu. Duyệt đóng băng recipe: sửa thì phải duyệt lại.</small>
     </div>
    </Paper>
    {job&&<Paper elevation={0} className="product-card job-card"><div className="product-card-top"><h2>{job.label}</h2><State kind={job.status==='running'?'live':job.status==='done'?'ok':'fail'}/></div>
     <pre className="job-output">{job.output.join('\n')||'...'}</pre></Paper>}
    {detail.cases.some(c=>c.changed)&&<Alert severity="warning">Có recipe đã đổi sau khi duyệt: {detail.cases.filter(c=>c.changed).map(c=>c.id).join(', ')}. Duyệt lại trước khi chạy.</Alert>}
   </aside>
  </div>
  <Next text={detail.approved?'Chạy các case đã duyệt.':'Duyệt các recipe đã chọn.'} command={detail.approved?'oqa run '+detail.id:'oqa recipe approve '+detail.id} onCopy={onCopy}/>
 </>;
}
function RecipeRow({c,checked,onChange}:{c:RecipeCase;checked:boolean;onChange:(on:boolean)=>void}){
 return <div className="case-row"><Checkbox size="small" checked={checked} disabled={!c.recipe} inputProps={{'aria-label':'Chọn '+c.id}} onChange={(_,on)=>onChange(on)}/>
  <details><summary><span className="chevron"/><code>{c.id}</code><strong>{c.title}</strong>
   {!c.recipe?<State kind="idle">Chưa có recipe</State>:c.problems.length?<State kind="fail">{c.problems.length} lỗi</State>:c.approved?<State kind="ok">Đã duyệt</State>:c.changed?<State kind="block">Đổi sau duyệt</State>:<small>{c.commands} lệnh · {c.writes} ghi</small>}</summary>
   <div className="expansion">{c.problems.map(p=><Alert key={p} severity="error">{p}</Alert>)}
    {c.steps.map(s=><div key={s.n} className="plan-step"><strong>{s.n}. {s.action}</strong>{s.expected&&<p className="muted">Mong đợi: {s.expected}</p>}</div>)}</div>
  </details></div>;
}
