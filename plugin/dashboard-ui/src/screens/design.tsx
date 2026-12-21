import { useRef, useState } from 'react';
import { Alert, Paper, TextField } from '@mui/material';
import { actions, useDesign, useDesignPage, useRefresh } from '../api';
import type { WorkspaceInfo, RequestInfo } from '../model';
import { Control } from '../ui';
import { AgentWork } from './shared';

type Props={workspace:WorkspaceInfo;request?:RequestInfo;agent:boolean};
export function DesignCard({workspace,request,agent}:Props){
 const [path,setPath]=useState('');
 const [error,setError]=useState('');
 const [sending,setSending]=useState(false);
 const [page,setPage]=useState('');
 const input=useRef<HTMLInputElement>(null);
 const busy=sending||request?.status==='running'||request?.status==='pending';
 const version=busy?undefined:request?.updated;
 const catalog=useDesign(workspace.name,version);
 const detail=useDesignPage(workspace.name,page,version);
 const refresh=useRefresh();
 const submit=async(file?:File)=>{
  setSending(true);setError('');
  try{
   await actions.analyzeDesign(workspace.name,path.trim(),file);
   setPage('');if(!file)setPath('');
   await refresh();
  }catch(failure){setError(failure instanceof Error?failure.message:String(failure))}
  finally{setSending(false)}
 };
 return <Paper elevation={0} className="product-card">
  <div className="product-card-top"><h2>Basic Design</h2><small>{catalog.data?.pages.length??0} màn hình</small></div>
  <TextField fullWidth size="small" label="Đường dẫn file hoặc thư mục BD" value={path} disabled={busy} onChange={e=>setPath(e.target.value)}/>
  <div className="toolbar">
   <Control tone="tonal" disabled={busy} onClick={()=>input.current?.click()}>Tải file BD</Control>
   <input ref={input} hidden type="file" accept=".xlsx,.xlsm" onChange={e=>{const file=e.target.files?.[0];if(file)void submit(file);e.target.value=''}}/>
   <Control tone="filled" disabled={busy||(!path.trim()&&!workspace.bdRoots.length)} onClick={()=>submit()}>Phân tích BD</Control>
  </div>
  <small>Chọn file để phân tích ngay. File tải lên cùng tên sẽ cập nhật bản trong workspace.</small>
  {workspace.bdRoots.map(root=><p key={root} className="muted" style={{overflowWrap:'anywhere'}}>{root}</p>)}
  {request&&<AgentWork request={request} agent={agent} compact/>}
  {(error||catalog.error)&&<Alert severity="error">{error||catalog.error?.message}</Alert>}
  {catalog.data?.pending.map(f=><p key={f.path} style={{overflowWrap:'anywhere'}}>{f.state==='missing'?'Không tìm thấy':f.state==='changed'?'Đã thay đổi':f.state==='partial'?'Còn sheet chưa đọc':'Chưa phân tích'} · {f.path} {f.pending.join(', ')}</p>)}
  {catalog.data?.pages.map(p=><div key={p.path}>
   <Control tone="tonal" onClick={()=>setPage(page===p.path?'':p.path)}>{p.screen} · {p.source} / {p.sheet}</Control>
   {page===p.path&&<div>
    {detail.error&&<Alert severity="error">{detail.error.message}</Alert>}
    {detail.data&&<div style={{overflowWrap:'anywhere',maxHeight:360,overflowY:'auto'}}>
     <pre style={{whiteSpace:'pre-wrap'}}>{detail.data.text}</pre>
     <strong>Ô gốc trong Excel</strong>
     {Object.entries(detail.data.refs).map(([ref,text])=><p key={ref}><code>{ref}</code> · {text}</p>)}
    </div>}
   </div>}
  </div>)}
 </Paper>;
}
