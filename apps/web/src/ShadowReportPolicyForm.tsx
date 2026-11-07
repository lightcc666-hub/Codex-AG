import {useEffect,useRef,useState} from 'react';
import {ApiError,errorDescription,hasPendingWrite,TOKEN_KEY} from './api';
import type {Row} from './api';
import {Field,Info,JsonDetails,Submit} from './ui';

const periods=[['DAILY','日报'],['WEEKLY','周报'],['MONTHLY','月报']] as const;
type Draft={enabled:string[];cutoff:string;benchmark:string};
export function buildShadowReportPolicy({enabled,cutoff,benchmark}:Draft):Row {
 if(enabled.some(p=>!periods.some(([id])=>id===p))||new Set(enabled).size!==enabled.length)throw Error('请选择不重复的日、周或月报告周期。');
 if(!/^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(cutoff))throw Error('请填写上海时区的有效截止时间（时:分，可含秒）。');
 if(benchmark.trim().length>200)throw Error('基准标识最多200个字符；未知时可留空。');
 return {enabled_periods:[...enabled].sort(),timezone:'Asia/Shanghai',week_boundary:'MONDAY',month_boundary:'CALENDAR_MONTH',valuation_cutoff:cutoff.length===5?cutoff+':00':cutoff,benchmark_id:benchmark.trim()||null,fee_basis:'AFTER_COST',cashflow_method:'SEGMENTED_TWR',delivery_scope:'IN_APP'};
}
export function parseShadowReportPolicy(value:string):Row {
 let body;try{body=JSON.parse(value);}catch{throw Error('报告政策须为有效 JSON 对象，请检查引号、逗号和括号；未发送请求。');}
 if(!body||typeof body!=='object'||Array.isArray(body))throw Error('报告政策须为 JSON 对象，不能是空值、列表或文字；未发送请求。');
 return body;
}
type Props={json:string;onJsonChange:(value:string)=>void;disabled:boolean;onPublish:(body:Row)=>Promise<Row>;onActiveChange:(active:boolean)=>void};
export function ShadowReportPolicyForm({json,onJsonChange,disabled,onPublish,onActiveChange}:Props){
 const [mode,setMode]=useState('FORM'),[enabled,setEnabled]=useState<string[]>([]),[cutoff,setCutoff]=useState(''),[benchmark,setBenchmark]=useState('');
 const [preview,setPreview]=useState<{body:Row;signature:string}|null>(null),[message,setMessage]=useState(''),[busy,setBusy]=useState(false),[saved,setSaved]=useState('');
 const lock=useRef(false),epoch=useRef(0),identity=useRef('');
 useEffect(()=>()=>{epoch.current++;},[]);
 const signature=JSON.stringify({mode,enabled,cutoff,benchmark,json}),locked=disabled||busy;
 function changed(){setPreview(null);setMessage('');setSaved('');identity.current='';}
 function inspect(){
  if(locked||lock.current)return;
  changed();
  try{const body=mode==='FORM'?buildShadowReportPolicy({enabled,cutoff,benchmark}):parseShadowReportPolicy(json);identity.current=sessionStorage.getItem(TOKEN_KEY)||'';setPreview({body,signature});}
  catch(error){setMessage(errorDescription(error));}
 }
 async function publish(){
  if(locked||lock.current)return;
  if(!preview||preview.signature!==signature){setMessage('请先预览当前报告设置，修改后须重新预览。');return;}
  const originalIdentity=identity.current,turn=epoch.current,body=preview.body;
  if(!originalIdentity||originalIdentity!==(sessionStorage.getItem(TOKEN_KEY)||'')){changed();setMessage('连接身份已变化，请重新预览；未发送请求。');return;}
  lock.current=true;setBusy(true);onActiveChange(true);setMessage('');
  try{
   if(await hasPendingWrite('/report-policies'))throw new ApiError('存在未确认的报告政策请求。请先核对已发布列表和原请求，不要更换正文或身份另发。',409,'REQUEST_OUTCOME_UNKNOWN');
   if(turn!==epoch.current)return;
   if(originalIdentity!==(sessionStorage.getItem(TOKEN_KEY)||''))throw Error('连接身份已变化，未发送请求；请重新预览。');
   const value=await onPublish(body);
   if(turn!==epoch.current)return;
   setSaved(value.id);setMessage('报告政策已发布：'+value.id+'。尚未绑定策略，也未生成报告；请在冻结策略时明确选择该版本。');
  }catch(error){if(turn===epoch.current)setMessage(errorDescription(error));}
  finally{if(turn===epoch.current){setBusy(false);setPreview(null);identity.current='';}lock.current=false;onActiveChange(false);}
 }
 return <form aria-label="影子报告政策表单" onSubmit={e=>{e.preventDefault();void publish();}}>
 <Field label="报告政策输入方式"><select aria-label="报告政策输入方式" disabled={locked} value={mode} onChange={e=>{changed();setMode(e.target.value);}}><option value="FORM">中文表单</option><option value="JSON">高级 JSON（保留原方式）</option></select></Field>
 {mode==='FORM'?<fieldset disabled={locked}><legend>明确选择报告设置</legend>
 {periods.map(([id,label])=><label key={id}><input aria-label={'启用影子'+label} type="checkbox" checked={enabled.includes(id)} onChange={e=>{changed();setEnabled(e.target.checked?[...enabled,id]:enabled.filter(p=>p!==id));}}/>{label}</label>)}
 <Field label="影子报告截止时间（上海）" hint="须明确填写；没有秒时按00秒。它是报告区间的估值截止，不是行情接收时点。"><input aria-label="影子报告截止时间（上海）" type="time" step="1" value={cutoff} onChange={e=>{changed();setCutoff(e.target.value);}}/></Field>
 <Field label="影子报告基准标识（可空）" hint="只记录标识，不获取或认证基准数据；未知可留空，不代表已计算超额收益。"><input aria-label="影子报告基准标识（可空）" maxLength={200} value={benchmark} onChange={e=>{changed();setBenchmark(e.target.value);}}/></Field>
 <Info>上海时区；周一为周界、自然月为月界；成本后收益、分段时间加权收益，仅在应用内查看，不发送外部消息。</Info>
 {!enabled.length&&<Info warning>未选择周期：发布后该政策关闭新报告，已有报告保留。要查看日报，请明确勾选“日报”。</Info>}
 </fieldset>:<Field label="影子报告政策 JSON" hint="沿用严格后端契约；不接受研究报告的 benchmark_mode、cost_policy 或税费前口径。"><textarea aria-label="影子报告政策 JSON" rows={6} disabled={locked} value={json} onChange={e=>{changed();onJsonChange(e.target.value);}}/></Field>}
 <Info warning>报告设置不授予数据许可、不产生模拟成交或真实观察日；真实行情与实盘保持关闭。发布新版本不改变已绑定策略或旧报告。</Info>
 <button type="button" disabled={locked} onClick={inspect}>预览影子报告设置</button>
 {preview&&preview.signature===signature&&<><JsonDetails title="待发布的影子报告设置" value={preview.body}/>{Array.isArray(preview.body.enabled_periods)&&!preview.body.enabled_periods.length&&<Info warning>本次确认将发布一个关闭所有新报告周期的政策。</Info>}<button type="button" disabled={locked} onClick={()=>{changed();}}>取消发布，保留草稿</button><Submit busy={locked}>确认发布影子报告政策</Submit></>}
 {message&&<div role={saved?'status':'alert'}>{message}</div>}
 </form>;
}
