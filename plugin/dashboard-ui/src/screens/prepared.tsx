import { Alert } from '@mui/material';
import type { Prepared, PreparedItem } from '../model';
import { State } from '../ui';

const text=(value:unknown)=>typeof value==='object'?JSON.stringify(value):String(value);
const amount=(item:PreparedItem)=>item.count===null?'':item.count.toLocaleString('vi-VN')+' ';
const title=(item:PreparedItem)=>({none:'Ẩn '+amount(item)+'bản ghi thừa · ',change:'Sửa rồi trả lại · ',records:'Cần '+amount(item),fill:'Tạo cho đầy trang '+amount(item)})[item.kind]+item.model;

const checkText=(note:string)=>({changed:'Dữ liệu đã đổi trong lúc case chạy, kết quả không dùng được.','changed by the case':'Dữ liệu đã đổi, do chính thao tác của case.'})[note]??'Không so lại được dữ liệu sau khi chạy: '+note;

// The test data of a case: what was made, what Odoo stored when it was read back, and whether it is gone again.
export function PreparedData({log}:{log:Prepared}){
 return <details className="prepared">
  <summary><span className="chevron"/><strong>Dữ liệu chuẩn bị</strong>{log.status==='LOADED'?<State kind="ok">Đã nạp</State>:<State kind="block">Không nạp được</State>}</summary>
  {log.changed_after_fail&&<Alert severity="error" sx={{mt:1}}>Dữ liệu test đã bị sửa sau khi case FAIL ({log.changed_after_fail}). Cần xem lại vì sao sửa.</Alert>}
  {Object.entries(log.assumed??{}).map(([name,why])=><Alert key={name} severity="info" sx={{mt:1}}>AI tự điền {name}: {why}</Alert>)}
  {log.reason&&<Alert severity="warning" sx={{mt:1}}>{log.reason}</Alert>}
  {log.at&&<p className="muted">Nạp lúc {log.at}. {log.back?'Thu hồi lúc '+log.back+'.':'Chưa thu hồi.'}</p>}
  {log.checked&&(log.checked.note==='same'?<p className="muted">Sau khi case chạy, dữ liệu vẫn đúng như lúc nạp.</p>
   :<Alert severity={log.checked.note==='changed by the case'?'info':'warning'} sx={{mt:1}}>{checkText(log.checked.note)}{log.checked.changes.map(change=><div key={change}>{change}</div>)}</Alert>)}
  {log.left.length>0&&<Alert severity="warning" sx={{mt:1}}>Chưa thu hồi được: {log.left.join(', ')}</Alert>}
  {log.items.map((item,i)=><div className="prepared-item" key={i}><strong>{title(item)}</strong>
   {item.stored.length>0?<ul>{item.stored.map(record=><li key={record.id}>#{record.id} {record.name}
     <div className="muted">{Object.entries(record.values).map(([name,value])=>name+': '+(record.before?text(record.before[name])+' → ':'')+text(value)).join(' · ')}</div></li>)}</ul>
    :<div className="muted">{item.asked.map(text).join(' · ')}</div>}
   {item.kind==='records'&&item.count!==null&&item.reused!==undefined&&<div className="muted">Dùng lại {item.reused} bản ghi có sẵn, tạo mới {item.count-item.reused}</div>}
   {typeof item.seen==='number'&&item.count!==null&&item.seen<item.count&&<div className="muted">Tài khoản đang test thấy {item.seen} trong số này</div>}
   {item.count!==null&&item.count>item.stored.length&&item.stored.length>0&&<div className="muted">Hiện {item.stored.length} bản ghi đầu</div>}
  </div>)}
 </details>;
}
