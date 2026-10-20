import { useEffect, useState } from 'react';
import { api, errorDescription } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, Table } from './ui';

type PreviewState = {versionId:string; loading:boolean; report:Row|null; error:string|null};
export function createRetentionReader(itemId:string, changed:(state:PreviewState)=>void, read:(path:string)=>Promise<Row> = path=>api(path,'GET')) {
  let versionId='', revision=0;
  const publish=(loading:boolean,report:Row|null=null,error:string|null=null)=>changed({versionId,loading,report,error});
  return {
    select(next:string){versionId=next;revision++;publish(false);},
    invalidate(){revision++;},
    async refresh(){
      const current=++revision,selected=versionId;publish(Boolean(selected));
      if(!selected)return;
      try {
        const report=await read('/research-items/'+encodeURIComponent(itemId)+'/versions/'+encodeURIComponent(selected)+'/retention-preview');
        if(current===revision)publish(false,report);
      }catch(error){if(current===revision)publish(false,null,errorDescription(error));}
    }
  };
}
const value=(v:unknown)=>v==null?'UNKNOWN':typeof v==='object'?JSON.stringify(v):String(v);
export function RetentionReport({report}:{report:Row}) {
  return <section aria-label="版本保留预览结果">
    <Table headers={['状态','完整性','生成时间']} rows={[[<Badge value={report.status}/>,value(report.completeness),value(report.generated_at)]]}/>
    <Info warning>本结果仅覆盖局部已登记记录，扫描范围不完整（INCOMPLETE）。未扫描的对象家族不能视作没有引用；PROTECTED、REVIEW_ONLY 或其他状态均不授予删除权限。</Info>
    <Table headers={['检查类别','实际返回内容']} rows={[
      ['保留原因 reasons',value(report.reasons)],['未知项 unknowns',value(report.unknowns)],
      ['适配器未知项 adapter_unknowns',value(report.adapter_unknowns)],['来源范围 source_scope',value(report.source_scope)],
      ['已扫描家族',value(report.scanned_families)],['要求扫描家族',value(report.required_families)],
      ['已登记引用对象',value(report.referencing_objects)]
    ]}/>
    <p>删除授权：始终无。本页面没有删除、归档或清理操作。</p>
    <JsonDetails title="完整只读保留预览" value={report}/>
  </section>;
}
export function RetentionPreview({itemId,versions}:{itemId:string;versions:Row[]}) {
  // Identity changes unmount the previous reader, clearing results before the new object renders.
  return <RetentionPreviewForItem key={JSON.stringify([itemId,versions.map(v=>v.id)])} itemId={itemId} versions={versions}/>;
}
function RetentionPreviewForItem({itemId,versions}:{itemId:string;versions:Row[]}) {
  const [state,setState]=useState<PreviewState>({versionId:'',loading:false,report:null,error:null});
  const [reader]=useState(()=>createRetentionReader(itemId,setState));
  useEffect(()=>()=>reader.invalidate(),[reader]);
  return <Panel title="资料版本保留预览" subtitle="手动读取当前局部引用检查；不轮询、不改变任何保留或删除状态">
    <Info warning>首版只检查 research_version / evidence 已登记记录，其余家族尚未扫描，完整性始终 INCOMPLETE。保留建议不能替代完整清理审查，永无删除授权。</Info>
    <Field label="保留预览资料版本"><select aria-label="保留预览资料版本" value={state.versionId} onChange={e=>reader.select(e.target.value)}><option value="">明确选择资料版本</option>{versions.map(v=><option key={v.id} value={v.id}>{v.version??v.id} · {v.id}</option>)}</select></Field>
    <button type="button" disabled={!state.versionId} onClick={()=>void reader.refresh()}>读取或刷新保留预览</button>
    {state.loading&&<p role="status">正在读取所选版本；旧结果已清空。</p>}
    {state.error&&<div role="alert"><strong>保留预览读取失败，旧结果已清空。</strong><p style={{whiteSpace:'pre-line'}}>{state.error}</p></div>}
    {state.report&&<RetentionReport report={state.report}/>}
  </Panel>;
}
