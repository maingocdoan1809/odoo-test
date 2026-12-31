// Types of what the Python server sends (plugin/oqa/dashboard/readmodel.py) and the small helpers the screens share.
export type Status='idle'|'live'|'ok'|'fail'|'block'|'pause'|'info'|'review';
export type Phase='ready'|'running'|'paused'|'done';
export const labels:Record<Status,string>={idle:'Chờ',live:'Đang chạy',ok:'Đạt',fail:'Sai',block:'Bị chặn',pause:'Tạm dừng',info:'Cần thông tin',review:'Cần duyệt'};

export type Counts={PASS:number;REVIEW:number;FAIL:number;BLOCKED:number;STOPPED:number};
export type SessionInfo={id:string;workspace:string;source:string;analysis:string;created:number;phase:Phase;mode:'live'|'done'|'passed'|'ready';counts:Counts};
export type StoredSession=SessionInfo&{bytes:number;exported:boolean;busy:boolean};
export type Storage={bytes:number;free:number;workspaces:{name:string;bytes:number;sessions:number}[];sessions:StoredSession[]};
export function fileSize(bytes:number):string{
 const [value,unit]=bytes>=1024**3?[bytes/1024**3,'GB']:bytes>=1024**2?[bytes/1024**2,'MB']:[bytes/1024,'KB'];
 return value.toLocaleString('vi-VN',{maximumFractionDigits:value<10?1:0})+' '+unit;
}
export type AnalysisInfo={id:string;file:string;created:number;analysed:boolean;total:number|null;cases:number;ready:number;needsInfo:number};
export type WorkspaceInfo={
 name:string;url:string;db:string;login:string;lang:string;envs:string[];profiles:string[];logins:Record<string,string>;sourceDir:string;bdRoots:string[];
 sitemap:{builtAt:string;actions:number}|null;sessions:SessionInfo[];analyses:AnalysisInfo[];
};
export type RequestInfo={
 id:string;type:'bd'|'analyze'|'answer'|'start'|'repair'|'look'|'review'|'chat';skill:string;params:Record<string,string>;status:'pending'|'running'|'done'|'failed';
 created:number;updated:number;messages:Note[];result:unknown;
};
export type Note={at:number;text:string;kind?:'step'|'thought'|'answer'};
// The agent has not finished this request yet.
export const isActive=(request?:RequestInfo|null)=>request?.status==='pending'||request?.status==='running';
export type Overview={home:string;agent:{connected:boolean;busy:boolean;seen:number|null};requests:RequestInfo[];notes?:Note[];workspaces:WorkspaceInfo[]};

export type Source={ref:string;quote:string};
export type StepDef={n:number;action:string;expected:string;action_source:Source;expected_source?:Source|null};
export type Question={ref:string;quote:string;text:string};
type DesignReference=Source&{screen:string;step:number|null;source:string;conflict:string;resolution:string};
export type AnalysisCase={bd_note?:string;bd_refs?:DesignReference[];id:string;title:string;sheet:string;verdict:'ready'|'needs_info'|'skip';role:string;precondition:string;data:string;steps:StepDef[];questions:Question[];skip_reason:string};
export type Answer={case:string;question:string;ref:string;answer:string;at:number};
// Test records by model that a script loads into the database, and takes back after the case.
export type Loads=Record<string,number>;
export type AnalysisDetail={assumed:Record<string,Record<string,string>>;loose:Record<string,Record<string,string>>;data:Record<string,Loads>;scripts:Record<string,Record<string,string>|null>;currentSession:string|null;id:string;workspace:string;analysed:boolean;total:number|null;answers:Answer[];skipped:string[];analysis:{source:{file:string};cases:AnalysisCase[]}|null;sheets:{name:string;hidden:boolean;cells:number}[]};

export type RecipeCase=Omit<AnalysisCase,'data'>&{data:Loads;loose:Record<string,string>;handoff?:boolean;checks:Check[];index:number;recipe:boolean;commands:number;writes:number;problems:string[];approved:boolean;changed:boolean};
export type Logged={case:string;step:number;command:string;op:string;input:unknown;at:number;running:boolean;ok?:boolean;message?:string|null;data?:unknown;actual?:unknown;ms?:number;evidence?:string[]};
// One comparison made by the tool: an approved assertion of a recipe, or its outcome on screen.
export type Check={op:string;args:Record<string,unknown>;step?:number;ok?:boolean;actual?:unknown};
export type StepResult={judged_by?:'tool'|'ai';checks?:Check[];n:number;action:string;expected:string;actual:unknown;status:'PASS'|'FAIL'|'BLOCKED'|'DONE'|'NOT_RUN'|'LOOK';shots:string[];commands:{id:string;op:string;status:string}[]};
export type PausedInfo={mode?:'drive'|'look';remaining?:number[];case:string;command:string;op:string;args:unknown;error:string;controls:{ref?:string;name?:string;label?:string}[];screenshot:string};
export type CaseResult={id:string;status:'PASS'|'REVIEW'|'FAIL'|'BLOCKED'|'STOPPED'|'RUNNING'|'PAUSED';reason:string;steps:StepResult[];ai_judged?:number[];paused:PausedInfo|null;first?:{status:string;reason:string;changes:string[];needs_user:boolean;decision?:{accepted:boolean;at:string};attempts:{at:string;status:string;reason:string;shots:string[]}[]}};
// What was done to the database for a case. A value read back from Odoo is in words already.
export type PreparedItem={kind:'none'|'change'|'records'|'fill';model:string;asked:unknown[];count:number|null;seen?:number|null;reused?:number;stored:{id:number;name:string;values:Record<string,unknown>;before?:Record<string,unknown>}[]};
export type Prepared={status:'LOADED'|'NOT_LOADED';reason:string;at:string;back:string;left:string[];items:PreparedItem[];checked?:{at:string;note:string;changes:string[]};assumed?:Record<string,string>;changed_after_fail?:string};
export type RunBlock={total:number;done:number;elapsed:number;startedAt:number|null;active:{case:string;step:number|null;command:string|null;op:string|null;input:unknown}[];paused:PausedInfo|null;job:{id:string;status:string}|null;waitsFor:string};
export type SessionDetail={
 id:string;workspace:string;env:string;profile:string;analysis:string;source:string;created:number;phase:Phase;approvedAt:string|null;approved:boolean;
 cases:RecipeCase[];runnable:string[];unapproved:string[];confirmed:string[]|null;scope:string[];results:Record<string,CaseResult>;prepared:Record<string,Prepared>;run:RunBlock;stepLog:Record<string,Record<string,Logged[]>>;report:boolean;requests:RequestInfo[];
};
export type Job={id:string;label:string;status:'running'|'done'|'failed';exit:number|null;output:string[]};

// A case's state as the screens draw it.
export function caseStatus(detail:SessionDetail,id:string):Status{
 const result=detail.results[id];
 const verdict=detail.cases.find(c=>c.id===id)?.verdict;
 if(!result)return verdict==='needs_info'?'info':'idle';
 return ({PASS:'ok',REVIEW:'review',FAIL:'fail',BLOCKED:'block',STOPPED:'block',RUNNING:'live',PAUSED:'pause'} as const)[result.status];
}
export function stepStatus(result:CaseResult|undefined,n:number,live:boolean):Status{
 const step=result?.steps.find(s=>s.n===n);
 if(!step||step.status==='NOT_RUN')return 'idle';
 if(step.status==='FAIL')return 'fail';
 if(step.status==='BLOCKED')return 'block';
 if(step.status==='LOOK')return 'info';
 if(live&&result?.status==='PAUSED'&&n===Math.max(...result.steps.filter(s=>s.status!=='NOT_RUN').map(s=>s.n)))return 'pause';
 return 'ok';
}
export function totals(detail:SessionDetail){
 const ids=detail.scope;
 const status=ids.map(id=>caseStatus(detail,id));
 return {ok:status.filter(s=>s==='ok').length,fail:status.filter(s=>s==='fail').length,block:status.filter(s=>s==='block').length,review:status.filter(s=>s==='review').length,
  idle:status.filter(s=>s==='idle'||s==='live'||s==='pause').length,all:ids.length};
}
// Ready cases that have no result yet: they are not tested, whatever else ran.
export const untested=(detail:SessionDetail)=>detail.scope.filter(id=>!detail.results[id]).length;
export const loadsText=(loads:Loads)=>Object.entries(loads).map(([model,count])=>count.toLocaleString('vi-VN')+' '+model).join(', ');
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
// A check in the words of a tester. Anything unusual falls back to the command itself.
export function checkText({op,args}:Check){
 const quoted=(value:unknown)=>Array.isArray(value)?value.map(v=>'“'+v+'”').join(', '):value&&typeof value==='object'?'giá trị đã đọc ở lệnh trước':'“'+value+'”';
 const target=args.field?'trường '+args.field:args.button?'nút '+args.button:args.view?'dạng xem '+args.view:'chữ '+quoted(args.text);
 if(op==='expect.playwright'&&args.why)return String(args.why);
 if(op==='expect.text')return 'Màn hình có chữ '+quoted(args.text);
 if(op==='expect.visible')return 'Có hiện '+target;
 if(op==='expect.absent')return 'Không hiện '+target;
 if(op==='expect.count')return 'Danh sách có đúng '+args.n+' bản ghi';
 if(op==='expect.rows')return 'Danh sách '+[args.contains&&'có '+quoted(args.contains),args.absent&&'không có '+quoted(args.absent)].filter(Boolean).join(' và ');
 if(op==='expect.record')return (args.exists===false?'Danh sách không còn bản ghi ':'Danh sách có bản ghi ')+quoted(args.text)+(args.filter?' khi lọc '+quoted(args.filter):args.domain?' khi lọc theo domain '+JSON.stringify(args.domain):'');
 if(op==='expect.field'){
  const how=args.empty!==undefined?(args.empty?'để trống':'có giá trị'):args.equals!==undefined?'bằng '+quoted(args.equals):args.shown!==undefined?'hiển thị đúng từng chữ '+quoted(args.shown):args.contains!==undefined?'có chứa '+quoted(args.contains):'khớp mẫu '+quoted(args.matches);
  return 'Trường '+args.name+' '+how;
 }
 if(op==='expect.file')return 'Tệp tải về '+[args.count!==undefined&&'gồm '+args.count+' tệp',args.contains&&'có '+quoted(args.contains),args.absent&&'không có '+quoted(args.absent),args.split&&'mỗi tệp có đúng một trong '+quoted(args.split)].filter(Boolean).join(' và ');
 if(op==='expect.chatter')return 'Chatter có '+quoted(args.text);
 if(op==='save')return 'Odoo từ chối lưu';
 return commandLine(op,args);
}
// The tool answers a visibility check with one English word.
// Any value may come back, and React cannot draw an object: a check on a control answers {visible, enabled}, one on a list several rows.
export function actualText(actual:unknown):string{
 if(Array.isArray(actual))return actual.map(actualText).join('\n');
 if(actual&&typeof actual==='object'){
  const said=['dialogs','notifications'].flatMap(key=>{const shown=(actual as Record<string,unknown>)[key];return Array.isArray(shown)?shown.map(actualText):[]});
  return said.length?said.join(' | '):Object.entries(actual).map(([key,value])=>key+': '+(value&&typeof value==='object'?JSON.stringify(value):String(value))).join(', ');
 }
 const text=String(actual);
 return ({visible:'Có hiển thị trên màn hình',absent:'Không xuất hiện trên màn hình'} as Record<string,string>)[text]??text;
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
