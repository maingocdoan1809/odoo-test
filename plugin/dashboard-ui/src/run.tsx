import { Finding, Original, technical } from './findings';
import { useEffect, useRef, useState } from 'react';
import { Alert, Box, ButtonBase, FormControlLabel, LinearProgress, MenuItem, Paper, Switch, TextField } from '@mui/material';
import PsychologyRounded from '@mui/icons-material/PsychologyRounded';
import PauseRounded from '@mui/icons-material/PauseRounded';
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded';
import StopRounded from '@mui/icons-material/StopRounded';
import ReplayRounded from '@mui/icons-material/ReplayRounded';
import AssessmentRounded from '@mui/icons-material/AssessmentRounded';
import MyLocationRounded from '@mui/icons-material/MyLocationRounded';
import { actions, errorText, evidenceUrl, liveUrl, useJob, useRefresh } from './api';
import { caseStatus, clock, commandLine, inScope, isActive, labels, stepStatus, totals, untested, type CaseResult, type RecipeCase, type SessionDetail, type Status, type WorkspaceInfo } from './model';
import { StepList, resultOf } from './steps';
import { AgentWork, Heading } from './screens/shared';
import { Control, Disc, Evidence, FilterChips, Gallery, Next, NumberTile, State, type Photo, type Shot } from './ui';

type ViewProps={detail:SessionDetail;workspace:WorkspaceInfo;agent:boolean;onNavigate:(step:string)=>void;onCopy:(command:string)=>void;onNotice:(text:string)=>void};
type Filter='all'|'done'|'waiting'|'errors';
const filters:[Filter,string][]=[['all','Tất cả'],['done','Đã chạy'],['waiting','Chưa chạy'],['errors','Có lỗi']];

export function RunView({detail,workspace,agent,note,onChat,onNavigate,onCopy,onNotice}:ViewProps&{note?:string;onChat:()=>void}){
 const [caseId,setCase]=useState<string|null>(null);
 const [filter,setFilter]=useState<Filter>('all');
 const [query,setQuery]=useState('');
 const board=useRef<HTMLDivElement>(null);
 const [confirm,setConfirm]=useState(false);
 const [headless,setHeadless]=useState(false);
 const [parallel,setParallel]=useState(3);
 const [photo,setPhoto]=useState<Photo|null>(null);
 const [jobId,setJob]=useState<string>();
 const refresh=useRefresh();
 const job=useJob(jobId).data;
 const scope=inScope(detail);
 const live=detail.run.active;                                                    // the cases on screen now, one for each browser
 const current=detail.run.paused?.case??live[0]?.case??
  scope.find(c=>['RUNNING','PAUSED'].includes(detail.results[c.id]?.status))?.id;
 const active=scope.find(c=>c.id===current);
 const selected=scope.find(c=>c.id===caseId)??active??scope[0];
 const choose=(id:string|null)=>{
  setCase(id===current?null:id);
  if(window.innerWidth<1000)board.current?.scrollIntoView({block:'start'});      // beside the list on a wide screen, under it on a narrow one
 };
 const kind:Status=detail.phase==='running'?'live':detail.phase==='paused'?'pause':detail.phase==='done'?'ok':'idle';
 const count=totals(detail);
 const {run}=detail;
 const finished=count.ok+count.fail+count.block+count.review;
 const percent=scope.length?Math.floor(finished/scope.length*100):0;
 const activeStep=current?detail.cases.find(c=>c.id===current)?.steps.find(s=>s.n===live[0]?.step):undefined;
 const paused=run.paused;
 const driving=paused?.mode==='drive';
 const looking=paused?.mode==='look';
 const driveRequest=detail.requests.find(r=>looking?r.type==='look':r.type==='repair'&&r.params.case===paused?.case);
 const driveActive=isActive(driveRequest);
 const left=untested(detail);
 const partial=kind==='idle'&&Object.keys(detail.results).length>0;                 // some cases ran, some did not
 const waiting=detail.runnable.filter(id=>!detail.results[id]).length;
 const asked=scope.filter(c=>detail.results[c.id]?.status==='PAUSED').length;       // stuck cases on their own screens, while the others run
 const reviewed=detail.requests.filter(r=>r.type==='review'&&r.params.case&&isActive(r)).map(r=>r.params.case);   // did not pass: the AI looks at them now
 const queued=kind==='live'&&run.waitsFor;                                         // another session tests on the same database
 const onlyAi=kind==='live'&&!live.length&&asked>0;
 const onlyReview=kind==='live'&&!live.length&&!asked&&reviewed.length>0;
 const title=queued?'Đang xếp hàng':onlyReview?'AI đang xem '+reviewed.length+' case không đạt':onlyAi?'Chờ AI sửa '+asked+' case':kind==='live'?live.length>1?'Đang chạy '+live.length+' case cùng lúc':active?.title??'Đang chạy':looking?'Chờ AI chấm ảnh':driving?'AI điều khiển · '+paused.case:kind==='pause'?(paused?'Tạm dừng ở '+paused.case+' · '+paused.command:'Phiên đã tạm dừng'):kind==='ok'?(count.review?'Phiên đã xong, còn '+count.review+' case chờ bạn duyệt':'Phiên đã hoàn tất'):
  partial?'Đã chạy '+Object.keys(detail.results).length+'/'+scope.length+' case, còn '+left+' chưa test':'Phiên đang chờ chạy';
 const activity=queued?'Phiên '+run.waitsFor+' đang chạy trên cùng database. Phiên này tự chạy khi phiên kia xong.':onlyReview?'Script sai thì AI sửa và case chạy lại ngay. Màn hình sai thì kết quả được giữ.':onlyAi?'Các case khác đã chạy xong. AI sửa xong case nào thì case đó tự chạy tiếp.':kind==='live'?live.length>1?'Mỗi case dùng một browser riêng. Bấm vào case để xem trực tiếp.'+(asked?' '+asked+' case đang chờ AI sửa.':''):activeStep?.action??'Đang thao tác trên '+workspace.name+'.':looking?'Các script đã chạy xong. AI xem ảnh những bước máy không so được, rồi phiên tự hoàn tất.':driving?(driveActive?(agent?'AI tiếp tục trên màn hình hiện tại.':'Đang chờ agent. Mở skill dashboard để nhận case.'):'Bấm Tiếp tục để gửi lại yêu cầu cho AI.'):kind==='pause'?(paused?.error??'Một lệnh không tìm thấy control. Agent sửa xong thì phiên tự chạy tiếp.'):
  kind==='ok'?'Xem kết quả và bằng chứng trong báo cáo.':partial?(waiting?'Bấm Chạy tiếp để chạy '+waiting+' case còn lại.':'Kiểm tra các script đã thay đổi sau khi duyệt.'):
  'Bấm Chạy test. AI sẽ tiếp tục nếu thiếu một phần hoặc toàn bộ script.';
 const startRequest=detail.requests.find(r=>r.type==='start');
 const start=async(action:'run'|'resume'|'rerun')=>{
  try{setJob((await actions.session(detail.id,action,{headless,parallel})).id)}catch(error){onNotice(errorText(error))}
 };
 const again=async(id:string)=>{
  try{setJob((await actions.session(detail.id,'rerun',{headless,case:id})).id);onNotice(id+' sẽ chạy lại trong lượt đang chạy.')}catch(error){onNotice(errorText(error))}
 };
 const decide=async(id:string,action:'accept'|'reject')=>{
  try{setJob((await actions.session(detail.id,action,{case:id})).id)}catch(error){onNotice(errorText(error))}
 };
 const stop=async()=>{setConfirm(false);try{await actions.session(detail.id,'stop');onNotice('Đã yêu cầu dừng sau lệnh hiện tại.')}catch(error){onNotice(String(error))}};
 useEffect(()=>{
  const handleKey=(event:KeyboardEvent)=>{
   if(photo||event.altKey||event.ctrlKey||event.metaKey||!['j','k'].includes(event.key))return;
   if(event.target instanceof HTMLElement&&event.target.matches('input,select,textarea,[contenteditable]'))return;
   if(!scope.length||!selected)return;
   event.preventDefault();
   const offset=event.key==='j'?1:-1;
   choose(scope[(scope.findIndex(c=>c.id===selected.id)+offset+scope.length)%scope.length].id);
   setFilter('all');
  };
  window.addEventListener('keydown',handleKey);
  return ()=>window.removeEventListener('keydown',handleKey);
 },[photo,scope,selected,current]);
 const visible=scope.filter(c=>{
  const state=caseStatus(detail,c.id);
  const matches=filter==='all'||(filter==='waiting'&&state==='idle')||
   (filter==='done'&&['ok','fail','block','review'].includes(state))||(filter==='errors'&&['fail','block','review'].includes(state));
  return matches&&(c.id+' '+c.title).toLowerCase().includes(query.trim().toLowerCase());
 });
 const failedJob=job&&job.status==='failed'&&job.exit!==20&&job.exit!==10&&job.exit!==11&&job.exit!==12;
 return <>
  <Heading title="Chạy kiểm thử" sub={<><code>{detail.source}</code> · {scope.length} case</>} action={<div className="heading-actions">
     {(kind==='live'||(kind==='pause'&&driveActive))&&(confirm?<>
      <small>Dừng sau lệnh hiện tại?</small><Control tone="tonal" startIcon={<StopRounded/>} onClick={stop}>Xác nhận dừng</Control><Control onClick={()=>setConfirm(false)}>Hủy</Control>
     </>:<Control tone="tonal" startIcon={<PauseRounded/>} onClick={()=>setConfirm(true)}>Dừng test</Control>)}
     {kind==='pause'&&!(driving&&driveActive)&&<Control tone="filled" startIcon={<PlayArrowRounded/>} onClick={()=>start('resume')}>Tiếp tục</Control>}
     {kind==='ok'&&<><Control tone="filled" startIcon={<AssessmentRounded/>} onClick={()=>onNavigate('report')}>Xem báo cáo</Control>
      {count.fail+count.block>0&&<Control tone="tonal" startIcon={<ReplayRounded/>} onClick={()=>start('rerun')}>Chạy lại case lỗi</Control>}</>}
     {kind==='idle'&&<><FormControlLabel control={<Switch size="small" checked={headless} onChange={(_,v)=>setHeadless(v)}/>} label="Ẩn cửa sổ browser"/>
      <Control tone="filled" startIcon={<PlayArrowRounded/>} disabled={!waiting||job?.status==='running'} onClick={()=>start('run')}>{partial?'Chạy tiếp '+waiting+' case':'Chạy test'}</Control>
      <TextField select size="small" label="Số browser" value={parallel} onChange={e=>setParallel(Number(e.target.value))} sx={{minWidth:96}}
       title="Các case có đủ script và dữ liệu riêng chạy cùng lúc">{[1,2,3,4].map(n=><MenuItem key={n} value={n}>{n}</MenuItem>)}</TextField></>}
    </div>}/>
  {failedJob&&<Alert severity="error" sx={{mb:2}} onClose={()=>setJob(undefined)}>{job.output.slice(-4).join(' ')}</Alert>}
  <Paper component="section" elevation={0} className="console" aria-label="Tiến độ phiên">
   <div className="console-main">
    <State kind={kind}>{kind==='ok'?'Đã xong':labels[kind]}{live.length===1&&live[0].step?' · bước '+live[0].step:''}</State>
    <h2>{title}</h2><p className={kind==='pause'?'clamp':undefined}>{activity}</p>
    {kind==='pause'&&paused&&!driving&&<code>{commandLine(paused.op,paused.args)}</code>}
    {live.length>1&&<div className="live-cases">{live.map(item=><ButtonBase key={item.case} aria-pressed={item.case===selected?.id} onClick={()=>choose(item.case)}>
     <code>{item.case}</code>{item.step?' · bước '+item.step+'/'+scope.find(c=>c.id===item.case)?.steps.length:''}</ButtonBase>)}</div>}
    {note&&<ButtonBase className="console-note" onClick={onChat} title={note} aria-label={'AI đang làm: '+note+'. Mở khung chat'}><PsychologyRounded className="mi"/><span>{note}</span></ButtonBase>}
    <div className="console-progress"><LinearProgress variant="determinate" value={percent} aria-label="Tiến độ chạy case"/>
     <span>{finished}/{scope.length} case{run.total>0&&<> · {run.done}/{run.total} lệnh</>} · {clock(run.elapsed)}</span></div>
   </div>
   <div className="totals"><NumberTile kind="ok" value={count.ok}/><NumberTile kind="fail" value={count.fail}/>
    <NumberTile kind="block" value={count.block}/>{count.review>0&&<NumberTile kind="review" value={count.review}/>}<NumberTile kind="idle" label="Chưa xong" value={count.idle}/></div>
  </Paper>
  {selected?<div className="run-board">
   <Paper component="aside" elevation={0} className="case-rail" aria-label="Danh sách case">
    <div className="rail-tools"><div className="product-card-top"><h2>Danh sách case</h2><small>{visible.length}/{scope.length}</small></div>
     <TextField fullWidth size="small" type="search" placeholder="Tìm mã hoặc tên case" value={query} onChange={e=>setQuery(e.target.value)} slotProps={{htmlInput:{'aria-label':'Tìm mã hoặc tên case'}}}/>
     <FilterChips options={filters} value={filter} onChange={setFilter}/>
     {caseId&&current&&<Control size="small" tone="tonal" startIcon={<MyLocationRounded/>} onClick={()=>{setFilter('all');setQuery('');choose(null)}}>
      {kind==='pause'?'Về case đang tạm dừng':'Về case đang chạy'}</Control>}</div>
    <div className="rail-items">{visible.length?visible.map(c=>{
     const state=caseStatus(detail,c.id);
     return <ButtonBase key={c.id} className="rail-case" aria-pressed={c.id===selected.id} aria-label={c.id+' · '+c.title+' · '+labels[state]} title={labels[state]}
      onClick={()=>choose(c.id)}><Disc kind={state}/><span><code>{c.id}</code><span>{c.title}</span></span></ButtonBase>;
    }):<p className="muted">Không có case trong bộ lọc này.</p>}</div>
   </Paper>
   <div ref={board} className="run-anchor"><RunCase key={selected.id} detail={detail} agent={agent} c={selected} running={live.some(item=>item.case===selected.id)} onPhoto={setPhoto} onAgain={()=>again(selected.id)} onDecide={action=>decide(selected.id,action)}/></div>
  </div>:<p className="panel section">Chưa có case sẵn sàng. Quay lại Analyze và Duyệt.</p>}
  <Next text={kind==='live'?'Xem kết quả sau khi phiên hoàn tất.':kind==='pause'?'Tiếp tục từ lệnh đang dừng.':kind==='ok'?'Mở báo cáo kết quả.':'Chạy các case đã duyệt.'}
   command={'oqa '+(kind==='ok'||kind==='live'?'report '+detail.id:'run '+detail.id+(kind==='pause'?' --resume':''))} onCopy={onCopy}/>
  <Gallery photo={photo} onChange={setPhoto} onClose={()=>setPhoto(null)}/>
 </>;
}
// What a picture shows, from the name the tool gave it: `s12_034` outlines what was clicked or compared, `step-3-2` is the screen after the step.
const pictureOf=(path:string)=>{
 const name=(path.split(/[\\/]/).pop()??'').replace('.png','');
 return name.endsWith('_file')?'nội dung file':/^s\d+_(after|before)$/.test(name)||name.startsWith('step-')?'màn hình sau bước':/^s\d+_/.test(name)?'khoanh vùng':name.startsWith('look-')?'ảnh AI chấm':name;
};
// The pictures of one case: every shot its steps saved, oldest first. An action has the control it used first, then the screen after it.
export function caseShots(detail:SessionDetail,id:string):Shot[]{
 return (detail.results[id]?.steps??[]).flatMap(step=>step.shots.filter(Boolean).map(path=>({src:evidenceUrl(detail.id,path),step:step.n,label:'Bước '+step.n+' · '+pictureOf(path),about:'Bước '+step.n+'. '+step.action,actual:step.expected&&step.status==='PASS'?resultOf(step.actual,''):undefined})));
}
// What the case found before it passed: a PASS with a changed script counts only after the user has looked at both.
function FirstRun({first,waits,running,onDecide,onOpen}:{first:NonNullable<CaseResult['first']>;waits:boolean;running:boolean;onDecide:(action:'accept'|'reject')=>void;onOpen:(shots:string[])=>void}){
 const shots=first.attempts.flatMap(a=>a.shots);
 return <Alert severity={waits?'warning':'info'} sx={{mb:2}}>
  <strong>{waits?'Đạt sau khi đã fail. Chưa tính là PASS cho tới khi bạn duyệt.':first.decision?(first.decision.accepted?'Bạn đã duyệt ':'Bạn đã từ chối ')+first.decision.at:'Case này từng fail.'}</strong>
  {first.attempts.map(a=><div key={a.at}>{a.at} · {a.status} · {a.reason.split(/: (?=Locator |expected )| Call log:/)[0]}</div>)}
  <details><summary>{first.changes.length?'Script đã đổi '+first.changes.length+' chỗ':'Script không đổi'}</summary>
   {first.attempts.map(a=><pre key={a.at} className="finding-raw">{a.reason}</pre>)}
   {first.changes.map(line=><pre key={line} className="finding-raw">{line}</pre>)}</details>
  {shots.length>0&&<Box sx={{mt:1}}><Control size="small" onClick={()=>onOpen(shots)}>Xem ảnh lần fail</Control></Box>}
  {waits&&<Box sx={{mt:1,display:'flex',gap:1}}><Control tone="filled" disabled={running} onClick={()=>onDecide('accept')}>Duyệt là PASS</Control>
   <Control tone="tonal" disabled={running} onClick={()=>onDecide('reject')}>Giữ FAIL</Control></Box>}
 </Alert>;
}
function RunCase({detail,agent,c,running,onPhoto,onAgain,onDecide}:{detail:SessionDetail;agent:boolean;c:RecipeCase;running:boolean;onPhoto:(photo:Photo)=>void;onAgain:()=>void;onDecide:(action:'accept'|'reject')=>void}){
 const result=detail.results[c.id];
 const kind=caseStatus(detail,c.id);
 const [step,setStep]=useState<number|null>(null);
 const [picked,setPicked]=useState<{index:number;seen:number}|null>(null);
 const saved=caseShots(detail,c.id);
 const live=running&&detail.phase==='running';
 const liveStep=detail.run.active.find(item=>item.case===c.id)?.step;
 const shots:Shot[]=live?[...saved,{src:liveUrl(detail.id,c.id),label:'Trực tiếp',live:true}]:saved;
 const total=shots.length;
 const defaultStep=live?liveStep??c.steps.find(s=>stepStatus(result,s.n,false)==='idle')?.n??-1:kind==='fail'||kind==='block'?(result?.steps.find(s=>s.status==='FAIL'||s.status==='BLOCKED')?.n??c.steps.at(-1)?.n??-1):kind==='idle'?-1:c.steps.at(-1)?.n??-1;
 const visibleStep=step??defaultStep;
 const photoIndex=picked&&picked.seen===total?picked.index:Math.max(0,total-1);
 const log=detail.stepLog[c.id]??{};
 return <Paper component="section" elevation={0} className="product-card run-detail" aria-label="Chi tiết case">
  <div className="case-title"><code>{c.id}</code><State kind={kind}/><h2>{c.title}</h2></div>
  {detail.requests.filter(r=>(r.type==='repair'||r.type==='review')&&r.params.case===c.id).slice(0,1).map(r=><AgentWork key={r.id} request={r} agent={agent} compact/>)}
  {result?.first&&<FirstRun first={result.first} waits={result.status==='REVIEW'} running={detail.phase==='running'} onDecide={onDecide}
   onOpen={shots=>onPhoto({title:c.id+' · lần fail',index:0,items:shots.map((path,i)=>({src:evidenceUrl(detail.id,path),label:'Lần fail · ảnh '+(i+1)}))})}/>}
  {c.handoff&&<Alert severity="info" sx={{mb:2}}>Script chạy phần đầu. AI tiếp tục trên cùng màn hình.</Alert>}
  {detail.unapproved.includes(c.id)&&!c.handoff&&!c.changed&&<Alert severity="warning" sx={{mb:2}}>Nếu chưa có script hợp lệ khi chạy, AI sẽ điều khiển trình duyệt từ bước đầu.</Alert>}
  {result?.reason&&kind!=='ok'&&<Finding c={c} result={result}/>}
  {detail.phase==='running'&&(kind==='fail'||kind==='block')&&<Box sx={{mb:2}}><Control tone="tonal" startIcon={<ReplayRounded/>} onClick={onAgain}
   title="Chạy lại case này trong lượt đang chạy, sau khi script đã sửa và duyệt">Chạy lại case này</Control></Box>}
  <div className="case-columns">
   <StepList openStep={visibleStep} onOpen={n=>{setStep(n);const at=shots.findIndex(shot=>shot.step===n);if(at>=0)setPicked({index:at,seen:total})}} steps={c.steps.map(def=>{
    const state=live&&liveStep===def.n?'live':stepStatus(result,def.n,true);
    const done=result?.steps.find(s=>s.n===def.n);
    return {n:def.n,action:def.action,expected:def.expected,state,log:log[String(def.n)],checks:done?.checks,judgedBy:done?.judged_by,origin:def,
     result:(state==='fail'||state==='block')&&technical(done?.actual)?'Không đạt, xem phần giải thích phía trên':resultOf(done?.actual,state==='live'?'Đang thao tác':done&&!def.expected&&done.status==='DONE'?'Đã thực hiện':'Chưa thực hiện')};
   })}/>
   <Evidence title={c.id} items={shots} index={photoIndex} live={live} onIndex={index=>setPicked(index>=total-1?null:{index,seen:total})}
    onOpen={index=>onPhoto({title:c.id+' · '+c.title,index,items:shots})}/>
  </div>
  <Original session={detail.id} caseId={c.id}/>
 </Paper>;
}