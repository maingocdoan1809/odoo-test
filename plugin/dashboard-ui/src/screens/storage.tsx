import { useState } from 'react';
import { Alert, ButtonBase, Checkbox, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress, Paper, Tooltip } from '@mui/material';
import DeleteRounded from '@mui/icons-material/DeleteRounded';
import FileDownloadRounded from '@mui/icons-material/FileDownloadRounded';
import { actions, errorText, useRefresh, useStorage } from '../api';
import { dateTime, fileSize, type StoredSession } from '../model';
import { Control, FilterChips, State } from '../ui';
import { sessionState } from './home';
import { Heading } from './shared';

// Why a session cannot be deleted now. The server refuses the same ones.
const locked=(s:StoredSession)=>s.busy?'Phiên đang chạy. Dừng phiên trước khi xóa.':s.phase==='done'&&!s.exported?'Tải kết quả về trước rồi mới xóa được.':'';
const reportName=(s:StoredSession)=>(s.source.replace(/\.xls[xm]$/,'')||'report')+'-'+s.id+'.xlsx';

export function StorageView({onBack,onOpen,onNotice}:{onBack:()=>void;onOpen:(workspace:string,sid:string)=>void;onNotice:(text:string)=>void}){
 const {data,error,refetch}=useStorage();
 const refresh=useRefresh();
 const [workspace,setWorkspace]=useState('');
 const [chosen,setChosen]=useState<string[]>([]);
 const [asking,setAsking]=useState<StoredSession[]>([]);
 const [loading,setLoading]=useState<string[]>([]);
 const [deleting,setDeleting]=useState(false);
 if(error)return <Alert severity="error">{errorText(error)}</Alert>;
 if(!data)return <p className="panel">Đang tính dung lượng.</p>;
 const shown=data.sessions.filter(s=>!workspace||s.workspace===workspace);
 const free=shown.filter(s=>!locked(s));
 const picked=free.filter(s=>chosen.includes(s.id));
 const sum=(rows:StoredSession[])=>fileSize(rows.reduce((total,s)=>total+s.bytes,0));
 const toggle=(id:string)=>setChosen(ids=>ids.includes(id)?ids.filter(x=>x!==id):[...ids,id]);
 const download=async(s:StoredSession)=>{
  setLoading(ids=>[...ids,s.id]);
  try{await actions.downloadReport(s.id,reportName(s));await refetch()}catch(failure){onNotice(errorText(failure))}
  setLoading(ids=>ids.filter(id=>id!==s.id));
 };
 const remove=async()=>{
  setDeleting(true);
  let freed=0;const failed:string[]=[];
  for(const s of asking)try{freed+=(await actions.deleteSession(s.id)).bytes}catch(failure){failed.push(errorText(failure))}
  setDeleting(false);setAsking([]);setChosen([]);
  onNotice(failed.length?failed[0]:'Đã xóa, trống thêm '+fileSize(freed)+'.');
  await refresh();
 };
 const unsaved=asking.filter(s=>!s.exported&&Object.values(s.counts).some(Boolean)).length;
 return <>
  <Heading title="Dung lượng" sub="Ảnh bằng chứng chiếm nhiều chỗ nhất. Tải kết quả về rồi xóa phiên để lấy lại chỗ trống." action={<Control onClick={onBack}>Về trang chủ</Control>}/>
  <Paper component="section" elevation={0} className="product-card" aria-label="Dung lượng theo workspace">
   <div className="product-card-top"><h2>Tổng {fileSize(data.bytes)}</h2><small>Ổ đĩa còn trống {fileSize(data.free)}</small></div>
   {data.workspaces.map(w=><div className="space-row" key={w.name}><span title={w.name}>{w.name}</span>
    <LinearProgress variant="determinate" value={data.bytes?w.bytes/data.bytes*100:0} aria-label={w.name+' chiếm '+fileSize(w.bytes)}/><b>{fileSize(w.bytes)}</b></div>)}
  </Paper>
  <Paper component="section" elevation={0} className="product-card storage-list" aria-label="Tất cả phiên">
   <div className="product-card-top"><h2>Tất cả phiên</h2><small>{shown.length} phiên · {sum(shown)}</small></div>
   <div className="storage-tools">
    <FilterChips options={[['','Tất cả'],...data.workspaces.map(w=>[w.name,w.name] as const)]} value={workspace} onChange={setWorkspace}/>
    <div className="heading-actions">
     {free.length>0&&<Control onClick={()=>setChosen(picked.length===free.length?[]:free.map(s=>s.id))}>{picked.length===free.length?'Bỏ chọn':'Chọn '+free.length+' phiên xóa được'}</Control>}
     <Control tone="tonal" startIcon={<DeleteRounded/>} disabled={!picked.length} onClick={()=>setAsking(picked)}>{picked.length?'Xóa '+picked.length+' phiên · '+sum(picked):'Xóa phiên đã chọn'}</Control>
    </div>
   </div>
   {shown.map(s=>{
    const why=locked(s);
    const total=Object.values(s.counts).reduce((a,b)=>a+b,0);
    return <div className="stored" key={s.id} role="group" aria-label={'Phiên '+s.id}>
     <Tooltip title={why}><span><Checkbox size="small" checked={picked.includes(s)} disabled={Boolean(why)} onChange={()=>toggle(s.id)} slotProps={{input:{'aria-label':'Chọn phiên '+s.id}}}/></span></Tooltip>
     <span className="stored-name"><ButtonBase className="stored-open" onClick={()=>onOpen(s.workspace,s.id)}>{s.source||s.id}</ButtonBase><small>{s.id} · {dateTime(s.created)}</small></span>
     <span className="stored-workspace" title={s.workspace}>{s.workspace}</span>
     <State kind={sessionState(s)}>{s.phase==='done'?s.counts.PASS+'/'+total+' đạt':s.phase==='ready'?'Chưa chạy xong':undefined}</State>
     <b className="stored-size">{fileSize(s.bytes)}</b>
     <div className="cluster stored-actions">
      {s.phase==='done'&&<Control size="small" tone={s.exported?'text':'tonal'} disabled={loading.includes(s.id)} aria-label={'Tải kết quả phiên '+s.id}
       startIcon={loading.includes(s.id)?<CircularProgress size={16}/>:<FileDownloadRounded/>} onClick={()=>download(s)}>{loading.includes(s.id)?'Đang tạo file':s.exported?'Tải lại':'Tải kết quả'}</Control>}
      <Tooltip title={why}><span><Control size="small" startIcon={<DeleteRounded/>} disabled={Boolean(why)} aria-label={'Xóa phiên '+s.id} onClick={()=>setAsking([s])}>Xóa</Control></span></Tooltip>
     </div>
    </div>;
   })}
   {!shown.length&&<p className="muted">Chưa có phiên nào.</p>}
  </Paper>
  <Dialog open={asking.length>0} onClose={()=>!deleting&&setAsking([])} aria-labelledby="delete-title">
   <DialogTitle id="delete-title">Xóa {asking.length} phiên, lấy lại {sum(asking)}?</DialogTitle>
   <DialogContent>
    <p>Ảnh, kết quả và nhật ký của phiên bị xóa hẳn, không khôi phục được. Bản phân tích, script gốc và dữ liệu đã tạo trên Odoo vẫn còn.</p>
    <ul className="delete-list">{asking.map(s=><li key={s.id}>{s.source||s.id} · {s.workspace} · {dateTime(s.created)}</li>)}</ul>
    {unsaved>0&&<Alert severity="warning">{unsaved} phiên chưa chạy xong và chưa tải kết quả. Xóa là mất các kết quả đã có.</Alert>}
   </DialogContent>
   <DialogActions><Control disabled={deleting} onClick={()=>setAsking([])}>Hủy</Control><Control tone="filled" color="error" disabled={deleting} onClick={remove}>{deleting?'Đang xóa':'Xóa hẳn'}</Control></DialogActions>
  </Dialog>
 </>;
}
