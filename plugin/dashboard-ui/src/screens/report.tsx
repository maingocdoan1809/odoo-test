import { Finding, Original, technical } from '../findings';
import { useState } from 'react';
import { Alert, CircularProgress, Paper } from '@mui/material';
import AssessmentRounded from '@mui/icons-material/AssessmentRounded';
import FileDownloadRounded from '@mui/icons-material/FileDownloadRounded';
import { actions, errorText, reportUrl } from '../api';
import { caseStatus, inScope, stepStatus, totals, untested, type RecipeCase, type SessionDetail, type Status } from '../model';
import { caseShots } from '../run';
import { Control, Evidence, FilterChips, Gallery, Next, NumberTile, State, type Photo } from '../ui';
import { StepList, resultOf } from '../steps';
import { Empty, Heading } from './shared';
import { PreparedData } from './prepared';

const filters=[['all','Tất cả'],['issues','Cần xem lại'],['fail','Sai'],['block','Bị chặn'],['ok','Đạt'],['review','Cần duyệt']] as const;
type Props={detail:SessionDetail;onRun:()=>void;onCopy:(command:string)=>void;onNotice:(text:string)=>void};
export function Report({detail,onRun,onCopy,onNotice}:Props){
 const count=totals(detail);
 const errors=count.fail+count.block+count.review;
 const [filter,setFilter]=useState<(typeof filters)[number][0]>(errors?'issues':'all');
 const [photo,setPhoto]=useState<Photo|null>(null);
 if(!Object.keys(detail.results).length)return <Empty title="Báo cáo" text="Báo cáo sẽ có khi đã chạy ít nhất một case." command={'oqa report '+detail.id} onCopy={onCopy}/>;
 const ready=inScope(detail);
 const filtered=ready.filter(c=>{
  const state=caseStatus(detail,c.id);
  return filter==='all'||state===filter||(filter==='issues'&&(state==='fail'||state==='block'||state==='review'));
 });
 const rate=count.all?Math.round(count.ok/count.all*100):0;
 const rerun=async()=>{try{await actions.session(detail.id,'rerun');onRun()}catch(failure){onNotice(errorText(failure))}};
 return <>
  <Heading title="Báo cáo kiểm thử" sub={<><code>{detail.id}</code> · {detail.source}</>}
   action={<a className="download-link" href={reportUrl(detail.id)} download="report.xlsx"><Control tone="filled" startIcon={<FileDownloadRounded/>}>Tải report.xlsx</Control></a>}/>
  {untested(detail)>0&&<Alert severity="warning" sx={{mb:2}}>Còn {untested(detail)} case chưa test: chưa có recipe được duyệt, hoặc chưa chạy. Tỷ lệ đạt tính trên tất cả case sẵn sàng.</Alert>}
  <Paper elevation={0} className="console" aria-label="Kết quả phiên">
   <div className="report-rate">
    <div className="report-ring" aria-hidden="true"><CircularProgress variant="determinate" value={100} size={72} thickness={4} className="report-ring-track"/>
     <CircularProgress variant="determinate" value={rate} size={72} thickness={4} className="report-ring-value"/><strong>{rate}%</strong></div>
    <div><h2>Tỷ lệ đạt {rate}%</h2><p>{count.ok} / {count.all} case · {Math.floor(detail.run.elapsed/60)} phút</p></div>
   </div>
   <div className="totals"><NumberTile kind="ok" value={count.ok}/><NumberTile kind="fail" value={count.fail}/><NumberTile kind="block" value={count.block}/>{count.review>0&&<NumberTile kind="review" value={count.review}/>}<NumberTile kind="idle" label="Chưa test" value={count.idle}/></div>
  </Paper>
  <Paper elevation={0} className="product-card report-list">
   <div className="section-title"><h2>Kết quả theo case</h2>{count.fail+count.block>0&&<Control tone="tonal" startIcon={<AssessmentRounded/>} onClick={rerun}>Chạy lại case lỗi</Control>}</div>
   <FilterChips options={filters} value={filter} onChange={setFilter}/>
   {filtered.map((c,i)=><ReportCase key={filter+c.id} detail={detail} c={c} kind={caseStatus(detail,c.id)} initiallyOpen={i===0&&filter==='issues'} onPhoto={setPhoto}/>)}
   {!filtered.length&&<p className="panel">Không có case trong bộ lọc này.</p>}
  </Paper>
  <Next text="Xuất báo cáo từ CLI." command={'oqa report '+detail.id} onCopy={onCopy}/>
  <Gallery photo={photo} onChange={setPhoto} onClose={()=>setPhoto(null)}/>
 </>;
}
function ReportCase({detail,c,kind,initiallyOpen,onPhoto}:{detail:SessionDetail;c:RecipeCase;kind:Status;initiallyOpen:boolean;onPhoto:(photo:Photo)=>void}){
 const [open,setOpen]=useState(initiallyOpen);
 const result=detail.results[c.id];
 const shots=caseShots(detail,c.id);
 const [image,setImage]=useState(Math.max(0,shots.length-1));      // the last picture: the final check, or where the case stopped
 const [step,setStep]=useState(result?.steps.find(s=>s.status==='FAIL'||s.status==='BLOCKED')?.n??c.steps.at(-1)?.n??-1);
 return <details className="result-row" open={open} onToggle={event=>setOpen(event.currentTarget.open)}>
  <summary><span className="chevron"/><code>{c.id}</code><strong>{c.title}</strong><span className="case-end">{result?.ai_judged?.length?<State kind="info">AI đánh giá {result.ai_judged.length} bước</State>:null}<State kind={kind}/></span></summary>
  {open&&<div className="expansion report-detail">
   <div>{result?.reason&&kind!=='ok'&&<Finding c={c} result={result}/>}
   {kind==='review'&&<Alert severity="warning" sx={{mb:1}}>Đạt sau khi đã fail với script khác. Chưa tính là PASS: mở màn hình Chạy kiểm thử để duyệt.</Alert>}
   {Object.entries(c.loose).map(([n,why])=><Alert key={n} severity="warning" sx={{mb:1}}>Bước {n} kiểm tra lỏng hơn testcase: {why}</Alert>)}
   {detail.prepared[c.id]&&<PreparedData log={detail.prepared[c.id]}/>}
   <StepList openStep={step} onOpen={n=>{setStep(n);const at=shots.findIndex(shot=>shot.step===n);if(at>=0)setImage(at)}} steps={c.steps.map(s=>{
    const done=result?.steps.find(x=>x.n===s.n);
    return {n:s.n,action:s.action,expected:s.expected,state:stepStatus(result,s.n,false),result:(done?.status==='FAIL'||done?.status==='BLOCKED')&&technical(done.actual)?'Không đạt, xem phần giải thích phía trên':resultOf(done?.actual,done&&!s.expected?'Đã thực hiện':'Chưa thực hiện'),checks:done?.checks,judgedBy:done?.judged_by,origin:s};
   })}/></div>
   <Evidence title={c.id} items={shots} index={image} onIndex={setImage} onOpen={index=>onPhoto({title:c.id+' · '+c.title,items:shots,index})}/>
   <div className="original-wide"><Original session={detail.id} caseId={c.id}/></div>
  </div>}
 </details>;
}
