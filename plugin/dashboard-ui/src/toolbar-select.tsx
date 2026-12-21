import { InputBase, MenuItem, Select } from '@mui/material';
import type { SvgIconComponent } from '@mui/icons-material';
import KeyboardArrowDownRounded from '@mui/icons-material/KeyboardArrowDownRounded';
import CheckRounded from '@mui/icons-material/CheckRounded';

type Choice = { value:string; label:string; icon:SvgIconComponent };

export function ToolbarSelect({label,value,choices,onChange,className}:{
 label:string;value:string;choices:Choice[];onChange:(value:string)=>void;className:string;
}){
 return <Select<string>
  className={'toolbar-select '+className}
  inputProps={{'aria-label':label}}
  value={value}
  displayEmpty
  onChange={event=>onChange(event.target.value)}
  input={<InputBase/>}
  IconComponent={KeyboardArrowDownRounded}
  renderValue={selected=>{
   const choice=choices.find(item=>item.value===selected);
   if(!choice)return label;
   const Icon=choice.icon;
   return <span className="toolbar-select-value"><Icon aria-hidden="true"/><span>{choice.label}</span></span>;
  }}
  MenuProps={{
   anchorOrigin:{vertical:'bottom',horizontal:'left'},
   transformOrigin:{vertical:'top',horizontal:'left'},
   transitionDuration:{enter:150,exit:0},
   slotProps:{paper:{className:'toolbar-menu',elevation:3}},
  }}
 >
  {choices.map(({value:choice,label:display,icon:Icon})=>
   <MenuItem key={choice} value={choice} className="toolbar-menu-option">
    <Icon className="toolbar-menu-icon" aria-hidden="true"/>
    <span>{display}</span>
    {value===choice&&<CheckRounded className="toolbar-menu-check" aria-hidden="true"/>}
   </MenuItem>)}
 </Select>;
}
