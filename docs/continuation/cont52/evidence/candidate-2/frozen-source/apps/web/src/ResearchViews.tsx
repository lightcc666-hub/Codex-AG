import { useState } from 'react';
import { api, ApiError, items, useResource } from './api';
import type { Row } from './api';
import { Field, Info, JsonDetails, Panel, ResourceState, Submit, Table, useMutation } from './ui';
function addOne(decimal:string){const [whole,fraction='']=decimal.split('.');const scale=10n**BigInt(fraction.length);const value=BigInt(whole)*scale+BigInt(fraction||'0')+scale;return fraction.length?String(value/scale)+'.'+String(value%scale).padStart(fraction.length,'0'):String(value);}
export function AdjustmentSpec({spec}:{spec?:Row}){
 if(!spec)return null;
 return <><Info>用途：因果总收益研究特征（分红再投资）；标签为独立买入持有税前现金留存，不等同手续费后现金账本。覆盖声明可用时间 {spec.coverage_available_at}。</Info><Table headers={['事件','修订 / 替代修订','因子可知时点','股份乘数 / 每旧股现金','来源版本 / 事件哈希']} rows={(spec.factors||[]).map((f:Row)=>[f.action_id,String(f.revision)+' / '+(f.supersedes_revision??'首版'),f.known_at,f.share_multiplier+' / '+f.cash_per_old_share,f.action_version_id+' / '+f.action_sha256])}/><JsonDetails title="完整用途、覆盖与版本引用" value={spec}/></>;
}
export function ResearchSourceReview({value}:{value?:Row}){
 if(!value)return null;
 return <Info warning={!value.new_runs_allowed||value.ever_withdrawn}>公司行为来源当前状态：{value.new_runs_allowed?'允许新研究（不代表来源已外部核验）':'已阻断新研究'}；历史复评状态 {value.reassessment_status}。历史数值保留，不因恢复来源而消除过去撤回记录。<JsonDetails title="公司行为来源审查版本与事件" value={value.sources}/></Info>;
}
export function ResearchViewIdentity({value}:{value?:Row}){
 if(!value)return <Info warning>原始价旧研究路径：未绑定公司行为感知研究视图，不代表已验证复权或公司行为覆盖。</Info>;
 return <><Info>研究视图 {value.id}；方法 {value.method}；原始快照 {value.dataset_id}。视图摘要 {value.content_sha256}。研究变换不改变原始成交/估值价格，不是现金账本收益。</Info><JsonDetails title="冻结研究视图、因子与来源身份" value={value}/></>;
}
export function ResearchViewSelect({label,dataset,value,onChange,disabled=false}:{label:string;dataset:string;value:string;onChange:(value:string)=>void;disabled?:boolean}){
 const versions=useResource('/research-adjustment-versions',5000),selected=items(versions.data).find(v=>v.id===value);
 return <><ResourceState resource={versions}/><Field label={label} hint="明确选择与原始快照匹配的不可变版本；缺失因子不自动补1。"><select disabled={disabled} value={value} onChange={e=>onChange(e.target.value)}><option value="">原始价旧路径（无调整视图）</option>{items(versions.data).filter(v=>v.content?.dataset_id===dataset).map(v=><option key={v.id} value={v.id}>{v.id} · {v.content?.spec?.method} · {v.content_sha256}</option>)}</select></Field>{selected&&<JsonDetails title="所选研究视图的用途与修订" value={selected.content}/>} {selected&&<AdjustmentSpec spec={selected.content?.spec}/>}</>;
}
export function ResearchViews(){
 const sources=useResource('/research-adjustment-sources'),versions=useResource('/research-adjustment-versions'),datasets=useResource('/datasets');
 const [dataset,setDataset]=useState(''),[source,setSource]=useState(''),[text,setText]=useState(''),[pending,setPending]=useState<Row|null>(null),{busy,run}=useMutation();
 const selected=items(sources.data).find(v=>v.id===source);
 function loadExample(){
  if(!selected||selected.source_review?.status!=='ACTIVE'||!selected.content?.synthetic)throw new Error('请选择当前有效的合成来源。');
  const action=selected.content;const factors=(action.actions||[]).map((a:Row)=>{if(!['CASH_DIVIDEND','BONUS','TRANSFER','SPLIT'].includes(a.action_type))throw new Error('示例不猜测未支持的公司行为因子。');return {action_id:a.action_id,revision:1,known_at:a.available_at,action_version_id:selected.id,action_sha256:selected.action_hashes[a.action_id],supersedes_revision:null,share_multiplier:a.action_type==='CASH_DIVIDEND'?'1':a.action_type==='SPLIT'?a.share_ratio:addOne(a.share_ratio),cash_per_old_share:a.action_type==='CASH_DIVIDEND'?a.cash_per_share:'0'};});
  setText(JSON.stringify({id:'explicit-synthetic-research-view',version:1,synthetic:true,method:'CAUSAL_TOTAL_RETURN_V1',coverage_available_at:action.available_at,coverage:action.coverage,action_versions:[{version_id:selected.id,version_sha256:selected.content_sha256}],factors},null,2));
 }
 async function publish(body:Row){try{const result=await api('/research-adjustment-versions','POST',body);setPending(null);versions.refresh();return result;}catch(error){if(error instanceof ApiError&&error.idempotencyKey)setPending(body);throw error;}}
 return <Panel title="公司行为感知研究视图" subtitle="发布用途明确的不可变版本，再显式绑定训练与推理"><Info warning>原始价用于成交和账本；研究变换与标签使用各自冻结公式。公司行为来自已发表来源及其规范哈希；合成/导入声明不等于外部来源认证。未知来源或缺因子由后端阻断。</Info><ResourceState resource={sources}/><ResourceState resource={datasets}/><form onSubmit={e=>{e.preventDefault();void run(()=>publish({...JSON.parse(text),dataset_id:dataset}),'研究视图已发布，尚未自动用于任何实验。');}}><Field label="研究视图原始数据快照"><select required disabled={busy||Boolean(pending)} value={dataset} onChange={e=>setDataset(e.target.value)}><option value="">明确选择原始快照</option>{items(datasets.data).map(v=><option key={v.id} value={v.id}>{v.name} · {v.id}</option>)}</select></Field><Field label="研究视图公司行为来源参考"><select value={source} onChange={e=>setSource(e.target.value)}><option value="">选择来源以核对规范事件哈希</option>{items(sources.data).map(v=><option key={v.id} value={v.id}>{v.id} · {v.source_review?.status} · 审查版本 {v.source_review?.version}</option>)}</select></Field>{selected&&<JsonDetails title="来源原件、规范事件哈希与审查状态" value={selected}/>}<button type="button" className="button secondary" disabled={!selected||busy||Boolean(pending)} onClick={()=>void run(async()=>loadExample(),'已加载显式合成来源的首修订示例，请核对后发布。')}>从所选合成来源加载首版因子示例</button><Field label="研究视图 JSON 文件"><input type="file" accept="application/json,.json" disabled={busy||Boolean(pending)} onChange={async e=>{const file=e.target.files?.[0];if(file)setText(await file.text());}}/></Field><Field label="研究视图 JSON 契约" hint="初始为空；使用登记来源、明确用途、修订与可用时间，不猜事件哈希。"><textarea required rows={8} disabled={busy||Boolean(pending)} value={text} onChange={e=>setText(e.target.value)}/></Field><Submit busy={busy||Boolean(pending)}>发布研究视图版本</Submit></form>{pending&&<Info warning>发布结果未知，保留原请求。<button disabled={busy} onClick={()=>void run(()=>publish(pending),'原研究视图请求已确认。')}>按原研究视图请求重试</button></Info>}<ResourceState resource={versions}/><Table headers={['版本','原始快照','变换方法','摘要']} rows={items(versions.data).map(v=>[v.id,v.content?.dataset_id,v.content?.spec?.method,v.content_sha256])}/></Panel>;
}
