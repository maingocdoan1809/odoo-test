import { memo, useEffect, useRef, useState } from 'react';
import { Alert, Paper, TextField } from '@mui/material';
import { isActive, type RequestInfo } from '../model';
import { Control, State } from '../ui';
import type { Feedback, Question } from './feedback';
import { AgentWork } from './shared';

// The text lives in the box while the user types. The page hears of it after a short pause or when the box is left, so a key press
// draws one box and not the whole analysis.
const PAUSE=300;
const AnswerBox=memo(function AnswerBox({question,value,onAnswer}:{question:Question;value:string;onAnswer:(key:string,text:string)=>void}){
 const [text,setText]=useState(value);
 const timer=useRef(0);
 const told=useRef(value);                                   // what the page knows
 const latest=useRef(value);
 useEffect(()=>{if(value!==told.current){told.current=latest.current=value;setText(value)}},[value]);
 const tell=()=>{
  clearTimeout(timer.current);
  if(latest.current!==told.current){told.current=latest.current;onAnswer(question.key,latest.current)}
 };
 const leave=useRef(tell);
 leave.current=tell;
 useEffect(()=>()=>leave.current(),[]);
 const change=(next:string)=>{
  latest.current=next;setText(next);
  clearTimeout(timer.current);
  timer.current=window.setTimeout(()=>leave.current(),PAUSE);
 };
 return <TextField className="question-input" variant="filled" size="small" multiline minRows={2} fullWidth placeholder="Câu trả lời của bạn"
  value={text} onChange={event=>change(event.target.value)} onBlur={tell}
  slotProps={{htmlInput:{'aria-label':'Trả lời '+question.case+': '+question.text}}}/>;
},(before,after)=>before.question.key===after.question.key&&before.value===after.value&&before.onAnswer===after.onAnswer);

// The open questions of an analysis, each with a box for the answer. Nothing is sent from here: the button at the top of the page sends
// the answers and the skipped cases together.
export function QuestionCard({feedback,request,agent}:{feedback:Feedback;request?:RequestInfo;agent:boolean}){
 const [dismissed,setDismissed]=useState<string[]>([]);
 if(request&&(isActive(request)||!dismissed.includes(request.id)))return <AgentWork request={request} agent={agent}>
  <Control tone="tonal" onClick={()=>setDismissed([...dismissed,request.id])}>Đóng</Control>
 </AgentWork>;
 const {questions,answers,filled}=feedback;
 if(!questions.length)return null;
 return <Paper elevation={0} className="product-card question-card"><div className="product-card-top"><h2>Cần xác nhận</h2><State kind="info">{filled}/{questions.length} đã trả lời</State></div>
  {questions.map(q=><div className="question-row" key={q.key}>
   <code>{q.case}</code><p>{q.text}</p>
   {q.quote&&<small className="muted">{q.ref} · “{q.quote}”</small>}
   <AnswerBox question={q} value={answers[q.key]??''} onAnswer={feedback.setAnswer}/>
  </div>)}
  {feedback.error&&<Alert severity="error">{feedback.error}</Alert>}
  <small className="muted">Điền xong thì bấm "Gửi yêu cầu cho AI" ở đầu trang. Câu chưa trả lời vẫn là cần thông tin. Bản nháp được lưu trên trình duyệt này.</small>
 </Paper>;
}
