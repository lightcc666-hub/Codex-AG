import { useState } from 'react';
import { api, ApiError } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, RowLink, Submit, Table, useMutation } from './ui';
import type { Navigate } from './App';

const labels: Record<string,string>={SUCCESS:'元数据已导入',DUPLICATE:'重复身份 · 未新建',MANUAL_MERGE_REQUIRED:'待人工核对',LICENSE_RESTRICTED:'许可受限 · 仅元数据',FAILED:'失败'};
export function LibraryBatch({onImported,navigate}: {onImported: () => void; navigate: Navigate}) {
  const [raw,setRaw]=useState(''),[result,setResult]=useState<Row | null>(null),[pending,setPending]=useState<Row | null>(null),{busy,run}=useMutation();
  const unknownItem=Boolean(result?.items?.some((item: Row)=>item.error?.code==='OUTCOME_UNKNOWN'));
  return <Panel title="批量导入资料元数据" subtitle="JSON 对象数组或 {items:[...]}，最多 100 项；每项独立报告结果">
    <Info warning>这里只登记元数据，不下载原文。重复、相似身份、许可受限与失败分别保留；批次响应成功不表示全部导入成功。</Info>
    <form onSubmit={e=>{e.preventDefault();void run(async()=>{
      let payload=pending;
      if (!payload) {const parsed=JSON.parse(raw);const values=Array.isArray(parsed)?parsed:parsed.items;if(!Array.isArray(values))throw new Error('请提供资料对象数组或包含 items 数组的对象。');payload={items:values};}
      try {const response=await api('/research-items/batch-imports','POST',payload);setPending(null);setResult(response);onImported();return response;}
      catch(error){if(error instanceof ApiError && error.idempotencyKey)setPending(payload);throw error;}
    },'批次结果已返回，请逐项核对导入、限制与失败状态。');}}>
      <fieldset disabled={busy || Boolean(pending) || unknownItem}><legend>授权元数据</legend><Field label="批量资料 JSON 文件"><input type="file" accept=".json,application/json" onChange={e=>{const file=e.target.files?.[0];if(file)void run(async()=>{setRaw(await file.text());},'已读取文件，尚未提交。');}}/></Field><Field label="批量资料 JSON" hint="每项使用 title、kind、source_url、external_id（可选）、abstract（可选）、license；许可未知请如实填写 unknown。"><textarea required rows={6} value={raw} onChange={e=>setRaw(e.target.value)} placeholder={'[{"title":"我的研究笔记","kind":"paper","source_url":"https://example.com/notes","license":"SELF-AUTHORED"}]'}/></Field></fieldset>
      {pending && <Info warning>请求结果尚未确认，输入已锁定。重试只沿用原始请求和幂等键，不会自动换键。</Info>}
      {unknownItem && <Info warning>有条目结果未知；其他条目的结果已保留。请按身份查询资料记录，禁止盲目重做整个批次。</Info>}
      <Submit busy={busy || unknownItem}>{pending?'沿用原请求查询批次结果':'提交元数据批次'}</Submit>
    </form>
    {result && <><div className="detail-meta"><Badge value={result.status==='PARTIAL'?'部分处理 · 请逐项核对':'批次处理结束 · 以逐项结果为准'} tone={result.status==='PARTIAL'?'amber':'neutral'}/></div><Table headers={['序号','处理状态','是否新增元数据','资料','说明']} rows={(result.items || []).map((item: Row)=>[item.index+1,<Badge value={labels[item.status] || item.status} tone={['FAILED','MANUAL_MERGE_REQUIRED','LICENSE_RESTRICTED'].includes(item.status)?'amber':'neutral'}/>,item.imported===true?'是（仅元数据）':item.imported===false?'否':'结果未确认',item.item_id?<RowLink onClick={()=>navigate('library',item.item_id)}>{item.item_id}</RowLink>:'—',item.message || item.error?.message || '待核对'])}/><JsonDetails title="批次分类计数与逐项结果" value={result}/></>}
  </Panel>;
}
