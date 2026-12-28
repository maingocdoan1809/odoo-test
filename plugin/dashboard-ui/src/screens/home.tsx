import { ButtonBase, Paper } from '@mui/material';
import AddRounded from '@mui/icons-material/AddRounded';
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded';
import StorageRounded from '@mui/icons-material/StorageRounded';
import DnsRounded from '@mui/icons-material/DnsRounded';
import FolderRounded from '@mui/icons-material/FolderRounded';
import HistoryRounded from '@mui/icons-material/HistoryRounded';
import { dateTime, type SessionInfo, type Status, type WorkspaceInfo } from '../model';
import { Control, Disc, State } from '../ui';
import { Heading } from './shared';

export function sessionState(session:SessionInfo):Status{
 if(session.phase==='running')return 'live';
 if(session.phase==='paused')return 'pause';
 if(session.phase==='ready')return 'idle';
 return session.counts.FAIL+session.counts.BLOCKED+session.counts.STOPPED?'fail':session.counts.REVIEW?'review':'ok';
}
export function Home({workspaces,onCreate,onOpen,onStorage}:{workspaces:WorkspaceInfo[];onCreate:()=>void;onStorage:()=>void;onOpen:(name:string,sid?:string)=>void}){
 const recent=workspaces.flatMap(ws=>ws.sessions.map(session=>({workspace:ws.name,session}))).sort((a,b)=>b.session.created-a.session.created).slice(0,6);
 return <>
  <Heading title="Workspace" sub="Chọn môi trường và mở phiên kiểm thử." action={<div className="heading-actions">
   <Control tone="tonal" startIcon={<StorageRounded/>} onClick={onStorage}>Dung lượng</Control><Control tone="filled" startIcon={<AddRounded/>} onClick={onCreate}>Tạo workspace</Control></div>}/>
  {!workspaces.length&&<Paper elevation={0} className="product-card"><h2>Chưa có workspace</h2><p className="muted">Tạo workspace đầu tiên: nhập URL, database, login và mật khẩu của Odoo có sẵn.</p></Paper>}
  <div className="home-grid">
   <section aria-label="Danh sách workspace" className="workspace-cards">
    {workspaces.map(ws=>{
     const last=ws.sessions[0];
     const passed=last?last.counts.PASS+'/'+(last.counts.PASS+last.counts.REVIEW+last.counts.FAIL+last.counts.BLOCKED+last.counts.STOPPED)+' đạt':undefined;
     return <Paper component="article" elevation={0} className="product-card workspace-card" key={ws.name}>
      <div className="product-card-top"><span className="product-icon"><FolderRounded/></span>{last?<State kind={sessionState(last)}>{last.phase==='done'?passed:undefined}</State>:<State kind="idle">Chưa có session</State>}</div>
      <h2><a className="card-link" href={'#/w/'+ws.name}>{ws.name}</a></h2><code className="host-name">{ws.url}</code>
      <div className="workspace-meta"><span><DnsRounded className="mi"/>{ws.db}</span><span><HistoryRounded className="mi"/>{ws.sessions.length} phiên</span></div>
      <div className="workspace-card-actions"><Control tone="tonal" onClick={()=>onOpen(ws.name,last?.id)}>{last?'Mở phiên gần nhất':'Mở workspace'}</Control></div>
     </Paper>;
    })}
   </section>
   <Paper component="aside" elevation={0} className="product-card recent-card" aria-label="Phiên gần đây">
    <div className="product-card-top"><h2>Phiên gần đây</h2><HistoryRounded className="mi"/></div>
    {recent.map(({workspace,session})=><ButtonBase className="recent-row" key={session.id} aria-label={'Mở phiên '+session.id+' của '+workspace} onClick={()=>onOpen(workspace,session.id)}>
     <Disc kind={sessionState(session)}/><span><strong>{session.source||session.id}</strong><small>{workspace} · {dateTime(session.created)}</small></span><ChevronRightRounded className="mi"/>
    </ButtonBase>)}
    {!recent.length&&<p className="muted">Chưa có phiên nào.</p>}
   </Paper>
  </div>
 </>;
}
