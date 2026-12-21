import { useState } from 'react';
import { Alert, Chip, CircularProgress, Paper } from '@mui/material';
import AssessmentRounded from '@mui/icons-material/AssessmentRounded';
import FileDownloadRounded from '@mui/icons-material/FileDownloadRounded';
import { actions, reportUrl } from '../api';
import { caseStatus, stepStatus, totals, untested, type RecipeCase, type SessionDetail, type Status } from '../model';
import { caseShots } from '../run';
import { Control, Evidence, Gallery, Next, NumberTile, State, type Photo } from '../ui';
import { Empty, Heading } from './shared';

const filters=[['all','Tất cả'],['issues','Sai và Bị chặn'],['fail','Sai'],['block','Bị chặn'],['ok','Đạt']] as const;
type Props={detail:SessionDetail;onRun:()=>void;onCopy:(command:string)=>void;onNotice:(text:string)=>void};
export function Report({detail,onRun,onCopy,onNotice}:Props){
 const count=totals(detail);
 const errors=count.fail+count.block;
 const [filter,setFilter]=useState<(typeof filters)[number][0]>(errors?'issues':'all');
 const [photo,setPhoto]=useState<Photo|null>(null);
 if(!Object.keys(detail.results).length)return <Empty title="Báo cáo" text="Báo cáo sẽ có khi đã chạy ít nhất một case." command={'oqa report '+detail.id} onCopy={onCopy}/>;
 const ready=detail.cases.filter(c=>detail.scope.includes(c.id));
 const filtered=ready.filter(c=>{
  const state=caseStatus(detail,c.id);
  return filter==='all'||state===filter||(filter==='issues'&&(state==='fail'||state==='block'));
 });
 const rate=count.all?Math.round(count.ok/count.all*100):0;
 const rerun=async()=>{try{await actions.session(detail.id,'rerun');onRun()}catch(failure){onNotice(failure instanceof Error?failure.message:String(failure))}};
 return <>
  <Heading title="Báo cáo kiểm thử" sub={<><code>{detail.id}</code> · {detail.source}</>}
   action={<a className="download-link" href={reportUrl(detail.id)} download="report.xlsx"><Control tone="filled" startIcon={<FileDownloadRounded/>}>Tải report.xlsx</Control></a>}/>
  {untested(detail)>0&&<Alert severity="warning" sx={{mb:2}}>Còn {untested(detail)} case chưa test: chưa có recipe được duyệt, hoặc chưa chạy. Tỷ lệ đạt tính trên tất cả case sẵn sàng.</Alert>}
  <Paper elevation={0} className="product-card report-overview" aria-label="Kết quả phiên">
   <div className="report-rate">
    <div className="report-ring" aria-hidden="true"><CircularProgress variant="determinate" value={100} size={72} thickness={4} className="report-ring-track"/>
     <CircularProgress variant="determinate" value={rate} size={72} thickness={4} className="report-ring-value"/><strong>{rate}%</strong></div>
    <div><h2>Tỷ lệ đạt {rate}%</h2><p>{count.ok} / {count.all} case · {Math.floor(detail.run.elapsed/60)} phút</p></div>
   </div>
   <div className="report-totals"><NumberTile kind="ok" value={count.ok}/><NumberTile kind="fail" value={count.fail}/><NumberTile kind="block" value={count.block}/><NumberTile kind="idle" label="Chưa test" value={count.idle}/></div>
  </Paper>
  <Paper elevation={0} className="product-card report-list">
   <div className="section-title"><h2>Kết quả theo case</h2>{errors>0&&<Control tone="tonal" startIcon={<AssessmentRounded/>} onClick={rerun}>Chạy lại case lỗi</Control>}</div>
   <div className="filters">{filters.map(([key,label])=><Chip key={key} label={label} clickable aria-pressed={filter===key} color={filter===key?'primary':'default'} onClick={()=>setFilter(key)}/>)}</div>
   {filtered.map((c,i)=><ReportCase key={filter+c.id} detail={detail} c={c} kind={caseStatus(detail,c.id)} initiallyOpen={i===0&&filter==='issues'} onPhoto={setPhoto}/>)}
   {!filtered.length&&<p className="panel">Không có case trong bộ lọc này.</p>}
  </Paper>
  <Next text="Xuất báo cáo từ CLI." command={'oqa report '+detail.id} onCopy={onCopy}/>
  <Gallery photo={photo} onChange={setPhoto} onClose={()=>setPhoto(null)}/>
 </>;
}
function ReportCase({detail,c,kind,initiallyOpen,onPhoto}:{detail:SessionDetail;c:RecipeCase;kind:Status;initiallyOpen:boolean;onPhoto:(photo:Photo)=>void}){
 const [image,setImage]=useState(0);
 const [open,setOpen]=useState(initiallyOpen);
 const result=detail.results[c.id];
 const shots=caseShots(detail,c.id);
 return <details className="result-row" open={open} onToggle={event=>setOpen(event.currentTarget.open)}>
  <summary><span className="chevron"/><code>{c.id}</code><strong>{c.title}</strong><State kind={kind}/></summary>
  {open&&<div className="expansion report-detail">
   <div>{result?.reason&&kind!=='ok'&&<Alert severity={kind==='fail'?'error':'warning'}>{result.reason}</Alert>}
   {c.steps.map(s=>{
    const status=stepStatus(result,s.n,false);
    const done=result?.steps.find(x=>x.n===s.n);
    return <div className="row-step" key={s.n}><div><strong>{s.n}. {s.action}</strong><br/><State kind={status}/></div>
     <span data-label="Mong đợi">{s.expected||'—'}</span><span data-label="Thực tế">{done?.actual??'—'}</span></div>;
   })}</div>
   <Evidence title={c.id} session={detail.id} items={shots} index={image} onIndex={setImage} onOpen={index=>onPhoto({title:c.id+' · '+c.title,session:detail.id,items:shots,index})}/>
  </div>}
 </details>;
}
