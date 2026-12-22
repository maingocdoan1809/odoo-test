import { useRef, useState } from 'react';
import { Alert, LinearProgress, Pagination, Paper, TextField } from '@mui/material';
import { actions, errorText, useDesign, useDesignPage, useRefresh } from '../api';
import { isActive, type RequestInfo, type WorkspaceInfo } from '../model';
import { Control, FilterChips } from '../ui';
import { AgentWork } from './shared';

const filters=[['all','Tất cả'],['parsed','Đã phân tích'],['pending','Chưa phân tích']] as const;
const states:Record<string,string>={missing:'Không tìm thấy',changed:'Đã thay đổi',partial:'Còn sheet chưa đọc'};
const PER_PAGE=10;
type Props={workspace:WorkspaceInfo;request?:RequestInfo;agent:boolean};
export function DesignCard({workspace,request,agent}:Props){
 const [path,setPath]=useState('');
 const [error,setError]=useState('');
 const [sending,setSending]=useState(false);
 const [page,setPage]=useState('');
 const [filter,setFilter]=useState<(typeof filters)[number][0]>('all');
 const [query,setQuery]=useState('');
 const [index,setIndex]=useState(1);
 const input=useRef<HTMLInputElement>(null);
 const busy=sending||isActive(request);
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
  }catch(failure){setError(errorText(failure))}
  finally{setSending(false)}
 };
 // Analysed screens first, then the files still to read: one list, searched and shown a page at a time.
 const pages=catalog.data?.pages??[],pending=catalog.data?.pending??[];
 const has=(text:string)=>text.toLowerCase().includes(query.trim().toLowerCase());
 const rows=[...(filter==='pending'?[]:pages.filter(p=>has(p.screen+' '+p.source+' '+p.sheet)).map(p=>({kind:'page' as const,p}))),
  ...(filter==='parsed'?[]:pending.filter(p=>has(p.path)).map(file=>({kind:'file' as const,file})))];
 const count=Math.max(1,Math.ceil(rows.length/PER_PAGE)),at=Math.min(index,count);
 return <Paper elevation={0} className="product-card design-card">
  <div className="product-card-top"><h2>Basic Design</h2><small>{catalog.data?pages.length+' màn hình · '+pending.length+' file chưa phân tích xong':'Đang đọc'}</small></div>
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
  {catalog.isLoading&&<LinearProgress aria-label="Đang đọc danh sách BD"/>}
  {pages.length+pending.length>0&&<div className="plan-toolbar"><FilterChips options={filters} value={filter} onChange={value=>{setFilter(value);setIndex(1)}}/>
   <TextField size="small" type="search" placeholder="Tìm màn hình hoặc file" value={query} onChange={e=>{setQuery(e.target.value);setIndex(1)}} slotProps={{htmlInput:{'aria-label':'Tìm màn hình hoặc file BD'}}}/></div>}
  {rows.slice((at-1)*PER_PAGE,at*PER_PAGE).map(row=>row.kind==='file'?
   <div className="design-row" key={row.file.path}><span><strong>{row.file.path.split(/[\\/]/).pop()}</strong><code>{row.file.path}</code></span>
    <small>{states[row.file.state]??'Chưa phân tích'}{row.file.pending.length>0&&' · '+row.file.pending.join(', ')}</small></div>:
   <div key={row.p.path}>
    <Control tone="tonal" onClick={()=>setPage(page===row.p.path?'':row.p.path)}>{row.p.screen} · {row.p.source} / {row.p.sheet}</Control>
    {page===row.p.path&&<div>
     {detail.error&&<Alert severity="error">{detail.error.message}</Alert>}
     {detail.data&&<div style={{overflowWrap:'anywhere',maxHeight:360,overflowY:'auto'}}>
      <pre style={{whiteSpace:'pre-wrap'}}>{detail.data.text}</pre>
      <strong>Ô gốc trong Excel</strong>
      {Object.entries(detail.data.refs).map(([ref,text])=><p key={ref}><code>{ref}</code> · {text}</p>)}
     </div>}
    </div>}
   </div>)}
  {catalog.data&&!rows.length&&pages.length+pending.length>0&&<p className="muted">Không có BD trong bộ lọc này.</p>}
  {count>1&&<div className="design-pages"><small>{(at-1)*PER_PAGE+1}–{Math.min(at*PER_PAGE,rows.length)} / {rows.length}</small>
   <Pagination size="small" count={count} page={at} onChange={(_,value)=>setIndex(value)}/></div>}
 </Paper>;
}
