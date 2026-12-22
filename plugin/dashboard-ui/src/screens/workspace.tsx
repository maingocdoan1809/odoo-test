import { useRef, useState, type DragEvent, type FormEvent } from 'react';
import { Alert, ButtonBase, Paper, TextField } from '@mui/material';
import AddRounded from '@mui/icons-material/AddRounded';
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded';
import DnsRounded from '@mui/icons-material/DnsRounded';
import FactCheckRounded from '@mui/icons-material/FactCheckRounded';
import UploadFileRounded from '@mui/icons-material/UploadFileRounded';
import { actions, errorText, useRefresh } from '../api';
import { dateTime, isActive, labels, type RequestInfo, type Status, type WorkspaceInfo } from '../model';
import { Control, Disc, Next, State } from '../ui';
import { AgentWork, Heading } from './shared';
import { sessionState } from './home';
import { DesignCard } from './design';

type Check={name:string;ok:boolean;detail:string};

// Create a workspace: log in (the server refuses a wrong password and writes nothing), then read the sitemap.
export function NewWorkspace({onBack,onOpen}:{onBack:()=>void;onOpen:(name:string)=>void}){
 const [step,setStep]=useState(-1);
 const [error,setError]=useState('');
 const refresh=useRefresh();
 const rows=['Kết nối và đăng nhập','Lưu workspace','Đọc sitemap'];
 const submit=async(event:FormEvent<HTMLFormElement>)=>{
  event.preventDefault();
  const form=new FormData(event.currentTarget);
  const read=(key:string)=>String(form.get(key)??'').trim();
  const name=read('name');
  setError('');
  setStep(0);
  try{
   await actions.createWorkspace({name,url:read('url'),db:read('db'),login:read('login'),password:String(form.get('password')??'')});
   setStep(2);
   await actions.buildSitemap(name).catch(()=>undefined);   // the workspace exists; a failed sitemap can be rebuilt from its page
   setStep(3);
   await refresh();
   onOpen(name);
  }catch(failure){setError(errorText(failure));setStep(-1)}
 };
 const busy=step>=0;
 return <>
  <Heading title="Tạo workspace" sub="Odoo có sẵn của bạn. Mật khẩu chỉ gửi tới máy này, không đi qua chat."/>
  <div className="product-grid">
   <Paper elevation={0} className="product-card connection-card">
    <div className="product-card-top"><h2>Kết nối Odoo</h2><DnsRounded className="mi"/></div>
    <form className="connection-form" onSubmit={submit}>
     <TextField name="name" label="Tên workspace" placeholder="rtd" variant="filled" required disabled={busy} slotProps={{htmlInput:{pattern:'[A-Za-z0-9][A-Za-z0-9._-]*'}}}/>
     <TextField name="url" label="URL" type="url" placeholder="http://localhost:8069" variant="filled" required disabled={busy}/>
     <TextField name="db" label="Database" variant="filled" required disabled={busy}/>
     <TextField name="login" label="Login" variant="filled" required disabled={busy}/>
     <TextField name="password" label="Mật khẩu" type="password" autoComplete="new-password" variant="filled" required disabled={busy}/>
     {error&&<Alert severity="error">{error}</Alert>}
     <div className="toolbar"><Control tone="filled" type="submit" disabled={busy}>Tạo và kiểm tra</Control><Control onClick={onBack}>Quay lại</Control></div>
    </form>
   </Paper>
   <Paper elevation={0} className="product-card readiness-card" aria-live="polite">
    <div className="product-card-top"><h2>Kiểm tra kết nối</h2><FactCheckRounded className="mi"/></div>
    {rows.map((label,i)=>{
     const kind:Status=!busy?'idle':i<(step>=2?step+1:step)?'ok':i===step||(step>=2&&i===2)?'live':'idle';
     return <div className="verification-row" key={label}><Disc kind={kind}/><span>{label}</span><small>{labels[kind]}</small></div>;
    })}
   </Paper>
  </div>
 </>;
}
// Change where the workspace connects. The server logs in with the main account first; a refused login changes nothing.
function EditConnection({workspace,onDone}:{workspace:WorkspaceInfo;onDone:()=>void}){
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const refresh=useRefresh();
 const submit=async(event:FormEvent<HTMLFormElement>)=>{
  event.preventDefault();
  const form=new FormData(event.currentTarget);
  const url=String(form.get('url')??'').trim(),db=String(form.get('db')??'').trim();
  setBusy(true);setError('');
  try{
   await actions.updateWorkspace(workspace.name,{url,db,profile:'',login:'',password:''});
   if(url!==workspace.url||db!==workspace.db)await actions.buildSitemap(workspace.name).catch(()=>undefined);
   await refresh();
   onDone();
  }catch(failure){setError(errorText(failure));setBusy(false)}
 };
 return <form className="connection-form" onSubmit={submit}>
  <TextField name="url" label="URL" type="url" defaultValue={workspace.url} variant="filled" required disabled={busy}/>
  <TextField name="db" label="Database" defaultValue={workspace.db} variant="filled" required disabled={busy}/>
  {error&&<Alert severity="error">{error}</Alert>}
  <div className="toolbar"><Control tone="filled" type="submit" disabled={busy}>{busy?'Đang kiểm tra':'Lưu'}</Control><Control onClick={onDone} disabled={busy}>Hủy</Control></div>
 </form>;
}
// One login: `profile` is empty for a new one. An empty password keeps the saved one.
function AccountForm({workspace,profile,onDone}:{workspace:WorkspaceInfo;profile:string;onDone:()=>void}){
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const refresh=useRefresh();
 const submit=async(event:FormEvent<HTMLFormElement>)=>{
  event.preventDefault();
  const form=new FormData(event.currentTarget);
  const name=profile||String(form.get('profile')??'').trim();
  setError('');
  if(!profile&&name in workspace.logins){setError('Đã có tài khoản tên '+name+'.');return}
  setBusy(true);
  try{
   await actions.updateWorkspace(workspace.name,{url:'',db:'',profile:name,login:String(form.get('login')??'').trim(),password:String(form.get('password')??'')});
   await refresh();
   onDone();
  }catch(failure){setError(errorText(failure));setBusy(false)}
 };
 return <form className="connection-form account-form" onSubmit={submit}>
  {!profile&&<TextField name="profile" label="Tên gợi nhớ" placeholder="english" variant="filled" required autoFocus disabled={busy} slotProps={{htmlInput:{pattern:'[A-Za-z0-9][A-Za-z0-9._-]*'}}}/>}
  <TextField name="login" label="Login" defaultValue={workspace.logins[profile]??''} variant="filled" required disabled={busy}/>
  <TextField name="password" label="Mật khẩu" type="password" autoComplete="new-password" variant="filled" required={!profile} disabled={busy}
   helperText={profile?'Để trống nếu giữ mật khẩu cũ':undefined}/>
  {error&&<Alert severity="error">{error}</Alert>}
  <div className="toolbar"><Control tone="filled" type="submit" disabled={busy}>{busy?'Đang kiểm tra':'Lưu tài khoản'}</Control><Control onClick={onDone} disabled={busy}>Hủy</Control></div>
 </form>;
}
function AccountsCard({workspace}:{workspace:WorkspaceInfo}){
 const [open,setOpen]=useState<string|null>(null);          // the account being edited, '' for a new one
 const [removing,setRemoving]=useState('');
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const refresh=useRefresh();
 const rows=Object.entries(workspace.logins);
 const remove=async(profile:string)=>{
  setBusy(true);setError('');
  try{await actions.removeProfile(workspace.name,profile);await refresh()}catch(failure){setError(errorText(failure))}finally{setBusy(false);setRemoving('')}
 };
 return <Paper elevation={0} className="product-card accounts-card">
  <div className="product-card-top"><h2>Tài khoản</h2><small>{rows.length} tài khoản</small></div>
  {rows.map(([profile,login])=>open===profile?<AccountForm key={profile} workspace={workspace} profile={profile} onDone={()=>setOpen(null)}/>:
   <div className="account-row" key={profile}><span><strong>{profile}</strong><code>{login}</code></span>
    {removing===profile?<><Control size="small" tone="tonal" disabled={busy} onClick={()=>remove(profile)}>Xóa thật</Control><Control size="small" disabled={busy} onClick={()=>setRemoving('')}>Hủy</Control></>:<>
     <Control size="small" aria-label={'Sửa tài khoản '+profile} onClick={()=>setOpen(profile)}>Sửa</Control>
     {profile!=='admin'&&rows.length>1&&<Control size="small" aria-label={'Xóa tài khoản '+profile} onClick={()=>{setError('');setRemoving(profile)}}>Xóa</Control>}</>}
   </div>)}
  {error&&<Alert severity="error">{error}</Alert>}
  {open===''?<AccountForm workspace={workspace} profile="" onDone={()=>setOpen(null)}/>:
   <div className="toolbar"><Control tone="tonal" startIcon={<AddRounded/>} onClick={()=>setOpen('')}>Tài khoản</Control></div>}
 </Paper>;
}
const agentsKey='oqa-analyze-agents';
function UploadCard({workspace,agent,request,onAnalysis}:{workspace:WorkspaceInfo;agent:boolean;request?:RequestInfo;onAnalysis:(id:string)=>void}){
 const [drag,setDrag]=useState(false);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [dismissed,setDismissed]=useState<string[]>([]);
 const [agents,setAgents]=useState(()=>localStorage.getItem(agentsKey)??'0');
 const chooseAgents=(value:string)=>{setAgents(value);localStorage.setItem(agentsKey,value)};
 const input=useRef<HTMLInputElement>(null);
 const refresh=useRefresh();
 const shown=request&&(isActive(request)||!dismissed.includes(request.id))?request:undefined;
 const send=async(file?:File)=>{
  if(!file)return;
  setBusy(true);setError('');
  try{
   const saved=await actions.upload(file);
   await actions.request('analyze',{workspace:workspace.name,file:saved.path,name:saved.name,agents});
   await refresh();
  }catch(failure){setError(errorText(failure))}finally{setBusy(false)}
 };
 const drop=(event:DragEvent)=>{event.preventDefault();setDrag(false);void send(event.dataTransfer.files[0])};
 const analysis=typeof (request?.result as {analysis?:string}|null)?.analysis==='string'?(request!.result as {analysis:string}).analysis:request?.params.analysis;
 // While the agent works the page shows only that work: no input to distract from it.
 if(shown)return <AgentWork request={shown} agent={agent}>
  {analysis&&<Control tone="filled" onClick={()=>onAnalysis(analysis)}>{shown.status==='running'?'Xem tiến độ':'Xem phân tích'}</Control>}
  <Control tone="tonal" onClick={()=>setDismissed([...dismissed,shown.id])}>Phân tích file khác</Control>
 </AgentWork>;
 return <Paper elevation={0} className="product-card upload-card">
  <div className="product-card-top"><h2>Phân tích testcase</h2><UploadFileRounded className="mi"/></div>
  <div className={'dropzone'+(drag?' over':'')} onDragOver={event=>{event.preventDefault();setDrag(true)}} onDragLeave={()=>setDrag(false)} onDrop={drop}>
   <UploadFileRounded className="mi"/><p>Kéo file Excel vào đây, hoặc</p>
   <Control tone="tonal" disabled={busy} onClick={()=>input.current?.click()}>{busy?'Đang tải lên':'Chọn file .xlsx'}</Control>
   <input ref={input} type="file" accept=".xlsx,.xlsm" hidden onChange={event=>{void send(event.target.files?.[0]);event.target.value=''}}/>
  </div>
  <TextField select size="small" label="Sub-agent soạn script" value={agents} disabled={busy} onChange={event=>chooseAgents(event.target.value)}
   helperText={agents==='0'?'Một AI làm hết. Chậm hơn, ít tốn token hơn.':'Nhanh hơn với file nhiều case, tốn token hơn. File ít case thì AI vẫn tự làm.'}
   slotProps={{select:{native:true},inputLabel:{shrink:true}}} sx={{maxWidth:420}}>
   <option value="0">Không dùng</option><option value="2">Tối đa 2</option><option value="3">Tối đa 3</option>
  </TextField>
  {error&&<Alert severity="error">{error}</Alert>}
  <small>File được lưu trong ~/.odoo-test/uploads. Agent đọc cả file rồi viết analysis theo skill /odoo-test:analyze.</small>
 </Paper>;
}
export function WorkspaceView({workspace,requests,agent,onCopy,onSession,onAnalysis}:{
 workspace:WorkspaceInfo;requests:RequestInfo[];agent:boolean;onCopy:(command:string)=>void;onSession:(id:string)=>void;onAnalysis:(id:string)=>void;
}){
 const [checks,setChecks]=useState<Check[]|null>(null);
 const [busy,setBusy]=useState('');
 const [error,setError]=useState('');
 const [editing,setEditing]=useState(false);
 const refresh=useRefresh();
 const run=async(label:string,work:()=>Promise<void>)=>{
  setBusy(label);setError('');
  try{await work();await refresh()}catch(failure){setError(errorText(failure))}finally{setBusy('')}
 };
 const lastAnalyze=requests.find(r=>r.type==='analyze'&&r.params.workspace===workspace.name);
 const rows:[string,string][]=[['URL',workspace.url],['Database',workspace.db],
  ['Sitemap',workspace.sitemap?workspace.sitemap.actions+' action · '+workspace.sitemap.builtAt:'chưa dựng'],['Source Odoo',workspace.sourceDir||'chưa đăng ký']];
 return <>
  <Heading title={workspace.name} sub={workspace.url+' · '+workspace.db}/>
  {error&&<Alert severity="error" sx={{mb:2}}>{error}</Alert>}
  <div className="workspace-grid">
   <div className="workspace-col" aria-label="Phân tích testcase">
    <UploadCard workspace={workspace} agent={agent} request={lastAnalyze} onAnalysis={onAnalysis}/>
    <Paper elevation={0} className="product-card session-card">
     <div className="product-card-top"><h2>Phân tích đã lưu</h2><small>{workspace.analyses.length} file</small></div>
     {workspace.analyses.length?workspace.analyses.map(a=><ButtonBase className="workspace-session-row" key={a.id} onClick={()=>onAnalysis(a.id)}>
      <span><strong>{a.file}</strong><code>{a.id}</code></span><small>{a.analysed?a.ready+' sẵn sàng · '+a.needsInfo+' cần thông tin':a.total?a.cases+'/'+a.total+' case đã phân tích':'Đang chờ kết quả'}</small><ChevronRightRounded className="mi"/>
     </ButtonBase>):<p className="muted">Chưa có file nào được phân tích.</p>}
    </Paper>
    <Paper elevation={0} className="product-card session-card">
     <div className="product-card-top"><h2>Phiên kiểm thử</h2><small>{workspace.sessions.length} phiên</small></div>
     {workspace.sessions.length?workspace.sessions.map(s=><ButtonBase className="workspace-session-row" key={s.id} onClick={()=>onSession(s.id)}>
      <span><strong>{s.source}</strong><code>{s.id}</code></span><small>{dateTime(s.created)}</small><State kind={sessionState(s)}/>
     </ButtonBase>):<p className="muted">Workspace này chưa có session.</p>}
    </Paper>
    <DesignCard key={workspace.name} workspace={workspace} agent={agent} request={requests.find(r=>r.type==='bd'&&r.params.workspace===workspace.name)}/>
   </div>
   <div className="workspace-col" aria-label="Cấu hình">
    <Paper elevation={0} className="product-card connection-card">
     <div className="product-card-top"><h2>Thông tin kết nối</h2><DnsRounded className="mi"/></div>
     {editing?<EditConnection key={workspace.name} workspace={workspace} onDone={()=>{setEditing(false);setChecks(null)}}/>
      :<dl className="connection-values">{rows.map(([label,value])=><div key={label}><dt>{label}</dt><dd><code>{value}</code></dd></div>)}</dl>}
     {checks?.map(check=><div className="verification-row" key={check.name}><Disc kind={check.ok?'ok':'fail'}/><span>{check.name}</span><small>{check.detail}</small></div>)}
     <div className="toolbar">{!editing&&<Control tone="tonal" disabled={busy!==''} onClick={()=>setEditing(true)}>Sửa</Control>}<Control tone="tonal" disabled={busy!==''} onClick={()=>run('check',async()=>setChecks((await actions.checkWorkspace(workspace.name)).checks))}>{busy==='check'?'Đang kiểm tra':'Kiểm tra kết nối'}</Control>
      <Control disabled={busy!==''} onClick={()=>run('sitemap',async()=>{await actions.buildSitemap(workspace.name)})}>{busy==='sitemap'?'Đang dựng sitemap':'Dựng lại sitemap'}</Control></div>
    </Paper>
    <AccountsCard key={'accounts-'+workspace.name} workspace={workspace}/>
   </div>
  </div>
  <Next text="Kiểm tra lại cấu hình workspace." command={'oqa workspace check '+workspace.name} onCopy={onCopy}/>
 </>;
}
