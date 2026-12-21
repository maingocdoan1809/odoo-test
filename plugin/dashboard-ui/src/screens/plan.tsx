import { useState, type MouseEvent } from 'react';
import { Alert, Chip, Paper } from '@mui/material';
import DocumentScannerRounded from '@mui/icons-material/DocumentScannerRounded';
import FactCheckRounded from '@mui/icons-material/FactCheckRounded';
import SendRounded from '@mui/icons-material/SendRounded';
import BlockRounded from '@mui/icons-material/BlockRounded';
import UndoRounded from '@mui/icons-material/UndoRounded';
import { actions, useRefresh } from '../api';
import type { AnalysisCase, AnalysisDetail, RequestInfo, SessionInfo, WorkspaceInfo } from '../model';
import { Control, Next, NumberTile, State } from '../ui';
import { AgentWork, Empty, Heading } from './shared';
import { QuestionCard } from './questions';
import { useFeedback } from './feedback';

const filters=[['all','Tất cả'],['ready','Sẵn sàng'],['info','Cần thông tin']] as const;
type Props={workspace:WorkspaceInfo;detail:AnalysisDetail|undefined;requests:RequestInfo[];agent:boolean;onCopy:(command:string)=>void;onSession:(id:string)=>void};
// The result of analysing a workbook: cases by sheet, their steps with the cell each statement comes from, and the questions.
export function AnalyzeView({workspace,detail,requests,agent,onCopy,onSession}:Props){
 const [filter,setFilter]=useState<(typeof filters)[number][0]>('all');
 const [error,setError]=useState('');
 const refresh=useRefresh();
 const feedback=useFeedback(detail,workspace.name);
 const analysis=detail?.analysis;
 if(!detail)return <Empty title="Phân tích testcase" text="Đang đọc phân tích." command="oqa analyze show" onCopy={onCopy}/>;
 if(!analysis)return <><Heading title="Phân tích testcase" sub={<code>{detail.id}</code>}/>
  <Paper elevation={0} className="product-card"><h2>Chưa có analysis</h2><p className="muted">File đã được đọc ({detail.sheets.map(s=>s.name).join(', ')}) nhưng agent chưa gửi analysis.</p>
   {requests.filter(r=>r.type==='analyze').slice(0,1).map(r=><AgentWork key={r.id} request={r} agent={agent}/>)}</Paper>
  <Next text="Agent viết analysis rồi gửi lên." command={'oqa analyze submit DRAFT --ws '+workspace.name} onCopy={onCopy}/></>;
 const cases=analysis.cases;
 const ready=cases.filter(c=>c.verdict==='ready'),info=cases.filter(c=>c.verdict==='needs_info'),skipped=cases.filter(c=>c.verdict==='skip');
 const shown=cases.filter(c=>filter==='all'||(filter==='ready'&&c.verdict==='ready')||(filter==='info'&&c.verdict==='needs_info'));
 const sheets=[...new Set(shown.map(c=>c.sheet))];
 const session:SessionInfo|undefined=workspace.sessions.find(s=>s.analysis===detail.id);
 const asked=requests.find(r=>r.type==='start'&&r.params.analysis===detail.id);
 const start=async()=>{
  try{await actions.request('start',{workspace:workspace.name,analysis:detail.id});await refresh()}catch(failure){setError(failure instanceof Error?failure.message:String(failure))}
 };
const sending=requests.find(r=>r.type==='answer'&&r.params.analysis===detail.id);
 const working=sending&&(sending.status==='pending'||sending.status==='running');
 const sendButton=<Control tone={feedback.changes?'filled':'tonal'} startIcon={<SendRounded/>} disabled={!feedback.changes||feedback.busy||Boolean(working)} onClick={feedback.send}>
  Gửi yêu cầu cho AI{feedback.changes?' ('+feedback.skipped.length+' bỏ qua · '+feedback.filled+' trả lời)':''}</Control>;
 const action=session?<Control tone="filled" startIcon={<FactCheckRounded/>} onClick={()=>onSession(session.id)}>Mở phiên {session.id}</Control>:
  <Control tone="filled" startIcon={<FactCheckRounded/>} disabled={!ready.length||asked?.status==='pending'||asked?.status==='running'} onClick={start}>Soạn recipe và tạo phiên</Control>;
 return <>
  <Heading title="Phân tích testcase" sub={<><code>{analysis.source.file}</code> · {new Set(cases.map(c=>c.sheet)).size} sheet · {cases.length} case</>} action={<div className="heading-actions">{sendButton}{action}</div>}/>
  {error&&<Alert severity="error" sx={{mb:2}}>{error}</Alert>}
  {asked&&<AgentWork request={asked} agent={agent}/>}
  <div className="product-grid plan-grid">
   <Paper elevation={0} className="product-card plan-list">
    <div className="product-card-top"><h2>Case theo sheet</h2><small>{shown.length} case</small></div>
    <div className="plan-toolbar"><div className="filters">{filters.map(([key,label])=><Chip key={key} label={label} clickable aria-pressed={filter===key} color={filter===key?'primary':'default'} onClick={()=>setFilter(key)}/>)}</div></div>
    {sheets.map(sheet=><details className="sheet" key={sheet} open>
     <summary><span className="chevron"/><strong>Sheet {sheet}</strong><small>{shown.filter(c=>c.sheet===sheet).length} case</small></summary>
     {shown.filter(c=>c.sheet===sheet).map(c=><CaseRow key={c.id} c={c} skipped={feedback.skipped.includes(c.id)} onToggle={()=>feedback.toggleSkip(c.id)}/>)}
    </details>)}
    {!shown.length&&<p className="muted">Không có case trong bộ lọc này.</p>}
   </Paper>
   <aside className="plan-aside" aria-label="Kết quả phân tích">
    <Paper elevation={0} className="product-card plan-summary">
     <div className="product-card-top"><h2>Kết quả phân tích</h2><DocumentScannerRounded className="mi"/></div>
     <div className="plan-totals"><NumberTile kind="ok" label="Sẵn sàng" value={ready.length}/><NumberTile kind="info" value={info.length}/><NumberTile kind="idle" label="Bị loại" value={skipped.length}/></div>
    </Paper>
    <QuestionCard feedback={feedback} request={sending} agent={agent}/>
   </aside>
  </div>
  <Next text={session?'Duyệt recipe của phiên.':'Agent soạn recipe cho các case sẵn sàng.'} command={session?'oqa recipe check '+session.id:'oqa start '+workspace.name+' --analysis '+detail.id} onCopy={onCopy}/>
 </>;
}
function CaseRow({c,skipped,onToggle}:{c:AnalysisCase;skipped:boolean;onToggle:()=>void}){
 const toggle=(event:MouseEvent)=>{event.preventDefault();event.stopPropagation();onToggle()};
 return <div className={'case-row'+(skipped?' skipped':'')+' has-skip'}><details><summary><span className="chevron"/><code>{c.id}</code><strong>{c.title}</strong>
  {skipped?<State kind="idle">Sẽ bỏ qua</State>:c.verdict==='needs_info'?<State kind="info"/>:c.verdict==='skip'?<State kind="idle">Bị loại</State>:<State kind="ok">{c.steps.length} bước · Sẵn sàng</State>}
  {c.verdict==='skip'?<span/>:<Control size="small" startIcon={skipped?<UndoRounded/>:<BlockRounded/>} onClick={toggle} aria-label={(skipped?'Không bỏ qua ':'Bỏ qua ')+c.id}>{skipped?'Không bỏ qua':'Bỏ qua case'}</Control>}</summary>
  <div className="expansion">{c.verdict==='skip'?<Alert severity="info">{c.skip_reason}</Alert>:c.steps.map(s=><div key={s.n} className="plan-step"><strong>{s.n}. {s.action}</strong>
   {s.expected&&<p className="muted">Mong đợi: {s.expected}</p>}
   <code className="quote muted">{s.action_source.ref} · “{s.action_source.quote}”</code>
   {s.expected_source&&<code className="quote muted">{s.expected_source.ref} · “{s.expected_source.quote}”</code>}</div>)}
   {c.questions.map(q=><Alert key={q.text} severity="warning">{q.text}</Alert>)}</div>
 </details></div>;
}
