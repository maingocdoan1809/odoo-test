// Types of what the Python server sends (plugin/oqa/dashboard/readmodel.py) and the small helpers the screens share.
export type Status='idle'|'live'|'ok'|'fail'|'block'|'pause'|'info';
export type Phase='ready'|'running'|'paused'|'done';
export const labels:Record<Status,string>={idle:'Chờ',live:'Đang chạy',ok:'Đạt',fail:'Sai',block:'Bị chặn',pause:'Tạm dừng',info:'Cần thông tin'};

export type Counts={PASS:number;FAIL:number;BLOCKED:number;STOPPED:number};
export type SessionInfo={id:string;workspace:string;source:string;analysis:string;created:number;phase:Phase;mode:'live'|'done'|'passed'|'ready';counts:Counts};
export type AnalysisInfo={id:string;file:string;created:number;analysed:boolean;total:number|null;cases:number;ready:number;needsInfo:number};
export type WorkspaceInfo={
 name:string;url:string;db:string;login:string;lang:string;envs:string[];profiles:string[];sourceDir:string;bdRoots:string[];
 sitemap:{builtAt:string;actions:number}|null;sessions:SessionInfo[];analyses:AnalysisInfo[];
};
export type RequestInfo={
 id:string;type:'bd'|'analyze'|'answer'|'start'|'repair';skill:string;params:Record<string,string>;status:'pending'|'running'|'done'|'failed';
 created:number;updated:number;messages:{at:number;text:string;kind?:'step'|'thought'}[];result:unknown;
};
export type Overview={home:string;agent:{connected:boolean;busy:boolean;seen:number|null};requests:RequestInfo[];workspaces:WorkspaceInfo[]};

export type Source={ref:string;quote:string};
export type StepDef={n:number;action:string;expected:string;action_source:Source;expected_source?:Source|null};
export type Question={ref:string;quote:string;text:string};
type DesignReference=Source&{screen:string;step:number|null;source:string;conflict:string;resolution:string};
export type AnalysisCase={bd_note?:string;bd_refs?:DesignReference[];id:string;title:string;sheet:string;verdict:'ready'|'needs_info'|'skip';role:string;precondition:string;data:string;steps:StepDef[];questions:Question[];skip_reason:string};
export type Answer={case:string;question:string;ref:string;answer:string;at:number};
export type AnalysisDetail={currentSession:string|null;id:string;workspace:string;analysed:boolean;total:number|null;answers:Answer[];skipped:string[];analysis:{source:{file:string};cases:AnalysisCase[]}|null;sheets:{name:string;hidden:boolean;cells:number}[]};

export type RecipeCase=AnalysisCase&{handoff?:boolean;index:number;recipe:boolean;commands:number;writes:number;problems:string[];approved:boolean;changed:boolean};
export type Logged={case:string;step:number;command:string;op:string;input:unknown;at:number;running:boolean;ok?:boolean;message?:string|null;data?:unknown;actual?:unknown;ms?:number;evidence?:string[]};
export type StepResult={n:number;action:string;expected:string;actual:string|null;status:'PASS'|'FAIL'|'DONE'|'NOT_RUN';shots:string[];commands:{id:string;op:string;status:string}[]};
export type PausedInfo={mode?:'drive';remaining?:number[];case:string;command:string;op:string;args:unknown;error:string;controls:{ref?:string;name?:string;label?:string}[];screenshot:string};
export type CaseResult={id:string;status:'PASS'|'FAIL'|'BLOCKED'|'STOPPED'|'RUNNING'|'PAUSED';reason:string;steps:StepResult[];paused:PausedInfo|null};
export type RunBlock={total:number;done:number;elapsed:number;startedAt:number|null;current:{case:string;step:number;command:string;op:string;input:unknown}|null;paused:PausedInfo|null;job:{id:string;status:string}|null};
export type SessionDetail={
 id:string;workspace:string;env:string;profile:string;analysis:string;source:string;created:number;phase:Phase;approvedAt:string|null;approved:boolean;
 cases:RecipeCase[];runnable:string[];unapproved:string[];confirmed:string[]|null;scope:string[];results:Record<string,CaseResult>;run:RunBlock;stepLog:Record<string,Record<string,Logged[]>>;report:boolean;requests:RequestInfo[];
};
export type Job={id:string;label:string;status:'running'|'done'|'failed';exit:number|null;output:string[]};

// A case's state as the screens draw it.
export function caseStatus(detail:SessionDetail,id:string):Status{
 const result=detail.results[id];
 if(detail.phase==='running'&&detail.run.current?.case===id)return 'live';
 const verdict=detail.cases.find(c=>c.id===id)?.verdict;
 if(!result)return verdict==='needs_info'?'info':'idle';
 return ({PASS:'ok',FAIL:'fail',BLOCKED:'block',STOPPED:'block',RUNNING:'live',PAUSED:'pause'} as const)[result.status];
}
export function stepStatus(result:CaseResult|undefined,n:number,live:boolean):Status{
 const step=result?.steps.find(s=>s.n===n);
 if(!step||step.status==='NOT_RUN')return 'idle';
 if(step.status==='FAIL')return 'fail';
 if(live&&result?.status==='PAUSED'&&n===Math.max(...result.steps.filter(s=>s.status!=='NOT_RUN').map(s=>s.n)))return 'pause';
 return 'ok';
}
export function totals(detail:SessionDetail){
 const ids=detail.scope;
 const status=ids.map(id=>caseStatus(detail,id));
 return {ok:status.filter(s=>s==='ok').length,fail:status.filter(s=>s==='fail').length,block:status.filter(s=>s==='block').length,
  idle:status.filter(s=>s==='idle'||s==='live'||s==='pause').length,all:ids.length};
}
// Ready cases that have no result yet: they are not tested, whatever else ran.
export const untested=(detail:SessionDetail)=>detail.scope.filter(id=>!detail.results[id]).length;
export const inScope=(detail:SessionDetail)=>detail.cases.filter(c=>detail.scope.includes(c.id));
export function clock(seconds:number){
 return [Math.floor(seconds/60),seconds%60].map(x=>String(x).padStart(2,'0')).join(':');
}
export const shortTime=new Intl.DateTimeFormat('vi-VN',{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
export const dateTime=(epoch:number)=>epoch?new Date(epoch*1000).toLocaleString('vi-VN',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).replace(',',' ·'):'';
// One line for a command: `set {"values":{"subject":"x"}}`.
export function commandLine(op:string,input:unknown){
 const text=input&&typeof input==='object'&&Object.keys(input as object).length?JSON.stringify(input):'';
 return text?op+' '+text:op;
}
export const duration=(ms?:number|null)=>typeof ms==='number'?(ms>=1000?(ms/1000).toFixed(1)+' s':ms+' ms'):'';
export function outputLine(entry:Logged){
 if(entry.running)return 'Đang thực hiện';
 const parts:string[]=[entry.ok?'ok':'lỗi'];
 if(entry.message)parts.push(entry.message);
 const value=entry.actual??entry.data;
 if(value!==undefined&&value!==null&&value!=='')parts.push(typeof value==='string'?value:JSON.stringify(value));
 return parts.join(' · ');
}
