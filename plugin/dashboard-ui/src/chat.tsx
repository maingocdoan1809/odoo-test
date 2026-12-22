// What the AI is doing, on every page: a button at the bottom opens its steps and thoughts as a conversation the user can write in.
// A message becomes a `chat` request; the agent answers it with `oqa dashboard done`.
import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Fab, IconButton, Paper, TextField } from '@mui/material';
import CheckRounded from '@mui/icons-material/CheckRounded';
import CloseRounded from '@mui/icons-material/CloseRounded';
import PsychologyRounded from '@mui/icons-material/PsychologyRounded';
import SendRounded from '@mui/icons-material/SendRounded';
import SmartToyRounded from '@mui/icons-material/SmartToyRounded';
import { actions, errorText, useShowRequest } from './api';
import { isActive, shortTime, type Overview } from './model';
import { titles } from './screens/shared';

type Line={key:string;at:number;kind:'user'|'title'|'step'|'thought'|'answer'|'error';text:string};
const RECENT_SECONDS=600,WORKING_SECONDS=45;

// Everything said between the user and the AI, oldest first.
function conversation(data?:Overview):Line[]{
 if(!data)return [];
 const lines:Line[]=(data.notes??[]).map((note,i)=>({key:'n'+note.at+i,at:note.at,kind:note.kind??'step',text:note.text}));
 for(const request of data.requests){
  const chat=request.type==='chat';
  lines.push({key:request.id,at:request.created,kind:chat?'user':'title',text:chat?request.params.text:titles[request.type][request.status==='done'?1:request.status==='failed'?2:0]+(request.params.case?' · '+request.params.case:'')});
  request.messages.forEach((message,i)=>{
   if(i===0&&message.text.endsWith(' started'))return;                      // written by the queue, not by the AI
   const last=i===request.messages.length-1&&!isActive(request);
   lines.push({key:request.id+i,at:message.at,kind:last?(request.status==='failed'?'error':'answer'):message.kind??'step',text:message.text});
  });
 }
 return lines.sort((a,b)=>a.at-b.at);
}
// The last thing the AI said it is doing, for the progress card. Nothing when it has been quiet for a while.
export function latestNote(data?:Overview){
 const last=conversation(data).filter(line=>line.kind==='step'||line.kind==='thought').at(-1);
 return last&&Date.now()/1000-last.at<RECENT_SECONDS?last:undefined;
}

export function AgentChat({data,about,open,onOpen}:{data?:Overview;about:string;open:boolean;onOpen:(open:boolean)=>void}){
 const [text,setText]=useState('');
 const [error,setError]=useState('');
 const [sending,setSending]=useState(false);
 const [seen,setSeen]=useState(()=>Date.now()/1000);
 const feed=useRef<HTMLDivElement>(null);
 const show=useShowRequest();
 const lines=useMemo(()=>conversation(data),[data]);
 const last=lines.at(-1);
 const working=(data?.requests.some(r=>r.status==='running')??false)||(last?.kind==='step'||last?.kind==='thought')&&Date.now()/1000-last.at<WORKING_SECONDS;
 const waiting=data?.requests.some(r=>r.type==='chat'&&r.status==='pending')??false;
 const agent=data?.agent;
 const unread=lines.filter(line=>line.at>seen&&(line.kind==='answer'||line.kind==='error')).length;      // steps are too many to count
 useEffect(()=>{if(open){feed.current?.scrollTo({top:feed.current.scrollHeight});setSeen(Date.now()/1000)}},[open,last?.key]);
 const send=async()=>{
  const message=text.trim();
  if(!message||sending)return;
  setSending(true);setError('');
  try{show(await actions.request('chat',{text:message,about}));setText('')}
  catch(failure){setError(errorText(failure))}
  finally{setSending(false)}
 };
 if(!open)return <Fab className="chat-button" color="primary" variant="extended" onClick={()=>onOpen(true)} aria-label={'Mở khung chat với AI'+(unread?', '+unread+' tin mới':'')}>
  <SmartToyRounded className={working?'chat-working':undefined}/>{working?'AI đang làm':'Chat với AI'}{unread>0&&<span className="chat-unread">{unread>9?'9+':unread}</span>}
 </Fab>;
 const status=working?'Đang làm việc':agent?.connected?'Sẵn sàng':agent?.busy?'Đang bận':'Chưa có agent';
 return <Paper elevation={6} component="aside" className="chat-panel" aria-label="Chat với AI" onKeyDown={event=>{if(event.key==='Escape')onOpen(false)}}>
  <div className="chat-head"><SmartToyRounded className="mi"/><strong>AI đang làm gì</strong><small>{status}</small>
   <IconButton size="small" onClick={()=>onOpen(false)} aria-label="Đóng khung chat"><CloseRounded/></IconButton></div>
  <div className="chat-feed" ref={feed} aria-live="polite">
   {!lines.length&&<p className="muted">Chưa có gì. AI sẽ ghi việc đang làm và suy nghĩ ở đây.</p>}
   {lines.map(line=><div key={line.key} className={'chat-line '+line.kind}>
    {line.kind==='thought'&&<PsychologyRounded className="mi"/>}{line.kind==='step'&&<CheckRounded className="mi"/>}
    <span>{line.text}</span><small>{shortTime.format(line.at*1000)}</small></div>)}
   {working&&<p className="thought-line typing" aria-hidden="true"><span/><span/><span/></p>}
  </div>
  {agent&&!agent.connected&&!agent.busy?<Alert severity="warning">Chưa có agent. Gọi <code>/odoo-test:dashboard</code> trong Claude, Codex hoặc agy, tin nhắn sẽ chờ ở đây.</Alert>
   :waiting&&<p className="chat-hint">{working?'Đã gửi. AI đang làm việc khác, đọc tin của bạn ngay khi xong.':'Đã gửi. Đang chờ AI đọc tin.'}</p>}
  {error&&<Alert severity="error">{error}</Alert>}
  <form className="chat-form" onSubmit={event=>{event.preventDefault();void send()}}>
   <TextField fullWidth multiline maxRows={5} size="small" autoFocus placeholder="Nhắn cho AI" value={text} onChange={event=>setText(event.target.value)}
    onKeyDown={event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.nativeEvent.isComposing){event.preventDefault();void send()}}}
    slotProps={{htmlInput:{'aria-label':'Nhắn cho AI',maxLength:4000}}}/>
   <IconButton type="submit" color="primary" disabled={!text.trim()||sending} aria-label="Gửi"><SendRounded/></IconButton>
  </form>
 </Paper>;
}
