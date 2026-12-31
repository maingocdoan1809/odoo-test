import { useState } from 'react';
import { Alert, ButtonBase } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import type { CaseResult, RecipeCase } from './model';

// A failed run in the words of a tester. The tool's own message stays available, folded away.
function explain(status:CaseResult['status'],reason:string){
 const flat=reason.replace(/\s+/g,' ').trim();
 const title=flat.split(/: (?=Locator |expected |\()|\. Call log| Call log:/)[0].replace(/^c\d+: /,'');
 const locator=flat.match(/expected to (?:have|contain) (?:text|count|value) '(.*?)' Actual value: (.*?)(?: Error:| Call log:|$)/);
 const pair=flat.match(/: expected (.*?), got (.*)$/);
 const found=locator??pair;
 const kind=status==='BLOCKED'||status==='STOPPED'||status==='PAUSED'?'Chưa test được'
  :/effect unknown|Timeout \d+ms exceeded(?!.*expect)|playwright code failed/.test(flat)?'Tool không thao tác được'
  :/element\(s\) not found|Actual value: None/.test(flat)?'Không tìm thấy trên màn hình':'Màn hình khác với mong đợi';
 const hint=kind==='Không tìm thấy trên màn hình'?'Có thể màn hình thiếu, cũng có thể script tìm sai chỗ. Xem ảnh để phân biệt.':'';
 return {kind,title,hint,expected:found?.[1],actual:found&&found[2]!=='None'?found[2]:undefined};
}
// What a failed step saw: the value itself, unless it is the tool's log.
export const technical=(actual:unknown)=>/Locator|Call log|Traceback/.test(String(actual??''));
// Two lists of texts are compared item by item, so the reader sees only what differs.
function difference(expected:string,actual:string){
 if(!expected.startsWith('[')||!actual.startsWith('[')||!actual.endsWith(']'))return null;
 const items=(text:string)=>[...text.matchAll(/'([^']*)'/g)].map(m=>m[1]);
 const want=items(expected),got=items(actual);
 return {missing:want.filter(x=>!got.includes(x)),extra:got.filter(x=>!want.includes(x))};
}
export function Finding({c,result}:{c:RecipeCase;result:CaseResult}){
 const found=explain(result.status,result.reason);
 const step=result.steps.find(s=>s.status==='FAIL'||s.status==='BLOCKED');
 const source=c.steps.find(s=>s.n===step?.n)?.expected_source;
 const lists=found.expected&&found.actual?difference(found.expected,found.actual):null;
 return <Alert severity={result.status==='FAIL'?'error':'warning'} sx={{mb:2}}>
  <strong>{found.kind}{step?' ở bước '+step.n:''}</strong>
  <div className="finding">{found.title}</div>
  <dl className="finding-facts">
   {source&&<><dt>Testcase <code>{source.ref}</code></dt><dd>{source.quote}</dd></>}
   {lists?<>{lists.missing.length>0&&<><dt>Thiếu</dt><dd>{lists.missing.join(', ')}</dd></>}{lists.extra.length>0&&<><dt>Thừa</dt><dd>{lists.extra.join(', ')}</dd></>}
     {!lists.missing.length&&!lists.extra.length&&<><dt>Khác</dt><dd>Đủ bản ghi nhưng sai thứ tự hoặc số lần.</dd></>}</>
    :<>{found.expected&&<><dt>Mong đợi</dt><dd>{found.expected}</dd></>}{found.actual&&<><dt>Thực tế</dt><dd>{found.actual}</dd></>}</>}
  </dl>
  {found.hint&&<div className="muted">{found.hint}</div>}
  {result.reason!==found.title&&<details><summary>Chi tiết kỹ thuật</summary><pre className="finding-raw">{result.reason}</pre></details>}
 </Alert>;
}
type Rows={file:string;sheets:{sheet:string;cells:{ref:string;text:string}[]}[]};
// The testcase exactly as the file has it, read when the user asks for it.
export function Original({session,caseId}:{session:string;caseId:string}){
 const [open,setOpen]=useState(false);
 const base='/api/sessions/'+encodeURIComponent(session);
 const query=useQuery({queryKey:['testcase',session,caseId],enabled:open,queryFn:async():Promise<Rows>=>{
  const answer=await fetch(base+'/testcase?case='+encodeURIComponent(caseId));
  if(!answer.ok)throw new Error('Không đọc được file testcase.');
  return answer.json();
 }});
 return <div className="original">
  <ButtonBase className="step-log-toggle" aria-expanded={open} onClick={()=>setOpen(!open)}>{open?'Ẩn testcase gốc':'Xem testcase gốc'}</ButtonBase>
  <a href={base+'/source.xlsx'} download={query.data?.file||'testcase.xlsx'}>Tải file Excel</a>
  {open&&query.isError&&<Alert severity="warning">{query.error.message}</Alert>}
  {open&&query.data?.sheets.map(s=><table key={s.sheet} className="original-table"><caption>{s.sheet}</caption><tbody>
   {s.cells.map(cell=><tr key={cell.ref}><th scope="row">{cell.ref}</th><td>{cell.text}</td></tr>)}
  </tbody></table>)}
 </div>;
}
