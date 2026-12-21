import { useState } from 'react';
import { Alert, Paper, TextField } from '@mui/material';
import type { RequestInfo } from '../model';
import { Control, State } from '../ui';
import type { Feedback } from './feedback';
import { AgentWork } from './shared';

// The open questions of an analysis, each with a box for the answer. Nothing is sent from here: the button at the top of the page sends
// the answers and the skipped cases together.
export function QuestionCard({feedback,request,agent}:{feedback:Feedback;request?:RequestInfo;agent:boolean}){
 const [dismissed,setDismissed]=useState<string[]>([]);
 const active=request&&(request.status==='pending'||request.status==='running');
 if(request&&(active||!dismissed.includes(request.id)))return <AgentWork request={request} agent={agent}>
  <Control tone="tonal" onClick={()=>setDismissed([...dismissed,request.id])}>Đóng</Control>
 </AgentWork>;
 const {questions,answers,filled}=feedback;
 if(!questions.length)return null;
 return <Paper elevation={0} className="product-card question-card"><div className="product-card-top"><h2>Cần xác nhận</h2><State kind="info">{filled}/{questions.length} đã trả lời</State></div>
  {questions.map(q=><div className="question-row" key={q.key}>
   <code>{q.case}</code><p>{q.text}</p>
   {q.quote&&<small className="muted">{q.ref} · “{q.quote}”</small>}
   <TextField className="question-input" variant="filled" size="small" multiline minRows={2} fullWidth placeholder="Câu trả lời của bạn"
    value={answers[q.key]??''} onChange={event=>feedback.setAnswer(q.key,event.target.value)}
    slotProps={{htmlInput:{'aria-label':'Trả lời '+q.case+': '+q.text}}}/>
  </div>)}
  {feedback.error&&<Alert severity="error">{feedback.error}</Alert>}
  <small className="muted">Điền xong thì bấm "Gửi yêu cầu cho AI" ở đầu trang. Câu chưa trả lời vẫn là cần thông tin. Bản nháp được lưu trên trình duyệt này.</small>
 </Paper>;
}
