import {useState} from 'react';
import {api,ApiError,errorDescription,TOKEN_KEY} from './api';
import type {Row} from './api';
import {Field,Info,JsonDetails,Panel} from './ui';
import {checkedSampleRequest} from './checkedSample';
import type {SampleSelection} from './checkedSample';

export function CheckedSampleResult({value}:{value:Row}){
 return <section aria-label="合成样本导入结果"><h3>合成研究快照已发布</h3><p>快照：{value.dataset_id}</p><p>原件：{value.raw_file_id}；参考版本：{value.reference_version_id}</p><Info>这只完成样本导入，尚未创建模拟账户或执行交易日。请先训练历史时段模型，再明确选择账户、规则与日程。真实观察仍关闭，真实有效日不增加。</Info><div className="button-row"><a className="button secondary" href={'#data?id='+encodeURIComponent(value.dataset_id)}>查看快照与质量结果</a><a className="button secondary" href={'#research?dataset='+encodeURIComponent(value.dataset_id)}>前往模型研究</a><a className="button primary" href={'#shadow-daily?id='+encodeURIComponent(value.dataset_id)}>带入快照，配置模拟运行</a></div><JsonDetails title="导入回执与证据摘要" value={value}/></section>;
}
export function CheckedSampleImport({onPublished}:{onPublished:()=>void}){
 const [files,setFiles]=useState<Partial<SampleSelection>>({}),[name,setName]=useState(''),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[pending,setPending]=useState<{body:Row;identity:string}|null>(null),[error,setError]=useState(''),[result,setResult]=useState<Row|null>(null);
 const locked=busy||Boolean(pending);
 const changed=()=>{setConfirmed(false);setResult(null);setError('');};
 async function send(body:Row,identity:string){
  if(sessionStorage.getItem(TOKEN_KEY)!==identity)throw new Error('当前身份与原请求不一致，已停止重试。请恢复原发起身份后确认结果；不要换身份重建请求。');
  try{const value=await api('/data/checked-sample-imports','POST',body);setPending(null);setResult(value);onPublished();}
  catch(e){if(e instanceof ApiError&&e.idempotencyKey)setPending({body,identity});else setPending(null);throw e;}
 }
 async function submit(){setBusy(true);setError('');try{const identity=pending?.identity??sessionStorage.getItem(TOKEN_KEY)??'';const body=pending?.body||await checkedSampleRequest(name,files as SampleSelection,confirmed);await send(body,identity);}catch(e){setError(errorDescription(e));}finally{setBusy(false);}}
 return <Panel title="检查并导入合成研究样本" subtitle="选择原文件 → 明确研究声明 → 获取快照 → 配置模拟运行">
  <Info>仅用于你有权用于研究的自有合成数据。真实供应商样本请继续使用离线检查；检查通过不等于取得数据许可。此入口不会开启真实行情、真实观察或实盘。</Info>
  <form onSubmit={e=>{e.preventDefault();void submit();}}><fieldset disabled={locked}><Field label="合成快照名称"><input aria-label="合成快照名称" required maxLength={120} value={name} onChange={e=>{changed();setName(e.target.value);}}/></Field>
  {([['sample','行情样本（CSV / JSON，最多5 MiB）','.csv,.json'],['reference','参考日历（JSON，最多4 MiB）','.json'],['license','许可说明原件（最多1 MiB）',''],['declaration','样本声明（JSON，最多64 KiB）','.json']] as const).map(([key,label,accept])=><Field key={key} label={label}><input type="file" aria-label={label} required accept={accept} onChange={e=>{const file=e.target.files?.[0];changed();setFiles(v=>({...v,[key]:file}));}}/></Field>)}
  <p>声明须包含来源、合成标记、单位、有效期及三份原件摘要。文件与声明必须匹配；编码后的总请求不超过10 MiB。</p>
  <label><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>我确认这些是自有合成数据，并明确允许本次研究使用；不是仅有离线检查许可，也不代表供应商授权。</label>
  <p><button className="button primary" type="submit" disabled={!confirmed||!name.trim()||!files.sample||!files.reference||!files.license||!files.declaration}>检查并发布合成快照</button></p></fieldset></form>
  {busy&&<p role="status">正在检查文件并确认导入结果…</p>}{error&&<div role="alert" style={{whiteSpace:'pre-wrap'}}>{error}</div>}
  {pending&&<><Info warning>写入结果未确认，文件和声明已锁定。先核对数据中心；如需重试，只提交原请求。请勿刷新或离开页面后重新填写以绕过未确认状态。</Info><button disabled={busy} onClick={()=>void submit()}>沿用原请求确认导入结果</button></>}
  {result&&<CheckedSampleResult value={result}/>}
 </Panel>;
}
