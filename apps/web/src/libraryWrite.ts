import { useEffect, useRef, useState } from 'react';
import { api, ApiError, TOKEN_KEY } from './api';
import type { Row } from './api';
import { useMutation } from './ui';

export type LibraryCommand = {kind:string;path:string;body:Row;context?:string};
type BoundCommand = LibraryCommand & {identity:string;scope:string};

/** Writes only. Reading history never clears or transfers an unknown command. */
export function useLibraryWrite(scope:string,isCurrent:(command:LibraryCommand)=>boolean,onSaved:(command:LibraryCommand,value:Row)=>void){
 const [pending,setPending]=useState<BoundCommand|null>(null),held=useRef<BoundCommand|null>(null),alive=useRef(true);
 const current=useRef({scope,isCurrent,onSaved});current.current={scope,isCurrent,onSaved};
 const {busy,run}=useMutation();
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 async function write(command:BoundCommand){
  if(!alive.current||command.scope!==current.current.scope||!command.identity||command.identity!==(sessionStorage.getItem(TOKEN_KEY)||''))throw new Error('资料写入身份或对象已变化；请恢复原资料与原发起身份，未发送新请求。');
  if(held.current&&held.current!==command)throw new Error('另有资料写入结果未确认，请先查询并核对原请求。');
  if(!current.current.isCurrent(command))throw new Error('请回到原检索页或原复核对象后确认原请求；只读查看不会改变待确认写入。');
  try{
   const value=await api(command.path,'POST',command.body,{preservePendingWrite:true});
   held.current=null;if(alive.current)setPending(null);
   if(!alive.current||command.scope!==current.current.scope||command.identity!==(sessionStorage.getItem(TOKEN_KEY)||'')||!current.current.isCurrent(command))throw new Error('原请求已返回；当前身份或查看对象已变化，请查询原记录，不将原结果带入当前草稿。');
   current.current.onSaved(command,value);return value;
  }catch(error){
   if(error instanceof ApiError&&error.idempotencyKey){held.current=command;if(alive.current)setPending(command);}
   else if(error instanceof ApiError&&error.code!=='ORIGINAL_WRITE_REQUIRED'){held.current=null;if(alive.current)setPending(null);}
   throw error;
  }
 }
 const send=(command:LibraryCommand)=>{const bound={...command,body:JSON.parse(JSON.stringify(command.body)),scope,identity:sessionStorage.getItem(TOKEN_KEY)||''};void run(()=>write(bound),'资料写入已由服务端返回，请核对原记录；未改变交易权限。');};
 const retry=()=>void run(()=>{if(!held.current)throw new Error('没有可重试的原请求，请查询记录后明确提交。');return write(held.current);},'原资料请求已确认，请核对保存结果。');
 return {busy,locked:busy||Boolean(pending),pending,send,retry};
}
