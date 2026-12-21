import { useEffect, useState } from 'react';
import { Alert, ButtonBase, Chip, CircularProgress, FormControlLabel, LinearProgress, Paper, Switch } from '@mui/material';
import PauseRounded from '@mui/icons-material/PauseRounded';
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded';
import StopRounded from '@mui/icons-material/StopRounded';
import ReplayRounded from '@mui/icons-material/ReplayRounded';
import ScheduleRounded from '@mui/icons-material/ScheduleRounded';
import DescriptionOutlined from '@mui/icons-material/DescriptionOutlined';
import AssessmentRounded from '@mui/icons-material/AssessmentRounded';
import FactCheckRounded from '@mui/icons-material/FactCheckRounded';
import MyLocationRounded from '@mui/icons-material/MyLocationRounded';
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded';
import KeyboardArrowDownRounded from '@mui/icons-material/KeyboardArrowDownRounded';
import KeyboardArrowUpRounded from '@mui/icons-material/KeyboardArrowUpRounded';
import TerminalRounded from '@mui/icons-material/TerminalRounded';
import CheckRounded from '@mui/icons-material/CheckRounded';
import { actions, evidenceUrl, useJob, useRefresh } from './api';
import { caseStatus, clock, commandLine, duration, labels, outputLine, stepStatus, totals, untested, type Logged, type RecipeCase, type SessionDetail, type Status, type WorkspaceInfo } from './model';
import { AgentWork, MissingRecipes } from './screens/shared';
import { Control, Disc, Evidence, Gallery, Next, NumberTile, State, symbols, type Photo, type Shot } from './ui';

type ViewProps={detail:SessionDetail;workspace:WorkspaceInfo;agent:boolean;onNavigate:(step:string)=>void;onCopy:(command:string)=>void;onNotice:(text:string)=>void};
type Filter='all'|'waiting'|'errors';
const filters:[Filter,string][]=[['all','Tất cả'],['waiting','Chưa xong'],['errors','Có lỗi']];

export function RunView({detail,workspace,agent,onNavigate,onCopy,onNotice}:ViewProps){
 const [caseId,setCase]=useState<string|null>(null);
 const [filter,setFilter]=useState<Filter>('all');
 const [confirm,setConfirm]=useState(false);
 const [headless,setHeadless]=useState(false);
 const [photo,setPhoto]=useState<Photo|null>(null);
 const [jobId,setJob]=useState<string>();
 const refresh=useRefresh();
 const job=useJob(jobId).data;
 const scope=detail.cases.filter(c=>detail.scope.includes(c.id));
 const current=detail.run.current?.case??null;
 const selected=scope.find(c=>c.id===caseId)??scope.find(c=>c.id===current)??scope.find(c=>detail.results[c.id]?.status==='PAUSED')??scope[0];
 const kind:Status=detail.phase==='running'?'live':detail.phase==='paused'?'pause':detail.phase==='done'?'ok':'idle';
 const Flag=symbols[kind];
 const count=totals(detail);
 const {run}=detail;
 const percent=run.total?Math.floor(run.done/run.total*100):0;
 const activeStep=current?detail.cases.find(c=>c.id===current)?.steps.find(s=>s.n===run.current?.step):undefined;
 const paused=run.paused;
 const left=untested(detail);
 const partial=kind==='idle'&&Object.keys(detail.results).length>0;                 // some cases ran, some did not
 const waiting=detail.runnable.filter(id=>!detail.results[id]).length;               // approved, not run yet
 const title=kind==='live'?activeStep?.action??'Đang chạy':kind==='pause'?'Phiên đã tạm dừng':kind==='ok'?'Phiên đã hoàn tất':
  partial?'Đã chạy '+Object.keys(detail.results).length+'/'+scope.length+' case, còn '+left+' chưa test':'Phiên đang chờ chạy';
 const activity=kind==='live'?'Đang thao tác trên '+workspace.name+'.':kind==='pause'?'Một lệnh không tìm thấy control. Agent sửa cách định vị, rồi bấm Tiếp tục.':
  kind==='ok'?'Xem kết quả và bằng chứng trong báo cáo.':partial?(waiting?'Bấm Chạy tiếp để chạy '+waiting+' case đã duyệt.':'Các case còn lại cần recipe được duyệt rồi mới chạy được.'):
  detail.approved?'Đã chuẩn bị xong. Bấm Chạy test.':'Bấm Chuẩn bị và chạy: hệ thống chuẩn bị rồi chạy luôn.';
 const askRecipes=async()=>{
  try{await actions.confirm(detail.id,detail.scope,true);await refresh()}catch(error){onNotice(String(error instanceof Error?error.message:error))}
 };
 const startRequest=detail.requests.find(r=>r.type==='start');
 const start=async(action:'run'|'resume'|'rerun')=>{
  try{setJob((await actions.session(detail.id,action,{headless})).id)}catch(error){onNotice(String(error instanceof Error?error.message:error))}
 };
 const stop=async()=>{setConfirm(false);try{await actions.session(detail.id,'stop');onNotice('Đã yêu cầu dừng sau lệnh hiện tại.')}catch(error){onNotice(String(error))}};
 useEffect(()=>{
  const handleKey=(event:KeyboardEvent)=>{
   if(photo||event.altKey||event.ctrlKey||event.metaKey||!['j','k'].includes(event.key))return;
   if(event.target instanceof HTMLElement&&event.target.matches('input,select,textarea,[contenteditable]'))return;
   if(!scope.length||!selected)return;
   event.preventDefault();
   const offset=event.key==='j'?1:-1;
   setCase(scope[(scope.findIndex(c=>c.id===selected.id)+offset+scope.length)%scope.length].id);
   setFilter('all');
  };
  window.addEventListener('keydown',handleKey);
  return ()=>window.removeEventListener('keydown',handleKey);
 },[photo,scope,selected]);
 const visible=scope.filter(c=>{
  const state=caseStatus(detail,c.id);
  return filter==='all'||(filter==='waiting'&&['idle','live','pause'].includes(state))||(filter==='errors'&&['fail','block'].includes(state));
 });
 const failedJob=job&&job.status==='failed'&&job.exit!==20&&job.exit!==10&&job.exit!==11;
 return <>
  <div className="run-title"><h1>Tiến độ kiểm thử</h1><div className="run-context"><DescriptionOutlined className="mi"/><span>{detail.source}</span><span aria-hidden="true">·</span><span>{scope.length} case</span></div></div>
  {failedJob&&<Alert severity="error" sx={{mb:2}} onClose={()=>setJob(undefined)}>{job.output.slice(-4).join(' ')}</Alert>}
  <div className="run-monitor"><Paper component="section" elevation={0} className={'run-overview state-'+kind} aria-label="Tiến độ phiên">
   <div className="hero-main">
    <div className="hero-identity"><span className="hero-flag"><Flag className="mi"/>{kind==='ok'?'Đã xong':labels[kind]}</span>
     {run.current&&<><code className="hero-meta">{run.current.case}</code><span className="hero-meta">· Bước {run.current.step}</span></>}
    </div>
    <div className="hero-summary"><h2>{title}</h2><p>{activity}</p>
     {kind==='live'&&run.current&&selected?.id!==current&&<StepCommand entry={liveEntry(run.current)}/>}
    </div>
    <div className="hero-action">
     {kind==='live'&&(confirm?<>
      <small>Dừng sau lệnh hiện tại?</small><Control tone="neutral" startIcon={<StopRounded/>} onClick={stop}>Xác nhận dừng</Control><Control className="hero-cancel" onClick={()=>setConfirm(false)}>Hủy</Control>
     </>:<Control tone="neutral" startIcon={<PauseRounded/>} onClick={()=>setConfirm(true)}>Dừng test</Control>)}
     {kind==='pause'&&<Control tone="filled" startIcon={<PlayArrowRounded/>} onClick={()=>start('resume')}>Tiếp tục</Control>}
     {kind==='ok'&&<><Control tone="filled" startIcon={<AssessmentRounded/>} onClick={()=>onNavigate('report')}>Xem báo cáo</Control>
      {count.fail+count.block>0&&<Control tone="neutral" startIcon={<ReplayRounded/>} onClick={()=>start('rerun')}>Chạy lại case lỗi</Control>}</>}
     {kind==='idle'&&(detail.approved?<><Control tone="filled" startIcon={<PlayArrowRounded/>} disabled={!scope.length||job?.status==='running'||(partial&&!waiting)} onClick={()=>start('run')}>{partial?'Chạy tiếp '+waiting+' case':'Chạy test'}</Control>
      <FormControlLabel className="hero-toggle" control={<Switch size="small" checked={headless} onChange={(_,v)=>setHeadless(v)}/>} label="Ẩn cửa sổ browser"/></>:
      <Control tone="filled" startIcon={<FactCheckRounded/>} disabled={Boolean(startRequest&&(startRequest.status==='pending'||startRequest.status==='running'))} onClick={askRecipes}>Chuẩn bị và chạy</Control>)}
    </div>
   </div>
   <section className="hero-meter" aria-label="Tiến độ lệnh">
    <div className="hero-meter-header"><span>Tiến độ lệnh</span><span className="hero-time mono"><ScheduleRounded className="mi"/>{clock(run.elapsed)}</span></div>
    <div className="hero-progress"><b>{percent}<span>%</span></b><span>{run.done} / {run.total} lệnh</span></div>
   <div className="run-progress">
    <LinearProgress variant="determinate" value={percent} aria-label="Tiến độ chạy lệnh"
     sx={{height:8,borderRadius:99,width:'100%',bgcolor:'var(--hero-track)','& .MuiLinearProgress-bar':{bgcolor:'var(--progress)',borderRadius:99}}}/>
    {percent<100&&<span className="run-progress-end" aria-hidden="true"/>}
   </div>
   <div className="hero-footer">
    <div className="hero-cases" aria-label="Chọn case">{scope.map(c=>{
     const state=caseStatus(detail,c.id);
     return <ButtonBase key={c.id} className={'case-dot '+state} onClick={()=>setCase(c.id)} aria-pressed={selected?.id===c.id} aria-label={c.id+' · '+labels[state]} title={c.id+' · '+labels[state]}>
      <span className={'dot '+(state==='idle'?'hollow':'')} aria-hidden="true"/>
     </ButtonBase>;
    })}</div>
   </div>
   </section>
   <div className="run-metrics"><NumberTile kind="ok" value={count.ok}/><NumberTile kind="fail" value={count.fail}/>
    <NumberTile kind="block" value={count.block}/><NumberTile kind="idle" label="Chưa xong" value={count.idle}/></div>
  </Paper></div>
  {selected?<div className="run-board">
   <Paper component="aside" elevation={0} className="run-rail" aria-label="Danh sách case">
    <div className="rail-heading"><h2>Danh sách case</h2><small>{scope.length} case</small></div>
    <div className="rail-group" aria-label="Lọc danh sách case">{filters.map(([key,label])=><Chip key={key} clickable size="small" label={label}
     onClick={()=>setFilter(key)} aria-pressed={key===filter} color={key===filter?'primary':'default'}/>)}</div>
    <div className="rail-items">{visible.length?visible.map(c=>{
     const state=caseStatus(detail,c.id);
     return <ButtonBase key={c.id} className="rail-case" aria-pressed={c.id===selected.id} aria-label={c.id+' · '+c.title+' · '+labels[state]}
      onClick={()=>setCase(c.id)}><Disc kind={state}/><span className="rail-copy"><code>{c.id}</code><span className="case-label" title={c.title}>{c.title}</span></span>
      <ChevronRightRounded className="mi"/></ButtonBase>;
    }):<p className="small rail-empty">Không có case trong bộ lọc này.</p>}</div>
   </Paper>
   <RunCase key={selected.id} detail={detail} c={selected} showCurrent={current!==null&&current!==selected.id} onCurrent={()=>setCase(null)} onPhoto={setPhoto}/>
  </div>:<p className="panel section">Chưa có case sẵn sàng. Quay lại Analyze và Duyệt.</p>}
  <MissingRecipes detail={detail} agent={agent} asked={startRequest} onAsk={askRecipes}/>
  {detail.requests.filter(r=>r.type==='repair').slice(0,1).map(r=><AgentWork key={r.id} request={r} agent={agent}/>)}
  {detail.run.paused&&<PausedPanel paused={detail.run.paused}/>}
  <Next text={kind==='live'?'Xem kết quả sau khi phiên hoàn tất.':kind==='pause'?'Tiếp tục từ lệnh đang dừng.':kind==='ok'?'Mở báo cáo kết quả.':'Chạy các case đã duyệt.'}
   command={'oqa '+(kind==='ok'||kind==='live'?'report '+detail.id:'run '+detail.id+(kind==='pause'?' --resume':''))} onCopy={onCopy}/>
  <Gallery photo={photo} onChange={setPhoto} onClose={()=>setPhoto(null)}/>
 </>;
}
const liveEntry=(current:NonNullable<SessionDetail['run']['current']>):Logged=>({...current,case:current.case,at:0,running:true});
function PausedPanel({paused}:{paused:NonNullable<SessionDetail['run']['paused']>}){
 return <Paper elevation={0} className="product-card paused-card"><div className="product-card-top"><h2>Tạm dừng ở {paused.case} · {paused.command}</h2><State kind="pause"/></div>
  <p>{paused.error??'Một lệnh không tìm thấy control.'}</p><code className="quote muted">{commandLine(paused.op,paused.args)}</code>
  <small>Control đang hiện: {(paused.controls??[]).slice(0,12).map(c=>c.name||c.label).filter(Boolean).join(', ')||'không có'}</small></Paper>;
}
function StepCommand({entry}:{entry:Logged}){
 return <div className="step-command" aria-label="Lệnh đang chạy">
  <TerminalRounded className="mi" aria-hidden="true"/>
  <div><code>{commandLine(entry.op,entry.input)}</code><code className="step-command-trace">{outputLine(entry)}{duration(entry.ms)?' · '+duration(entry.ms):''}</code></div>
 </div>;
}
// The pictures of one case: every shot its steps saved, oldest first.
export function caseShots(detail:SessionDetail,id:string):Shot[]{
 return (detail.results[id]?.steps??[]).flatMap(step=>step.shots.filter(Boolean).map(path=>({src:evidenceUrl(detail.id,path),label:'bước '+step.n+' · '+(path.split('/').pop()??'').replace('.png','')})));
}
function RunCase({detail,c,showCurrent,onCurrent,onPhoto}:{detail:SessionDetail;c:RecipeCase;showCurrent:boolean;onCurrent:()=>void;onPhoto:(photo:Photo)=>void}){
 const result=detail.results[c.id];
 const kind=caseStatus(detail,c.id);
 const running=detail.run.current?.case===c.id;
 const [step,setStep]=useState<number|null>(null);
 const [picked,setPicked]=useState<{index:number;seen:number}|null>(null);
 const shots=caseShots(detail,c.id);
 const live=running&&detail.phase==='running';
 const total=shots.length+(live?1:0);
 const defaultStep=live?detail.run.current!.step:kind==='fail'||kind==='block'?(result?.steps.find(s=>s.status==='FAIL')?.n??c.steps.at(-1)?.n??-1):kind==='idle'?-1:c.steps.at(-1)?.n??-1;
 const visibleStep=step??defaultStep;
 const photoIndex=picked&&picked.seen===total?picked.index:Math.max(0,total-1);
 const log=detail.stepLog[c.id]??{};
 return <Paper component="section" elevation={0} className="run-detail" aria-label="Chi tiết case">
  <div className="run-case-title"><div><div className="detail-id"><code>{c.id}</code><State kind={kind}/></div><h2>{c.title}</h2></div>
   {showCurrent&&<Control startIcon={<MyLocationRounded/>} onClick={onCurrent}>Về case đang chạy</Control>}</div>
  {detail.unapproved.includes(c.id)&&<Alert severity="warning" sx={{mb:2}}>Case này chưa có recipe được duyệt nên chưa được test. Duyệt recipe ở bước Duyệt, hoặc nhờ agent soạn.</Alert>}
  {result?.reason&&kind!=='ok'&&<Alert severity={kind==='fail'?'error':'warning'} sx={{mb:2}}>{result.reason}</Alert>}
  <div className="run-case-columns">
   <section aria-label="Các bước kiểm thử"><h3 className="run-subtitle">Các bước kiểm thử</h3><div className="timeline">
    {c.steps.map(def=>{
     const state=live&&detail.run.current?.step===def.n?'live':stepStatus(result,def.n,true);
     const Icon=symbols[state];
     const open=visibleStep===def.n;
     const entries=log[String(def.n)]??[];
     const latest=entries.at(-1);
     const done=result?.steps.find(s=>s.n===def.n);
     return <div key={def.n} className="timeline-row" data-state={state} data-expanded={open}>
      <ButtonBase className="timeline-step" aria-current={state==='live'?'step':undefined} aria-expanded={open} onClick={()=>setStep(open?-1:def.n)}>
       <span className={'step-marker '+state} aria-label={labels[state]}>{state==='ok'?<CheckRounded className="mi"/>:state==='idle'?def.n:<Icon className="mi"/>}</span>
       <strong>{def.action}</strong>{open?<KeyboardArrowUpRounded className="mi"/>:<KeyboardArrowDownRounded className="mi"/>}
      </ButtonBase>
      {latest&&(state==='live'||!open)&&<div className="step-cli-slot"><StepCommand entry={latest}/></div>}
      {open&&<div className="step-disclosure">
       <div><span>Mong đợi</span><p>{def.expected||'Bước chuẩn bị, không có kết quả mong đợi.'}</p></div>
       <div><span>Thực tế</span><p>{done?.actual??(state==='live'?'Đang thao tác':'Chưa thực hiện')}</p></div>
       {entries.length>0&&<div className="step-log"><span>Lệnh của bước này ({entries.length} gần nhất)</span>
        {entries.map(entry=><div key={entry.command+entry.at} className={'log-row '+(entry.running?'running':entry.ok?'ok':'bad')}>
         <code>{entry.command} · {commandLine(entry.op,entry.input)}</code><small>{outputLine(entry)}{duration(entry.ms)?' · '+duration(entry.ms):''}</small></div>)}</div>}
      </div>}
     </div>;
    })}
   </div></section>
   <Evidence title={c.id} session={detail.id} items={shots} index={photoIndex} live={live} onIndex={index=>setPicked(index>=total-1?null:{index,seen:total})}
    onOpen={index=>onPhoto({title:c.id+' · '+c.title,session:detail.id,index,items:live?[...shots,{src:'',label:'Trực tiếp',live:true}]:shots})}/>
  </div>
 </Paper>;
}
export function Spinner(){return <CircularProgress size={18}/>}
