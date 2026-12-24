import { memo, useState } from 'react';
import { Alert, FormControlLabel, LinearProgress, Paper, Switch, TextField } from '@mui/material';
import FactCheckRounded from '@mui/icons-material/FactCheckRounded';
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded';
import SendRounded from '@mui/icons-material/SendRounded';
import BlockRounded from '@mui/icons-material/BlockRounded';
import UndoRounded from '@mui/icons-material/UndoRounded';
import { actions, errorText, useRefresh } from '../api';
import { isActive, loadsText, type AnalysisCase, type Loads, type AnalysisDetail, type RequestInfo, type SessionInfo, type WorkspaceInfo } from '../model';
import { Control, FilterChips, Next, NumberTile, State } from '../ui';
import { StepList } from '../steps';
import { AgentWork, Empty, Heading } from './shared';
import { QuestionCard } from './questions';
import { useFeedback } from './feedback';

const filters=[['all','Tất cả'],['ready','Sẵn sàng'],['info','Cần thông tin'],['skip','Bỏ qua']] as const;
type Props={workspace:WorkspaceInfo;detail:AnalysisDetail|undefined;requests:RequestInfo[];agent:boolean;onCopy:(command:string)=>void;onSession:(id:string)=>void;onRun:(id:string)=>void};
// The result of analysing a workbook: cases by sheet, their steps with the cell each statement comes from, and the questions.
export function AnalyzeView({workspace,detail,requests,agent,onCopy,onSession,onRun}:Props){
 const [headless,setHeadless]=useState(false);
 const [starting,setStarting]=useState(false);
 const [filter,setFilter]=useState<(typeof filters)[number][0]>('all');
 const [query,setQuery]=useState('');
 const [error,setError]=useState('');
 const refresh=useRefresh();
 const feedback=useFeedback(detail,workspace.name);
 const analysis=detail?.analysis;
 if(!detail)return <Empty title="Phân tích testcase" text="Đang đọc phân tích." command="oqa analyze show" onCopy={onCopy}/>;
 const request=requests.find(r=>r.type==='analyze'&&r.params.analysis===detail.id);
 if(!analysis)return <><Heading title="Phân tích testcase" sub={<code>{detail.id}</code>}/>
  <Paper elevation={0} className="product-card"><h2>Chờ kết quả phân tích</h2>
   {request?.status==='running'&&<LinearProgress aria-label="Đang đọc testcase"/>}<p className="muted">File đã được đọc ({detail.sheets.map(s=>s.name).join(', ')}) nhưng agent chưa gửi analysis.</p>
   {request&&<AgentWork request={request} agent={agent}/>}</Paper>
  <Next text="Agent viết analysis rồi gửi lên." command={'oqa analyze submit DRAFT --ws '+workspace.name} onCopy={onCopy}/></>;
 const cases=analysis.cases;
 const total=detail.total??cases.length;
 const percent=total?Math.floor(cases.length*100/total):0;
 const verdict=(c:AnalysisCase)=>feedback.skipped.includes(c.id)?'skip':c.verdict==='needs_info'?'info':c.verdict;
 const ready=cases.filter(c=>verdict(c)==='ready'),info=cases.filter(c=>verdict(c)==='info'),skipped=cases.filter(c=>verdict(c)==='skip');
 const shown=cases.filter(c=>(filter==='all'||filter===verdict(c))&&
  [c.id,c.title,c.sheet].some(text=>text.toLowerCase().includes(query.trim().toLowerCase())));
 const sheets=[...new Set(shown.map(c=>c.sheet))];
 const session:SessionInfo|undefined=workspace.sessions.find(s=>s.id===detail.currentSession);
 const open=async()=>{
  try{const made=await actions.openSession(workspace.name,detail.id);await refresh();onSession(made.session)}catch(failure){setError(errorText(failure))}
 };
 // Run is the go-ahead: the session is opened, the ready cases are chosen and the run starts.
 const run=async()=>{
  setStarting(true);setError('');
  try{
   const made=await actions.openSession(workspace.name,detail.id);
   await actions.confirm(made.session,ready.map(c=>c.id));
   await actions.session(made.session,'run',{headless});
   await refresh();
   onRun(made.session);
  }catch(failure){setError(errorText(failure));setStarting(false)}
 };
 const sending=requests.find(r=>r.type==='answer'&&r.params.analysis===detail.id);
 const working=isActive(sending);
 const sendButton=<Control tone={feedback.changes?'filled':'tonal'} startIcon={<SendRounded/>} disabled={!detail.analysed||!feedback.changes||feedback.busy||working} onClick={feedback.send}>
  Gửi yêu cầu cho AI{feedback.changes?' ('+feedback.skipped.length+' bỏ qua · '+feedback.filled+' trả lời)':''}</Control>;
 const blocked=working||Boolean(feedback.changes)||feedback.busy;
 const full=(c:AnalysisCase)=>{const left=detail.scripts[c.id];return Boolean(left)&&!Object.keys(left!).length};
 const loads:Loads={};
 for(const c of ready)for(const [model,count] of Object.entries(detail.data[c.id]??{}))loads[model]=(loads[model]??0)+count;
 const canRun=!session||session.phase==='ready';
 const hide=canRun&&<FormControlLabel control={<Switch size="small" checked={headless} onChange={(_,v)=>setHeadless(v)}/>} label="Ẩn cửa sổ browser"/>;
 const action=!canRun?<Control tone="filled" startIcon={<FactCheckRounded/>} disabled={blocked} onClick={open}>Mở phiên</Control>:
  <Control tone="filled" startIcon={<PlayArrowRounded/>} disabled={!detail.analysed||!ready.length||blocked||starting} onClick={run}>Run ({ready.length} case)</Control>;
 return <>
  <Heading title="Phân tích testcase" sub={<><code>{analysis.source.file}</code> · {new Set(cases.map(c=>c.sheet)).size} sheet · {cases.length} case</>} action={<div className="heading-actions">{hide}{sendButton}{action}</div>}/>
  {error&&<Alert severity="error" sx={{mb:2}}>{error}</Alert>}
  {!detail.analysed&&<Paper elevation={0} className="product-card">
   <div className="product-card-top"><h2 aria-live="polite">Đã phân tích {cases.length}/{total} case</h2><strong>{percent}%</strong></div>
   <LinearProgress aria-label="Tiến độ phân tích" variant="determinate" value={percent}/>
   <p className="muted">Bạn có thể chọn bỏ qua và điền câu trả lời ngay. Bấm “Gửi yêu cầu cho AI” sau khi phân tích xong.</p>
  </Paper>}
  {Object.keys(loads).length>0&&<Alert severity="info" sx={{mb:2}}>Khi chạy, tool chuẩn bị dữ liệu trong database {workspace.db}: {loadsText(loads)}. Bản ghi có sẵn khớp điều kiện thì dùng lại, thiếu thì tạo thêm. Bản ghi thật thừa trong phạm vi đo thì ẩn tạm, người khác cũng không thấy trong lúc đó. Xong case thì trả lại như cũ. Bấm Run là đồng ý.</Alert>}
  {ready.some(c=>detail.loose[c.id])&&<Alert severity="warning" sx={{mb:2}}>{ready.filter(c=>detail.loose[c.id]).length} case có bước kiểm tra lỏng hơn testcase. Mở từng case để xem lý do trước khi Run.</Alert>}
  {ready.some(c=>detail.assumed[c.id])&&<Alert severity="warning" sx={{mb:2}}>{ready.filter(c=>detail.assumed[c.id]).length} case có dữ liệu do AI tự điền vì testcase không ghi. Mở từng case để xem, sai thì gửi yêu cầu sửa trước khi Run.</Alert>}
  <div className="totals"><NumberTile kind="ok" label="Sẵn sàng" value={ready.length}/><NumberTile kind="info" value={info.length}/><NumberTile kind="idle" label="Bỏ qua" value={skipped.length}/>
   <NumberTile kind="ok" label="Script chạy hết" value={ready.filter(full).length}/><NumberTile kind="info" label="Cần AI làm tiếp" value={ready.filter(c=>!full(c)).length}/></div>
  <div className="plan-grid">
   <Paper elevation={0} className="product-card plan-list">
    <div className="product-card-top"><h2>Case theo sheet</h2><small>{shown.length} case</small></div>
    <div className="plan-toolbar"><FilterChips options={filters} value={filter} onChange={setFilter}/>
     <TextField size="small" type="search" placeholder="Tìm mã, tên case hoặc sheet" value={query} onChange={e=>setQuery(e.target.value)} slotProps={{htmlInput:{'aria-label':'Tìm mã, tên case hoặc sheet'}}}/>
    </div>
    {sheets.map(sheet=><details className="sheet" key={sheet} open>
     <summary><span className="chevron"/><strong>Sheet {sheet}</strong><small>{shown.filter(c=>c.sheet===sheet).length} case</small></summary>
     {shown.filter(c=>c.sheet===sheet).map(c=><CaseRow key={c.id} c={c} script={detail.scripts[c.id]} loads={detail.data[c.id]} assumed={detail.assumed[c.id]} loose={detail.loose[c.id]} skipped={feedback.skipped.includes(c.id)} onToggle={feedback.toggleSkip}/>)}
    </details>)}
    {!shown.length&&<p className="muted">Không có case trong bộ lọc này.</p>}
   </Paper>
   <aside className="plan-aside" aria-label="Việc cần xử lý">
    {!detail.analysed&&request&&<AgentWork request={request} agent={agent}/>}
    <QuestionCard feedback={feedback} request={sending} agent={agent}/>
   </aside>
  </div>
  {detail.analysed&&<Next text="Trả lời các câu còn thiếu rồi bấm Run." command={'oqa start '+workspace.name+' --analysis '+detail.id} onCopy={onCopy}/>}
 </>;
}
// Drawn again only when its case or its skip changes. The steps of a closed case are not in the page at all.
const CaseRow=memo(function CaseRow({c,script,loads,assumed,loose,skipped,onToggle}:{c:AnalysisCase;script?:Record<string,string>|null;loads?:Loads;assumed?:Record<string,string>;loose?:Record<string,string>;skipped:boolean;onToggle:(id:string)=>void}){
 const [open,setOpen]=useState(false);
 return <div className={'case-row'+(skipped?' skipped':'')}><details onToggle={event=>setOpen(event.currentTarget.open)}><summary><span className="chevron"/><code>{c.id}</code><strong>{c.title}</strong>
  {c.verdict==='skip'?<State kind="idle">Đã bỏ qua</State>:skipped?<State kind="idle">Sẽ bỏ qua</State>:c.verdict==='needs_info'?<State kind="info"/>:<State kind={script&&!Object.keys(script).length?'ok':'info'}>{c.steps.length} bước · {!script?'Script chưa xong':Object.keys(script).length?'AI làm bước '+Object.keys(script).join(', '):'Chạy hết'}</State>}</summary>
  {open&&<div className="expansion">{c.verdict==='skip'?<Alert severity="info">{c.skip_reason}</Alert>:<StepList steps={c.steps.map(s=>({n:s.n,action:s.action,expected:s.expected,resultLabel:'Trích từ file',source:s.expected?null:s.action_source,
   result:s.expected_source&&<span className="quote"><code>{s.expected_source.ref}</code> “{s.expected_source.quote}”</span>}))}/>}
   {Object.entries(script??{}).map(([n,why])=><p key={n}>AI làm bước {n} · {why}</p>)}
   {c.role&&<p>Vai trò · {c.role}</p>}{c.precondition&&<p>Điều kiện · {c.precondition}</p>}{c.data&&<p>Dữ liệu · {c.data}</p>}{loads&&<p>Dữ liệu cần có · {loadsText(loads)}</p>}
   {Object.entries(loose??{}).map(([n,why])=><Alert key={'loose'+n} severity="warning">Bước {n} kiểm tra lỏng hơn testcase: {why}</Alert>)}
   {Object.entries(assumed??{}).map(([name,why])=><Alert key={name} severity="warning">AI tự điền {name}: {why}</Alert>)}
   {c.bd_note&&<p>Basic Design · {c.bd_note}</p>}
   {c.bd_refs?.map((b,i)=><div className="bd-ref" key={i}>
    <strong>BD · {b.screen}{b.step?' · Bước '+b.step:''}</strong>
    <code className="quote">{b.source} · {b.ref} · “{b.quote}”</code>
    {b.conflict&&<Alert severity={b.resolution?'info':'warning'}>{b.conflict}{b.resolution&&<p>Đã xác nhận · {b.resolution}</p>}</Alert>}
   </div>)}
   {c.questions.map(q=><Alert key={q.ref+q.text} severity="warning">{q.text}</Alert>)}</div>}
 </details>{c.verdict!=='skip'&&<Control size="small" startIcon={skipped?<UndoRounded/>:<BlockRounded/>} onClick={()=>onToggle(c.id)} aria-label={(skipped?'Không bỏ qua ':'Bỏ qua ')+c.id}>{skipped?'Không bỏ qua':'Bỏ qua'}</Control>}</div>;
});
