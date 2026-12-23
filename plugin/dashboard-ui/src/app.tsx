import { Component, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { Alert, AppBar, ButtonBase, CssBaseline, Snackbar, ThemeProvider, Tooltip, useMediaQuery } from '@mui/material';
import MonitorHeartRounded from '@mui/icons-material/MonitorHeartRounded';
import SmartToyRounded from '@mui/icons-material/SmartToyRounded';
import WebAssetRounded from '@mui/icons-material/WebAssetRounded';
import ManageSearchRounded from '@mui/icons-material/ManageSearchRounded';
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded';
import AssessmentRounded from '@mui/icons-material/AssessmentRounded';
import FolderRounded from '@mui/icons-material/FolderRounded';
import HistoryRounded from '@mui/icons-material/HistoryRounded';
import CheckRounded from '@mui/icons-material/CheckRounded';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Router, useLocation, useRoute } from 'wouter';
import { useHashLocation } from 'wouter/use-hash-location';
import { useAdvance } from './advance';
import { useAnalysis, useOverview, useSession } from './api';
import { AgentChat, latestNote } from './chat';
import { dateTime, isActive, type Overview, type Phase, type WorkspaceInfo } from './model';
import { RunView } from './run';
import { Home } from './screens/home';
import { AnalyzeView } from './screens/plan';
import { Report } from './screens/report';
import { Empty } from './screens/shared';
import { StorageView } from './screens/storage';
import { NewWorkspace, WorkspaceView } from './screens/workspace';
import { theme } from './ui';
import { ToolbarSelect } from './toolbar-select';
import './app.css';

const client=new QueryClient();
// A screen that fails to draw must not blank the whole page: say so, and let the user reload.
class Guard extends Component<{children:ReactNode;resetKey:string},{error:Error|null}>{
 state={error:null as Error|null};
 static getDerivedStateFromError(error:Error){return {error}}
 componentDidUpdate(previous:{resetKey:string}){if(previous.resetKey!==this.props.resetKey&&this.state.error)this.setState({error:null})}
 render(){
  return this.state.error?<Alert severity="error" action={<ButtonBase onClick={()=>location.reload()}>Tải lại</ButtonBase>}>Màn hình này gặp lỗi khi hiển thị: {this.state.error.message}</Alert>:this.props.children;
 }
}
type Step='workspace'|'analyze'|'run'|'report';
const steps=[['workspace','Workspace',WebAssetRounded],['analyze','Analyze',ManageSearchRounded],['run','Chạy',PlayArrowRounded],['report','Báo cáo',AssessmentRounded]] as const;

// Which step a session belongs on right now.
function stepFor(phase:Phase):Step{
 return phase==='done'?'report':'run';
}
const path={
 home:'/',new:'/new',storage:'/storage',workspace:(ws:string)=>'/w/'+ws,analysis:(ws:string,id:string)=>'/w/'+ws+'/a/'+id,
 session:(ws:string,sid:string,step:string)=>'/w/'+ws+'/s/'+sid+'/'+step,
};
type HeaderProps={step:Step|null;workspace?:WorkspaceInfo;workspaces:WorkspaceInfo[];sessionId?:string;done:Step[];agent:Overview['agent'];waiting:number;
 onHome:()=>void;onWorkspace:(value:string)=>void;onSession:(value:string)=>void;onStep:(step:Step)=>void};
function Header({step,workspace,workspaces,sessionId,done,agent,waiting,onHome,onWorkspace,onSession,onStep}:HeaderProps){
 const conn=agent.connected?'Agent sẵn sàng':agent.busy?'Agent đang bận':'Chưa có agent';
 return <AppBar component="header" position="sticky" color="transparent" elevation={0} className="header">
  <div className="app-toolbar"><div className="top"><div className="cluster">
   <ButtonBase className="brand" onClick={onHome} aria-label="oqa, trang chủ"><span className="brand-icon"><MonitorHeartRounded className="mi"/></span>oqa</ButtonBase>
   <ToolbarSelect label="Workspace" className="workspace-picker" value={workspace?.name??''} onChange={onWorkspace}
    choices={[{value:'',label:'Tất cả workspace',icon:WebAssetRounded},...workspaces.map(ws=>({value:ws.name,label:ws.name,icon:FolderRounded}))]}/>
   {workspace&&workspace.sessions.length>0&&<ToolbarSelect label="Session" className="session-picker" value={sessionId??''} onChange={onSession}
     choices={[{value:'',label:'Chọn session',icon:HistoryRounded},...workspace.sessions.map(s=>({value:s.id,label:s.source.replace(/\.xls[xm]$/,'')+' · '+dateTime(s.created).slice(0,-5),icon:HistoryRounded}))]}/>}
  </div><Tooltip title={agent.connected?'Một phiên Claude, Codex hoặc agy đang nhận việc từ trang này.':'Gọi /odoo-test:dashboard trong Claude, Codex hoặc agy để agent nhận việc (phân tích, soạn recipe, sửa lệnh).'}>
   <div className={'conn '+(agent.connected?'on':'off')}><SmartToyRounded className="mi"/><span className="small">{conn}{waiting>0?' · '+waiting+' việc chờ':''}</span></div></Tooltip></div>
  {workspace&&<nav className="steps" aria-label="Các bước">
   <div className="cluster desktop-steps">{steps.map(([key,label,Icon])=><ButtonBase className="step" key={key} aria-current={step===key?'step':undefined}
    onClick={()=>onStep(key)}>{done.includes(key)&&step!==key?<CheckRounded className="mi ok"/>:<Icon className="mi"/>}{label}</ButtonBase>)}</div>
   <ToolbarSelect label="Bước kiểm thử" className="mobile-step" value={step??'workspace'} onChange={value=>onStep(value as Step)}
    choices={steps.map(([key,label,icon],i)=>({value:key,label:(i+1)+'/5 · '+label,icon}))}/>
  </nav>}
  </div>
 </AppBar>;
}
function App(){
 const [,navigate]=useLocation();
 const [isHome]=useRoute('/');
 const [isNew]=useRoute('/new');
 const [isStorage]=useRoute('/storage');
 const [,workspaceParams]=useRoute('/w/:ws');
 const [,analysisParams]=useRoute('/w/:ws/a/:aid');
 const [,sessionParams]=useRoute('/w/:ws/s/:sid/:step');
 const overview=useOverview();
 const data=overview.data;
 const workspaces=data?.workspaces??[];
 const wsName=sessionParams?.ws??analysisParams?.ws??workspaceParams?.ws;
 const workspace=workspaces.find(w=>w.name===wsName);
 const sid=sessionParams?.sid;
 const summary=workspace?.sessions.find(s=>s.id===sid);
 const detail=useSession(sid,summary?.phase==='running'||summary?.phase==='paused'||!summary).data;
 const analysisId=analysisParams?.aid??detail?.analysis;
 const analysis=useAnalysis(workspace?.name,analysisParams?.aid).data;
 const [notice,setNotice]=useState('');
 const [chat,setChat]=useState(false);
 const go=useCallback((to:string)=>{navigate(to);window.scrollTo(0,0)},[navigate]);
 const requests=data?.requests??[];
 const agent=data?.agent??{connected:false,busy:false,seen:null};
 const agentReady=agent.connected||agent.busy;
 const waiting=requests.filter(isActive).length;
 const step:Step|null=sessionParams?(sessionParams.step as Step):analysisParams?'analyze':workspaceParams?'workspace':null;
 useAdvance({overview:data,workspace,detail,step,go,notify:setNotice});
 const lastAnalysis=workspace?.analyses[0]?.id;
 const done:Step[]=useMemo(()=>{
  const out:Step[]=[];
  if(workspace?.sitemap)out.push('workspace');
  if(detail){out.push('analyze');if(detail.phase==='done')out.push('run','report')}
  return out;
 },[workspace,detail]);
 const openWorkspace=(name:string,id?:string)=>{
  if(!name){go(path.home);return}
  const target=workspaces.find(w=>w.name===name);
  const chosen=id??target?.sessions[0]?.id;
  const phase=target?.sessions.find(s=>s.id===chosen)?.phase;
  go(chosen?path.session(name,chosen,stepFor(phase??'ready')):path.workspace(name));
 };
 const onStep=(next:Step)=>{
  if(!workspace)return;
  if(next==='workspace')return go(path.workspace(workspace.name));
  if(next==='analyze'){
   const id=analysisId??lastAnalysis;
   return id?go(path.analysis(workspace.name,id)):go(path.workspace(workspace.name));
  }
  const current=sid??(analysisParams?analysis?.currentSession:workspace.sessions[0]?.id);
  if(!current){setNotice('Chưa có session. Phân tích testcase rồi bấm Run.');return}
  go(path.session(workspace.name,current,next));
 };
 const copy=async(command:string)=>{
  try{await navigator.clipboard.writeText(command);setNotice('Đã sao chép lệnh.')}
  catch{
   const input=document.createElement('textarea');
   input.value=command;document.body.append(input);input.select();
   const copied=document.execCommand('copy');input.remove();
   setNotice(copied?'Đã sao chép lệnh.':'Chọn và sao chép dòng lệnh.');
  }
 };
 useEffect(()=>{
  const onScroll=()=>document.body.classList.toggle('scroll-shadow',window.scrollY>0);
  window.addEventListener('scroll',onScroll,{passive:true});
  return ()=>window.removeEventListener('scroll',onScroll);
 },[]);
 let screen;
 if(overview.isError)screen=<Alert severity="error">Không kết nối được máy chủ dashboard. Chạy lại <code>oqa dashboard</code>.</Alert>;
 else if(!data)screen=<p className="panel">Đang tải.</p>;
 else if(isStorage)screen=<StorageView onBack={()=>go(path.home)} onOpen={openWorkspace} onNotice={setNotice}/>;
 else if(isHome||(!isNew&&!wsName))screen=<Home onStorage={()=>go(path.storage)} workspaces={workspaces} onCreate={()=>go(path.new)} onOpen={openWorkspace}/>;
 else if(isNew)screen=<NewWorkspace onBack={()=>go(path.home)} onOpen={name=>go(path.workspace(name))}/>;
 else if(!workspace)screen=<Empty title="Workspace" text={'Không có workspace '+wsName+'.'} command="oqa workspace list" onCopy={copy}/>;
 else if(analysisParams)screen=<AnalyzeView key={analysisParams.aid} workspace={workspace} detail={analysis} requests={requests} agent={agentReady} onCopy={copy} onSession={id=>openWorkspace(workspace.name,id)} onRun={id=>go(path.session(workspace.name,id,'run'))}/>;
 else if(sessionParams){
  if(!detail)screen=<p className="panel">Đang tải phiên {sessionParams.sid}.</p>;
  else if(sessionParams.step==='report')screen=<Report detail={detail} onRun={()=>go(path.session(workspace.name,detail.id,'run'))} onCopy={copy} onNotice={setNotice}/>;
  else screen=<RunView key={detail.id} note={latestNote(data)?.text} onChat={()=>setChat(true)} detail={detail} workspace={workspace} agent={agentReady} onNavigate={s=>go(path.session(workspace.name,detail.id,s))} onCopy={copy} onNotice={setNotice}/>;
 }else screen=<WorkspaceView workspace={workspace} requests={requests} agent={agentReady} onCopy={copy}
  onSession={id=>openWorkspace(workspace.name,id)} onAnalysis={id=>go(path.analysis(workspace.name,id))}/>;
 return <>
  <Header step={step} workspace={workspace} workspaces={workspaces} sessionId={sid} done={done} agent={agent} waiting={waiting}
   onHome={()=>go(path.home)} onWorkspace={openWorkspace} onSession={id=>id&&workspace&&openWorkspace(workspace.name,id)} onStep={onStep}/>
  <main className={'container '+(step==='run'?'run':'')}><Guard resetKey={location.hash}>{screen}</Guard></main>
  <AgentChat data={data} open={chat} onOpen={setChat} about={[wsName&&'workspace '+wsName,sid&&'session '+sid,analysisParams&&'analysis '+analysisParams.aid,step&&'step '+step].filter(Boolean).join(', ')||'home page'}/>
  <Snackbar anchorOrigin={{vertical:'bottom',horizontal:'left'}} message={notice} open={Boolean(notice)} autoHideDuration={3500} onClose={()=>setNotice('')}/>
 </>;
}
function Root(){
 const dark=useMediaQuery('(prefers-color-scheme: dark)');
 const muiTheme=useMemo(()=>theme(dark),[dark]);
 return <ThemeProvider theme={muiTheme}><CssBaseline enableColorScheme/>
  <QueryClientProvider client={client}><Router hook={useHashLocation}><App/></Router></QueryClientProvider>
 </ThemeProvider>;
}
createRoot(document.getElementById('root')!).render(<Root/>);
