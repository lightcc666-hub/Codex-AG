import {ShadowProtocolGuide} from './ShadowProtocolGuide';
import {useEffect,useRef,useState} from 'react';
import {api,ApiError,errorDescription,hasPendingWrite,items,TOKEN_KEY} from './api';
import type {Row} from './api';
import {Field,Info,ResourceState,Submit} from './ui';

export const sessionCreationNotice='持续监督计算仅用于新建 Linux 受管合成历史补跑。创建成功不授予重试资格：只有特定已核验计算失败、原监督者持续存活且证据完整时，owner 才能预览并批准一次原输入重试。未知结果、旧任务、监督者退出及重启后继续阻断；不自动重派，不代表数据许可，真实观察日增量为 0，实盘关闭。';
const reasons:Record<string,string>={PLATFORM_NOT_VALIDATED:'当前平台未通过工作台验证',OWNERSHIP_UNVERIFIED:'无法确认当前受管所有权',MANAGED_WRITER_REQUIRED:'请通过现有受管启动器进入新的合成研究目录',OWNER_REQUIRED:'当前身份不是 owner，不能创建影子策略'};
export function canSelectSession(c:Row|undefined,account:Row|undefined):boolean {
 return Boolean(c?.schema_version==='shadow-compute-options-v1'&&c.platform_supported===true&&c.managed_writer===true&&c.owner_authorized===true
  &&c.session_synthetic_selectable===true&&Array.isArray(c.blocked_reasons)&&c.blocked_reasons.length===0
  &&c.required_account_mode==='BACKFILL'&&c.synthetic_only===true&&c.retry_eligibility_granted===false&&c.real_forward_days_increment===0&&c.live_enabled===false
  &&account?.id&&account.content?.mode==='BACKFILL'&&account.content.synthetic===true&&account.content.real_forward_verified===false&&account.content.live_enabled===false);
}
function objectInput(value:string,label:string):Row {
 let parsed;try{parsed=JSON.parse(value);}catch{throw Error(label+'须为有效 JSON 对象，请检查引号、逗号和括号；未发送创建请求。');}
 if(!parsed||typeof parsed!=='object'||Array.isArray(parsed))throw Error(label+'须为 JSON 对象，不能是列表、空值或文字；未发送创建请求。');
 return parsed;
}
type Resource={data:Row|null;loading:boolean;error:ApiError|null;refresh:()=>void};
type Props={account:Row|undefined;fields:ReadonlyArray<readonly[string,string,Resource]>;capabilities:Resource;frozen:boolean;onCreate:(body:Row)=>Promise<Row>;onActiveChange:(active:boolean)=>void};
export function ShadowStrategyForm({account,fields,capabilities,frozen,onCreate,onActiveChange}:Props){
 const [name,setName]=useState(''),[versions,setVersions]=useState<Row>({}),[daily,setDaily]=useState(''),[schedule,setSchedule]=useState(''),[exit,setExit]=useState('');
 const [computeMode,setComputeMode]=useState('IN_PROCESS'),[consent,setConsent]=useState(false),[message,setMessage]=useState(''),[busy,setBusy]=useState(false),[created,setCreated]=useState(false),[protocolEditing,setProtocolEditing]=useState(false);
 const lock=useRef(false),consentIdentity=useRef(''),epoch=useRef(0),protocolBusy=useRef(false);
 useEffect(()=>()=>{epoch.current++;},[]);
 const session=computeMode==='SESSION_SYNTHETIC',allowed=!capabilities.loading&&!capabilities.error&&canSelectSession(capabilities.data??undefined,account),disabled=frozen||busy||created;
 function changed(){setConsent(false);consentIdentity.current='';setMessage('');}
 async function submit(){
  if(disabled||lock.current)return;
  if(protocolBusy.current){setMessage('请先应用或取消协议向导，再明确提交创建。');return;}
  setMessage('');
  let body:Row;
  try{
   if(!account?.id)throw Error('请先选择独立合成账户。');
   if(!name.trim()||name.trim().length>100)throw Error('策略名称须为 1—100 个字符。');
   for(const [key,label,resource] of fields)if(resource.loading||resource.error||!versions[key]||!items(resource.data).some((v:Row)=>v.id===versions[key]))throw Error('请重新读取并明确选择'+label+'。');
   if(session&&(!allowed||!consent))throw Error('持续监督模式条件未满足，或尚未明确确认限制；未发送创建请求。');
   body={account_id:account.id,name:name.trim(),...versions,...(session?{compute_mode:'SESSION_SYNTHETIC'}:{}),daily_schedule:objectInput(daily,'每日运行日程'),schedule_policy:objectInput(schedule,'影子调仓协议'),exit_policy:objectInput(exit,'影子退出协议')};
  }catch(error){setMessage(errorDescription(error));return;}
  lock.current=true;setBusy(true);onActiveChange(true);const turn=epoch.current,identity=sessionStorage.getItem(TOKEN_KEY)||'';
  try{
   if(await hasPendingWrite('/shadow-strategies'))throw new ApiError('存在未确认的策略创建请求。请查询策略列表并核对原请求；不能更换身份、账户或正文重新创建。',409,'REQUEST_OUTCOME_UNKNOWN');
   if(turn!==epoch.current)return;
   if(identity!==(sessionStorage.getItem(TOKEN_KEY)||''))throw Error('连接身份已变化，未发送创建请求。');
   if(session){
    if(!identity||identity!==consentIdentity.current)throw Error('连接身份已变化，请重新确认限制；未发送创建请求。');
    const fresh=await api('/shadow-compute-options');if(turn!==epoch.current)return;
    if(!canSelectSession(fresh,account)||identity!==(sessionStorage.getItem(TOKEN_KEY)||''))throw Error('运行条件或身份已变化，未发送创建请求。请刷新条件并重新确认。');
   }
   const value=await onCreate(body);setCreated(true);setMessage('策略已冻结：'+value.id+'。尚未执行交易日；请在下方登记合成快照并明确选择日期。创建不授予重试资格。');
  }catch(error){setMessage(errorDescription(error));}
  finally{setConsent(false);consentIdentity.current='';lock.current=false;setBusy(false);onActiveChange(false);}
 }
 return <form aria-label="冻结合成策略表单" onSubmit={e=>{e.preventDefault();void submit();}}>
 <Field label="影子策略名称"><input required maxLength={100} disabled={disabled} value={name} onChange={e=>{changed();setName(e.target.value);}}/></Field>
 {fields.map(([key,label,resource])=><div key={key}><ResourceState resource={resource}/><Field label={label}><select aria-label={label} required disabled={disabled} value={versions[key]||''} onChange={e=>{changed();setVersions({...versions,[key]:e.target.value});}}><option value="">明确选择已发布版本</option>{items(resource.data).map((v:Row)=><option key={v.id} value={v.id}>{v.name||v.content?.name||v.id} · {v.status||v.id}</option>)}</select></Field></div>)}
 <ShadowProtocolGuide value={{daily,schedule,exit}} scopeKey={JSON.stringify({account:account?.id,versions})} disabled={disabled} onActiveChange={active=>{protocolBusy.current=active;setProtocolEditing(active);}} onApply={value=>{changed();setDaily(value.daily);setSchedule(value.schedule);setExit(value.exit);}}/>
 <details><summary>高级 JSON 编辑（保留现有输入方式）</summary><p>向导应用后可继续编辑；创建时仍由后端校验。此处修改不会自动更新未应用的向导预览。</p>
 <Field label="每日运行日程 JSON" hint="start_date/end_date、scheduled_time/latest_decision_time（上海 HH:MM）、late_policy=SKIP 或 DEFER、max_data_age_seconds(1—86400)、max_sessions(2—120，仅合成预算，不是真实观察日数)。"><textarea aria-label="每日运行日程 JSON" rows={5} disabled={disabled||protocolEditing} value={daily} onChange={e=>{changed();setDaily(e.target.value);}}/></Field>
 <Field label="影子调仓协议 JSON" hint="与研究调仓协议一致，显式填写 id/version、rebalance_every_forecast_sessions 及 gap/cross_fold/receivable/stale/partial_universe/order_replace 政策。"><textarea aria-label="影子调仓协议 JSON" rows={5} disabled={disabled||protocolEditing} value={schedule} onChange={e=>{changed();setSchedule(e.target.value);}}/></Field>
 <Field label="影子退出协议 JSON" hint="显式填写 id/version/kind 和对应阈值；不自动选择退出方法。"><textarea aria-label="影子退出协议 JSON" rows={4} disabled={disabled||protocolEditing} value={exit} onChange={e=>{changed();setExit(e.target.value);}}/></Field>
 </details>
 <Field label="合成计算方式"><select aria-label="合成计算方式" disabled={disabled} value={computeMode} onChange={e=>{changed();setComputeMode(e.target.value);}}><option value="IN_PROCESS">原有进程内计算（默认，不提供此次显式重试）</option><option value="SESSION_SYNTHETIC" disabled={!allowed}>持续监督合成计算（需明确确认）</option></select></Field>
 <ResourceState resource={capabilities}/><button type="button" disabled={disabled||capabilities.loading} onClick={()=>{changed();capabilities.refresh();}}>刷新持续监督创建条件（只读）</button>
 {!allowed&&<Info warning>持续监督入口当前不可选：{capabilities.loading?'正在核验运行条件':capabilities.error?'运行条件读取失败':(capabilities.data?.blocked_reasons||[]).map((r:string)=>reasons[r]||'条件尚未验证').join('；')||'条件尚未验证或账户不是明确合成 BACKFILL'}。不通过修改旧目录标记或账户模式绕过。</Info>}
 {session&&<><Info warning>{sessionCreationNotice}</Info><Field label="确认持续监督合成计算的限制"><input type="checkbox" checked={consent} disabled={disabled||!allowed} onChange={e=>{setConsent(e.target.checked);consentIdentity.current=e.target.checked?(sessionStorage.getItem(TOKEN_KEY)||''):'';}}/>我明确选择新的合成持续监督策略，理解停止或重启后可能无法续跑；不把创建当成恢复、数据授权或真实观察。</Field></>}
 {message&&<div role={created?'status':'alert'} style={{whiteSpace:'pre-line'}}>{message}</div>}
 <Submit busy={disabled||protocolEditing||!account?.id||(session&&(!allowed||!consent))}>冻结影子策略版本</Submit>
 </form>;
}
