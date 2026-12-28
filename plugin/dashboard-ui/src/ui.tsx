import { useEffect, useState, type KeyboardEvent, type ReactNode } from 'react';
import type { SvgIconComponent } from '@mui/icons-material';
import {
 Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, type ButtonProps,
 createTheme,
} from '@mui/material';
import CheckCircleRounded from '@mui/icons-material/CheckCircleRounded';
import CancelRounded from '@mui/icons-material/CancelRounded';
import BlockRounded from '@mui/icons-material/BlockRounded';
import ScheduleRounded from '@mui/icons-material/ScheduleRounded';
import TimelapseRounded from '@mui/icons-material/TimelapseRounded';
import PauseRounded from '@mui/icons-material/PauseRounded';
import HelpRounded from '@mui/icons-material/HelpRounded';
import ChevronLeftRounded from '@mui/icons-material/ChevronLeftRounded';
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded';
import FirstPageRounded from '@mui/icons-material/FirstPageRounded';
import LastPageRounded from '@mui/icons-material/LastPageRounded';
import OpenInFullRounded from '@mui/icons-material/OpenInFullRounded';
import FullscreenExitRounded from '@mui/icons-material/FullscreenExitRounded';
import FiberManualRecordRounded from '@mui/icons-material/FiberManualRecordRounded';
import ImageOutlined from '@mui/icons-material/ImageOutlined';
import { labels, type Status } from './model';

export const symbols:Record<Status,SvgIconComponent>={
 ok:CheckCircleRounded,fail:CancelRounded,block:BlockRounded,idle:ScheduleRounded,
 live:TimelapseRounded,pause:PauseRounded,info:HelpRounded,review:HelpRounded,
};
export function theme(dark:boolean){
 const primary=dark?'#d0bcff':'#6750a4';
 return createTheme({
  typography:{fontFamily:'OqaRoboto, Roboto, Arial, sans-serif',body1:{fontSize:'0.875rem',lineHeight:1.5},button:{fontWeight:700,textTransform:'none',fontSize:'0.875rem'}},
  palette:{mode:dark?'dark':'light',primary:{main:primary,contrastText:dark?'#381e72':'#fff'},
   secondary:{main:dark?'#ccc2dc':'#625b71'},background:{default:dark?'#141218':'#fffbfe',paper:dark?'#211f27':'#f7f2fa'}},
  shape:{borderRadius:16},
  components:{
   MuiButton:{defaultProps:{disableElevation:true},styleOverrides:{root:{borderRadius:999,minHeight:40,paddingInline:16}}},
   MuiButtonBase:{styleOverrides:{root:{'&.Mui-focusVisible':{outline:'2px solid var(--primary)',outlineOffset:2}}}},
   MuiChip:{styleOverrides:{root:{fontWeight:700}}},
   MuiDialog:{styleOverrides:{paper:{borderRadius:24,backgroundImage:'none'}}},
   MuiFilledInput:{defaultProps:{disableUnderline:true},styleOverrides:{root:{borderRadius:12,backgroundColor:'var(--paper)'}}},
  },
 });
}
export function Control({tone='text',children,sx,...props}:ButtonProps&{tone?:'text'|'filled'|'tonal'|'neutral'}){
 const tonal=tone==='tonal'||tone==='neutral';
 return <Button variant={tone==='filled'?'contained':'text'} {...props}
  sx={[...(tonal?[{color:tone==='neutral'?'var(--hero-on)':'var(--on-primary-container)',
   bgcolor:tone==='neutral'?'var(--paper)':'var(--active)',
   '&:hover':{bgcolor:tone==='neutral'?'color-mix(in srgb,var(--paper),var(--primary) 12%)':'var(--highest)'}}]:[]),
   ...(Array.isArray(sx)?sx:sx?[sx]:[])]}>{children}</Button>;
}
export function Disc({kind}:{kind:Status}){
 const Icon=symbols[kind];
 return <span className={'status-disc '+kind}><Icon className="mi" aria-hidden="true"/></span>;
}
export function State({kind,children}:{kind:Status;children?:ReactNode}){
 const Icon=symbols[kind];
 return <span className={'state-chip '+kind}><Icon className="mi" aria-hidden="true"/>{children??labels[kind]}</span>;
}
export function FilterChips<K extends string>({options,value,onChange}:{options:readonly (readonly [K,string])[];value:K;onChange:(key:K)=>void}){
 return <div className="filters">{options.map(([key,label])=><Chip key={key} label={label} clickable aria-pressed={value===key} color={value===key?'primary':'default'} onClick={()=>onChange(key)}/>)}</div>;
}
export function NumberTile({kind,label,value}:{kind:Status;label?:string;value:number}){
 return <div className="tile"><Disc kind={kind}/><span>{label??labels[kind]}</span><b>{value}</b></div>;
}
// One evidence picture. `live` marks the current screenshot of the browser of a running case; the others are files saved by the run.
export type Shot={src:string;label:string;step?:number;live?:boolean;about?:string;actual?:string};
export type Photo={title:string;items:Shot[];index:number};

// A picture that reloads itself once a second while it is the live one.
export function ShotImage({shot,className,alt}:{shot:Shot;className?:string;alt:string}){
 const [tick,setTick]=useState(0);
 useEffect(()=>{
  if(!shot.live)return;
  const timer=window.setInterval(()=>setTick(t=>t+1),1000);
  return ()=>window.clearInterval(timer);
 },[shot.live]);
 return <img className={className} loading={shot.live?'eager':'lazy'} src={shot.live?shot.src+'&t='+tick:shot.src} alt={alt}/>;
}
// What the step of a picture does or checks, and what the screen showed.
function ShotAbout({shot}:{shot:Shot}){
 return shot.about?<div className="shot-about"><strong>{shot.about}</strong>{shot.actual&&<small>Thực tế: {shot.actual}</small>}</div>:null;
}
export function Evidence({title,items,index,live=false,onIndex,onOpen}:{
 title:string;items:Shot[];index:number;live?:boolean;onIndex:(value:number)=>void;onOpen:(index:number)=>void;
}){
 const at=Math.min(index,items.length-1);
 const shot=items[at];
 const latest=at===items.length-1;
 return <section className="run-evidence" aria-label="Bằng chứng kiểm thử">
  <div className="evidence-heading"><h3><ImageOutlined className="mi"/>Bằng chứng</h3>
   {live?<span className="evidence-live"><FiberManualRecordRounded/>Trực tiếp</span>:<small>{items.length} ảnh</small>}</div>
  {shot?<>
   <button type="button" className="evidence-shot" onClick={()=>onOpen(at)} aria-label={'Phóng to ảnh '+shot.label+' của '+title}>
    <ShotImage className="evidence-img" shot={shot} alt={shot.label+' · '+title}/>
    <span className="evidence-full"><OpenInFullRounded className="mi"/></span>
   </button>
   <ShotAbout shot={shot}/>
   <div className="evidence-meta"><span aria-live={live?'polite':'off'}><code>{shot.label}</code><small>{latest?'Mới nhất':'Ảnh trước'} · {at+1}/{items.length}</small></span><div className="cluster">
    <IconButton size="small" aria-label="Về ảnh đầu tiên" title="Ảnh đầu tiên" disabled={at===0} onClick={()=>onIndex(0)}><FirstPageRounded fontSize="small"/></IconButton>
    <IconButton size="small" aria-label="Ảnh bằng chứng trước" disabled={at===0} onClick={()=>onIndex(at-1)}><ChevronLeftRounded fontSize="small"/></IconButton>
    <IconButton size="small" aria-label="Ảnh bằng chứng sau" disabled={latest} onClick={()=>onIndex(at+1)}><ChevronRightRounded fontSize="small"/></IconButton>
    <IconButton size="small" aria-label="Về ảnh mới nhất" title="Ảnh mới nhất" disabled={latest} onClick={()=>onIndex(items.length-1)}><LastPageRounded fontSize="small"/></IconButton>
   </div></div>
  </>:<div className="evidence-null">{live?'Đang chờ ảnh đầu tiên của case.':'Chưa có ảnh cho case này.'}</div>}
 </section>;
}
// Full screen: the dialog fills the window and the browser itself goes full screen, so a picture can be read at its real size.
export function Gallery({photo,onChange,onClose}:{photo:Photo|null;onChange:(photo:Photo)=>void;onClose:()=>void}){
 const open=Boolean(photo);
 useEffect(()=>{
  if(open&&!document.fullscreenElement)document.documentElement.requestFullscreen?.().catch(()=>undefined);
  if(!open&&document.fullscreenElement)document.exitFullscreen?.().catch(()=>undefined);
 },[open]);
 useEffect(()=>{
  const left=()=>{if(!document.fullscreenElement)onClose()};
  document.addEventListener('fullscreenchange',left);
  return ()=>document.removeEventListener('fullscreenchange',left);
 },[onClose]);
 const move=(delta:number)=>{
  if(photo)onChange({...photo,index:(photo.index+delta+photo.items.length)%photo.items.length});
 };
 const jump=(index:number)=>{if(photo)onChange({...photo,index})};
 const shot=photo?.items[photo.index];
 return <Dialog open={open} onClose={onClose} fullScreen aria-labelledby="gallery-title"
  slotProps={{paper:{className:'gallery-paper',onKeyDown:(event:KeyboardEvent<HTMLElement>)=>{
   if(event.key==='ArrowLeft'||event.key==='ArrowRight'){event.preventDefault();move(event.key==='ArrowLeft'?-1:1)}
   if(photo&&(event.key==='Home'||event.key==='End')){event.preventDefault();jump(event.key==='Home'?0:photo.items.length-1)}
  }}}}>
  {photo&&shot&&<>
   <DialogTitle id="gallery-title" sx={{display:'flex',justifyContent:'space-between',alignItems:'center',gap:1}}>
    <span>{photo.title}</span><IconButton onClick={onClose} aria-label="Đóng toàn màn hình"><FullscreenExitRounded/></IconButton>
   </DialogTitle>
   <DialogContent className="gallery-content"><ShotImage className="gallery-img" shot={shot} alt={shot.label}/></DialogContent>
   <DialogActions sx={{justifyContent:'space-between',px:3,pb:2}}>
    <div className="cluster"><IconButton onClick={()=>jump(0)} disabled={photo.index===0} aria-label="Ảnh đầu tiên" title="Ảnh đầu tiên (Home)"><FirstPageRounded/></IconButton>
     <IconButton onClick={()=>move(-1)} disabled={photo.items.length<2} aria-label="Ảnh trước"><ChevronLeftRounded/></IconButton></div>
    <div className="gallery-about"><ShotAbout shot={shot}/><code>{shot.label} · {photo.index+1}/{photo.items.length}</code></div>
    <div className="cluster"><IconButton onClick={()=>move(1)} disabled={photo.items.length<2} aria-label="Ảnh sau"><ChevronRightRounded/></IconButton>
     <IconButton onClick={()=>jump(photo.items.length-1)} disabled={photo.index===photo.items.length-1} aria-label="Ảnh cuối cùng" title="Ảnh cuối cùng (End)"><LastPageRounded/></IconButton></div>
   </DialogActions>
  </>}
 </Dialog>;
}
// The CLI command that does the same as this screen. `text` says what it is for.
export function Next({text,command,onCopy}:{text:string;command:string;onCopy:(command:string)=>void}){
 return <footer className="next"><small>{text}</small><code>{command}</code><Control size="small" onClick={()=>onCopy(command)}>Sao chép</Control></footer>;
}
