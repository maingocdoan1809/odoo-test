// What the user decides on the Analyze page before asking the AI to analyse again: which cases to skip and what to answer.
// Both are kept as a draft in this browser while the user works, and go to the agent together in one request.
import { useEffect, useMemo, useState } from 'react';
import { actions, useRefresh } from '../api';
import type { AnalysisDetail } from '../model';

export type Question={key:string;case:string;ref:string;quote:string;text:string};
type Draft={answers:Record<string,string>;skipped:string[]|null};
const storeKey=(id:string)=>'oqa-feedback-'+id;
function readDraft(id:string):Draft{
 try{return {answers:{},skipped:null,...JSON.parse(localStorage.getItem(storeKey(id))??'{}')}}catch{return {answers:{},skipped:null}}
}
export function useFeedback(detail:AnalysisDetail|undefined,workspace:string){
 const id=detail?.id??'';
 const saved=useMemo(()=>Object.fromEntries((detail?.answers??[]).map(a=>[a.case+'|'+a.ref+'|'+a.question,a.answer])),[detail?.answers]);
 const savedSkipped=useMemo(()=>detail?.skipped??[],[detail?.skipped]);
 const [draft,setDraft]=useState<Draft>(()=>readDraft(id));
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const refresh=useRefresh();
 useEffect(()=>{if(id)setDraft(readDraft(id))},[id]);
 useEffect(()=>{if(id)localStorage.setItem(storeKey(id),JSON.stringify(draft))},[draft,id]);
 const skipped=draft.skipped??savedSkipped;
 const answers={...saved,...draft.answers};
 const questions:Question[]=useMemo(()=>(detail?.analysis?.cases??[]).filter(c=>c.verdict==='needs_info'&&!skipped.includes(c.id))
  .flatMap(c=>c.questions.map(q=>({key:c.id+'|'+q.ref+'|'+q.text,case:c.id,ref:q.ref,quote:q.quote,text:q.text}))),[detail?.analysis,skipped]);
 const filled=questions.filter(q=>(answers[q.key]??'').trim()).length;
 const newAnswers=questions.filter(q=>(answers[q.key]??'').trim()&&answers[q.key]!==saved[q.key]).length;
 const skipChanged=skipped.length!==savedSkipped.length||skipped.some(c=>!savedSkipped.includes(c));
 const changes=newAnswers+(skipChanged?Math.max(1,Math.abs(skipped.length-savedSkipped.length)):0);
 return {
  skipped,answers,questions,filled,changes,busy,error,
  toggleSkip:(caseId:string)=>setDraft({...draft,skipped:skipped.includes(caseId)?skipped.filter(c=>c!==caseId):[...skipped,caseId]}),
  setAnswer:(key:string,text:string)=>setDraft({...draft,answers:{...draft.answers,[key]:text}}),
  send:async()=>{
   setBusy(true);setError('');
   try{
    await actions.sendFeedback(workspace,id,questions.filter(q=>(answers[q.key]??'').trim()).map(q=>({case:q.case,question:q.text,ref:q.ref,answer:answers[q.key]})),skipped);
    await refresh();
   }catch(failure){setError(failure instanceof Error?failure.message:String(failure))}finally{setBusy(false)}
  },
 };
}
export type Feedback=ReturnType<typeof useFeedback>;
