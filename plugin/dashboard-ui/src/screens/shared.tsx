import type { ReactNode } from 'react';
import { Alert } from '@mui/material';
import type { RequestInfo } from '../model';
import { Next } from '../ui';

export function Heading({title,sub,action}:{title:string;sub?:ReactNode;action?:ReactNode}){
 return <div className="heading"><div><h1>{title}</h1>{sub&&<p className="muted">{sub}</p>}</div>{action}</div>;
}
export function Empty({title,text,command,onCopy}:{title:string;text:string;command:string;onCopy:(command:string)=>void}){
 return <><Heading title={title}/><p className="panel">{text}</p><Next text="Tiếp tục trong CLI." command={command} onCopy={onCopy}/></>;
}
const skillName:Record<RequestInfo['type'],string>={analyze:'phân tích testcase',start:'soạn recipe',repair:'sửa lệnh bị dừng'};
// Where a request for the agent stands. The agent is the Claude, Codex or agy session that ran /odoo-test:dashboard.
export function RequestNote({request,agent}:{request:RequestInfo;agent:boolean}){
 const last=request.messages.at(-1)?.text;
 const text={pending:agent?'Đang chờ agent nhận việc.':'Chưa có agent. Trong Claude, Codex hoặc agy, gọi /odoo-test:dashboard để agent nhận việc từ trang này.',
  running:'Agent đang '+skillName[request.type]+'.',done:'Agent đã xong.',failed:'Agent báo lỗi.'}[request.status];
 return <Alert className="request-note" severity={request.status==='failed'?'error':request.status==='done'?'success':request.status==='pending'&&!agent?'warning':'info'}>
  <strong>{skillName[request.type][0].toUpperCase()+skillName[request.type].slice(1)}</strong> · {text}{last&&request.status!=='pending'&&<small> {last}</small>}
 </Alert>;
}
