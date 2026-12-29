// The server's JSON API (plugin/oqa/dashboard/app.py): one fetch helper, polling hooks and the actions the buttons call.
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { AnalysisDetail, Job, Overview, RequestInfo, SessionDetail, Storage } from './model';

export class ApiError extends Error {}
export const errorText=(error:unknown)=>error instanceof Error?error.message:String(error);

async function call<T>(path:string,init?:RequestInit):Promise<T>{
 const write=init?.method==='POST';
 const response=await fetch('api/'+path,{...init,headers:{...(write?{'X-OQA':'1'}:{}),...init?.headers}});
 const body=await response.json().catch(()=>({error:response.statusText}));
 if(!response.ok)throw new ApiError(body.error??response.statusText);
 return body as T;
}
const post=<T,>(path:string,body:unknown={},headers:Record<string,string>={})=>
 call<T>(path,{method:'POST',headers:{'Content-Type':'application/json',...headers},body:JSON.stringify(body)});

export const useOverview=()=>useQuery({queryKey:['overview'],queryFn:()=>call<Overview>('overview'),refetchInterval:2000,retry:false});
type Design={pages:{path:string;screen:string;source:string;sheet:string;model:string}[];pending:{path:string;state:string;pending:string[]}[]};
export const useDesign=(workspace:string,version?:number)=>useQuery({queryKey:['bd',workspace,version],
 queryFn:()=>call<Design>('workspaces/'+workspace+'/bd'),retry:false});
export const useDesignPage=(workspace:string,page:string,version?:number)=>useQuery({queryKey:['page',workspace,page,version],enabled:!!page,
 queryFn:()=>call<{text:string;refs:Record<string,string>}>('workspaces/'+workspace+'/bd?page='+encodeURIComponent(page)),retry:false});
export const useSession=(id:string|undefined,fast:boolean)=>useQuery({queryKey:['session',id],enabled:Boolean(id),
 queryFn:()=>call<SessionDetail>('sessions/'+id),refetchInterval:fast?1000:3000,retry:false});
export const useAnalysis=(workspace:string|undefined,id:string|undefined)=>useQuery({queryKey:['analysis',workspace,id],enabled:Boolean(workspace&&id),
 queryFn:()=>call<AnalysisDetail>('analyses/'+workspace+'/'+id),refetchInterval:3000,retry:false});

// Every file is measured, so this is read when the page opens and after a change, not polled.
export const useStorage=()=>useQuery({queryKey:['storage'],queryFn:()=>call<Storage>('storage'),retry:false,refetchOnWindowFocus:false});

export const evidenceUrl=(session:string,path:string)=>'api/sessions/'+session+'/file?path='+encodeURIComponent(path);
export const liveUrl=(session:string,caseId:string)=>'api/sessions/'+session+'/live.png?case='+encodeURIComponent(caseId);
export const reportUrl=(session:string)=>'api/sessions/'+session+'/report.xlsx';

export const actions={
 analyzeDesign:(workspace:string,path:string,file?:File)=>file?
  call('workspaces/'+workspace+'/bd',{method:'POST',headers:{'X-Filename':encodeURIComponent(file.name)},body:file}):
  post('workspaces/'+workspace+'/bd',{path}),
 createWorkspace:(body:{name:string;url:string;db:string;login:string;password:string})=>post<{workspace:string;odooVersion:number}>('workspaces',body),
 updateWorkspace:(name:string,body:{url:string;db:string;profile:string;login:string;password:string})=>post<{workspace:string;odooVersion:number}>('workspaces/'+name+'/update',body),
 removeProfile:(name:string,profile:string)=>post<{workspace:string}>('workspaces/'+name+'/remove-profile',{profile}),
 checkWorkspace:(name:string)=>post<{checks:{name:string;ok:boolean;detail:string}[]}>('workspaces/'+name+'/check'),
 buildSitemap:(name:string)=>post<{actions:number;builtAt:string}>('workspaces/'+name+'/sitemap'),
 upload:(file:File)=>call<{path:string;name:string;size:number}>('uploads',{method:'POST',headers:{'X-Filename':encodeURIComponent(file.name)},body:file}),
 request:(type:RequestInfo['type'],params:Record<string,string>)=>post<RequestInfo>('requests',{type,params}),
 session:(id:string,action:'approve'|'check'|'run'|'resume'|'rerun'|'stop'|'report'|'accept'|'reject',body:Record<string,unknown>={})=>post<Job>('sessions/'+id+'/'+action,body),
 sendFeedback:(workspace:string,analysis:string,answers:{case:string;question:string;ref:string;answer:string}[],skipped:string[])=>post<RequestInfo>('analyses/'+workspace+'/'+analysis+'/answers',{answers,skipped}),
 openSession:(workspace:string,analysis:string)=>post<{session:string;created:boolean}>('analyses/'+workspace+'/'+analysis+'/session'),
 confirm:(session:string,cases:string[])=>post<{confirmed:string[]}>('sessions/'+session+'/confirm',{cases}),
 deleteSession:(id:string)=>post<{deleted:string;bytes:number}>('sessions/'+id+'/delete'),
 // The report as a file on the user's disk. It ends when the file is complete: from then on the session may be deleted.
 downloadReport:async(id:string,name:string)=>{
  const response=await fetch(reportUrl(id));
  if(!response.ok)throw new ApiError((await response.json().catch(()=>({}))).error??response.statusText);
  const link=document.createElement('a');
  link.href=URL.createObjectURL(await response.blob());link.download=name;link.click();
  window.setTimeout(()=>URL.revokeObjectURL(link.href),60000);
 },
 job:(id:string)=>call<Job>('jobs/'+id),
};
// A request just made shows at once, without waiting for the next poll.
export function useShowRequest(){
 const client=useQueryClient();
 return (request:RequestInfo)=>client.setQueryData<Overview>(['overview'],data=>data&&{...data,requests:[request,...data.requests.filter(r=>r.id!==request.id)]});
}
// Run an action, then refresh what the screens show.
export function useRefresh(){
 const client=useQueryClient();
 return ()=>client.invalidateQueries();
}

// Follow a job the server started (recipe check/approve, run) until it ends.
export function useJob(id:string|undefined){
 return useQuery({queryKey:['job',id],enabled:Boolean(id),queryFn:()=>actions.job(id!),refetchInterval:q=>q.state.data?.status==='running'?1000:false});
}
