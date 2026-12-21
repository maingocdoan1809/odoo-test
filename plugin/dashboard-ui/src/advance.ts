// When a step finishes, the page moves on to the next one by itself.
//   analysis done  -> Analyze     prepared (confirmed) -> Chạy     prepare-and-run -> Chạy and starts it     run finished -> Báo cáo
// Only a change seen while the page is open counts: loading the page with old results never jumps anywhere.
import { useEffect, useRef } from 'react';
import { actions } from './api';
import type { Overview, RequestInfo, SessionDetail, WorkspaceInfo } from './model';

type Go=(to:string)=>void;


export function useAdvance({overview,workspace,detail,step,go,notify}:{
 overview?:Overview;workspace?:WorkspaceInfo;detail?:SessionDetail;step:string|null;go:Go;notify:(text:string)=>void;
}){
 const requests=useRef<Map<string,RequestInfo>|null>(null);
 const session=useRef<{id:string;phase:string;approved:boolean}|null>(null);

 // A request that was pending or running and is now done leads to the page of what it made.
 useEffect(()=>{
  if(!overview)return;
  const before=requests.current;
  requests.current=new Map(overview.requests.map(r=>[r.id,r]));
  if(!before)return;                                        // the first load only records the starting point
  for(const request of overview.requests){
   const previous=before.get(request.id);
   const was=previous?.status;
   if(step==='workspace'&&workspace?.name===request.params.workspace&&request.type==='analyze'
      &&request.status==='running'&&request.params.analysis&&!previous?.params.analysis){
    go('/w/'+workspace.name+'/a/'+request.params.analysis);
    return;
   }
   if(was===undefined||!(was==='pending'||was==='running')||request.status!=='done')continue;
   const owner=overview.workspaces.find(w=>w.name===request.params.workspace);
   if(!owner||(workspace&&workspace.name!==owner.name))continue;
   const result=(request.result??{}) as {analysis?:string;session?:string};
   if(request.type==='analyze'){
    const id=result.analysis??request.params.analysis??owner.analyses.find(a=>a.created*1000>=request.created*1000-1000&&a.analysed)?.id;
    if(id&&step==='workspace'){notify('Đã phân tích xong. Chuyển sang bước Analyze.');go('/w/'+owner.name+'/a/'+id)}
   }else if(request.type==='answer'){
    const id=request.params.analysis;
    if(id&&!location.hash.includes('/a/'+id)){notify('Đã phân tích lại theo câu trả lời. Chuyển sang bước Analyze.');go('/w/'+owner.name+'/a/'+id)}
   }else if(request.type==='start'){
    const id=result.session??request.params.session??owner.sessions.find(s=>s.analysis===request.params.analysis)?.id;
    if(!id)continue;
    if(request.params.autorun==='true'){
     notify('Đã chuẩn bị xong. Bắt đầu chạy.');
     actions.session(id,'run',{}).catch(error=>notify(String(error instanceof Error?error.message:error)));
     go('/w/'+owner.name+'/s/'+id+'/run');
    }else if(request.params.confirmed==='true'){notify('Đã chuẩn bị xong. Chuyển sang bước Chạy.');go('/w/'+owner.name+'/s/'+id+'/run')}
    else{notify('Đã soạn recipe xong. Chuyển sang bước Xác nhận.');go('/w/'+owner.name+'/s/'+id+'/review')}
   }
  }
 },[overview,workspace,step,go,notify]);

 // A session that was approved, or that finished running, while it is on screen.
 useEffect(()=>{
  if(!detail){session.current=null;return}
  const before=session.current;
  session.current={id:detail.id,phase:detail.phase,approved:detail.approved};
  if(!before||before.id!==detail.id)return;
  if(step==='run'&&(before.phase==='running'||before.phase==='paused')&&detail.phase==='done'){notify('Phiên đã chạy xong. Chuyển sang Báo cáo.');go('/w/'+detail.workspace+'/s/'+detail.id+'/report')}
 },[detail,step,go,notify]);
}

