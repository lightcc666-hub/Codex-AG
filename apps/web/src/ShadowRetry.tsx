import {useEffect,useRef,useState} from 'react';
import {api,ApiError,errorDescription,hasPendingWrite,uncertainCode,TOKEN_KEY} from './api';
import type {Row} from './api';
import {Field,Info,JsonDetails,Table} from './ui';

export const retryNotice='仅限新建、受管 Linux 合成历史补跑任务的一次原输入重试。原监督者须持续存活；不恢复旧任务、未知提交或重启后的会话。不代表数据授权；真实有效观察日增量为 0，真实行情与实盘仍关闭。';
const contract='managed-synthetic-once-v1',sha=/^[a-f0-9]{64}$/;
export const PREVIEW_MAX_AGE_MS=60000;
export function retryPath(id:string,preview=false):string {
 if(!/^day_[a-f0-9]{24}$/.test(id))throw Error('日运行标识无效，请重新读取原记录。');
 return '/shadow-runs/'+id+(preview?'/recovery-preview':'/retry');
}
export function canPreviewRetry(r:Row,accountId:string,strategy:Row|undefined):boolean {
 const p=r.compute_process,b=p?.binding,w=p?.process_scope?.worker_exit;
 return Boolean(/^day_[a-f0-9]{24}$/.test(r.id)&&/^\d{4}-\d{2}-\d{2}$/.test(r.trade_date)&&accountId&&r.account_id===accountId&&strategy?.account_id===accountId
  &&r.strategy_version===strategy?.id&&strategy?.content?.config?.compute_mode==='SESSION_SYNTHETIC'
  &&r.mode==='BACKFILL'&&r.synthetic===true&&r.real_forward_verified===false&&r.valid_forward_observation===false
  &&r.status==='RUNNING'&&r.completion_state==='RUNNING'&&Number.isSafeInteger(r.fence)&&r.fence>=1
  &&!r.retry_authorization&&r.blocked_reason==='SHADOW_COMPUTE_FAILED_VERIFIED'&&sha.test(r.failure_sha256)
  &&p?.persistent_session===true&&b?.retry_contract===contract&&b.run_id===r.id&&b.fence===r.fence&&sha.test(b.payload_sha256)
  &&Array.isArray(r.execution_owner?.writer_sessions)&&r.execution_owner.writer_sessions.length>0
  &&p.process_scope?.local_descendants_empty===true&&p.process_scope.kernel_observation==='ECHILD'
  &&w?.root_exited===true&&w.exit_code===0&&w.failure_receipt_verified===true&&!w.cleanup_errors);
}
export function matchingPreview(p:Row,r:Row):boolean {
 return p.schema_version==='known-synthetic-failure-retry-v1'&&p.status==='READY_FOR_EXPLICIT_RETRY'
  &&p.operation==='RETRY_ORIGINAL_SYNTHETIC_BACKFILL_ONCE'&&p.run_id===r.id&&p.account_id===r.account_id
  &&p.strategy_id===r.strategy_version&&p.trade_date===r.trade_date&&p.source_fence===r.fence&&p.next_fence===r.fence+1
  &&p.input_sha256===r.compute_process?.binding?.payload_sha256&&p.failure_sha256===r.failure_sha256
  &&[p.input_sha256,p.failure_sha256,p.anchor_sha256,p.preview_sha256].every(v=>typeof v==='string'&&sha.test(v))
  &&typeof p.session_id==='string'&&/^[a-f0-9]{32}$/.test(p.session_id)&&p.session_id===r.compute_process?.session_id&&p.recovery_allowed===true
  &&p.automatic_retry===false&&p.real_forward_days===0&&p.live_enabled===false
  &&p.trust_scope==='LIVE_MANAGED_WRITER_FIXED_SYNTHETIC_CODE_LOCAL_DESCENDANTS'
  &&p.arbitrary_rollback_proven===false&&p.cross_restart_verified===false;
}
export function completedRetry(value:Row,r:Row):boolean {
 return value.id===r.id&&value.account_id===r.account_id&&value.strategy_version===r.strategy_version
  &&value.trade_date===r.trade_date&&value.fence===r.fence+1&&value.status==='COMPLETED'&&value.completion_state==='COMPLETED'
  &&value.mode==='BACKFILL'&&value.synthetic===true&&value.real_forward_verified===false&&value.valid_forward_observation===false;
}
export function RetryPreviewDetails({value:p,run:r}:{value:Row;run:Row}){
 if(!matchingPreview(p,r))return <Info warning>预览不匹配原任务或不符合合成限制，禁止批准。{retryNotice}</Info>;
 return <><Table headers={['原账户','原策略','原交易日','原任务','尝试号变化']} rows={[[p.account_id,p.strategy_id,p.trade_date,p.run_id,`${p.source_fence} → ${p.next_fence}`]]}/>
 <p>服务端当前允许核对一次重试。复用原合成输入和场景决策时钟，保留原失败记录；不是补造真实前向运行。</p>
 <JsonDetails title="本次预览绑定的输入、失败及状态摘要" value={{input_sha256:p.input_sha256,failure_sha256:p.failure_sha256,anchor_sha256:p.anchor_sha256,preview_sha256:p.preview_sha256,session_id:p.session_id}}/></>;
}
type Phase='idle'|'reading'|'ready'|'blocked'|'expired'|'checking'|'submitting'|'error'|'unknown'|'done'|'queried';
type Props={runs:Row[];accountId:string;strategy:Row|undefined;recordsReady:boolean;disabled?:boolean;onRefresh:()=>void;onActiveChange:(active:boolean)=>void};
export function ShadowRetry({runs,accountId,strategy,recordsReady,disabled=false,onRefresh,onActiveChange}:Props){
 const [selected,setSelected]=useState<Row|null>(null),[preview,setPreview]=useState<Row|null>(null),[result,setResult]=useState<Row|null>(null);
 const [phase,setPhase]=useState<Phase>('idle'),[reason,setReason]=useState(''),[consent,setConsent]=useState(false),[message,setMessage]=useState('');
 const lock=useRef(false),epoch=useRef(0),opened=useRef(0),identity=useRef(''),attempted=useRef(false);
 const activeCallback=useRef(onActiveChange);activeCallback.current=onActiveChange;
 useEffect(()=>{activeCallback.current(Boolean(selected));return()=>activeCallback.current(false);},[selected?.id]);
 useEffect(()=>()=>{epoch.current++;},[]);
 useEffect(()=>{
  if(phase!=='ready')return;
  const timer=setTimeout(()=>{setPhase('expired');setConsent(false);setMessage('本地确认窗口已过期，请重新读取预览并核对。不会自动重试。');},PREVIEW_MAX_AGE_MS);
  return()=>clearTimeout(timer);
 },[phase,preview]);
 const current=runs.find(r=>r.id===selected?.id),eligible=Boolean(current&&canPreviewRetry(current,accountId,strategy));
 const ready=phase==='ready'&&preview&&current&&recordsReady&&eligible&&matchingPreview(preview,current)&&!disabled;
 function clear(){if(phase==='checking'||phase==='submitting')return;epoch.current++;lock.current=false;setSelected(null);setPreview(null);setResult(null);setMessage('');setReason('');setConsent(false);setPhase('idle');attempted.current=false;}
 async function load(r:Row){
  if(lock.current||disabled||!recordsReady||!canPreviewRetry(r,accountId,strategy))return;
  lock.current=true;const turn=++epoch.current;identity.current=sessionStorage.getItem(TOKEN_KEY)||'';
  setSelected(r);setPreview(null);setResult(null);setConsent(false);setReason('');setMessage('');setPhase('reading');attempted.current=false;
  try{
   if(await hasPendingWrite(retryPath(r.id)))throw new ApiError('此身份已有结果未知的批准请求。只查询原任务，不能换键重发。',409,'REQUEST_OUTCOME_UNKNOWN');
   const p=await api(retryPath(r.id,true));if(turn!==epoch.current)return;
   if(identity.current!==(sessionStorage.getItem(TOKEN_KEY)||''))throw Error('连接身份已变化，请重新读取预览；不能转移原批准。');
   if(!matchingPreview(p,r)){setPhase('blocked');setMessage('服务端当前未提供有效重试资格。保留原任务，不清锁、不自动重派。');return;}
   setPreview(p);opened.current=performance.now();setPhase('ready');
  }catch(error){if(turn===epoch.current){setPhase(error instanceof ApiError&&uncertainCode(error.code)?'unknown':'error');setMessage(errorDescription(error));}}
  finally{if(turn===epoch.current)lock.current=false;}
 }
 async function confirm(){
  if(lock.current||!ready||!selected||!preview||!consent||!reason.trim()||reason.trim().length>1000||attempted.current)return;
  lock.current=true;const turn=epoch.current,r=selected,p=preview,body={reason:reason.trim(),expected_preview_sha256:p.preview_sha256};
  setPhase('checking');setConsent(false);setMessage('');
  const unchanged=()=>{if(identity.current!==(sessionStorage.getItem(TOKEN_KEY)||''))throw Error('连接身份已变化，禁止转移批准；请重新核验。');
   if(performance.now()-opened.current>=PREVIEW_MAX_AGE_MS)throw Error('本地确认窗口已过期，请重新读取预览。');};
  try{
   unchanged();if(await hasPendingWrite(retryPath(r.id)))throw new ApiError('已有未确认批准，只能查询原任务。',409,'REQUEST_OUTCOME_UNKNOWN');
   const fresh=await api(retryPath(r.id,true));if(turn!==epoch.current)return;unchanged();
   if(!matchingPreview(fresh,r)||fresh.preview_sha256!==p.preview_sha256)throw Error('服务端预览已变化或失效，未发送批准。请重新读取并人工核对。');
   setPhase('submitting');attempted.current=true;
   const value=await api(retryPath(r.id),'POST',body,{validateResponse:value=>completedRetry(value,r)});if(turn!==epoch.current)return;
   if(!completedRetry(value,r))throw Error('批准响应未确认原日运行完成。请只查询原任务，不要再次批准。');
   setResult(value);setPhase('done');setMessage('原合成日运行已完成一次重试；请核对下方账本与对账结果。真实有效观察日增量为 0。');onRefresh();
  }catch(error){if(turn===epoch.current){
   if(error instanceof ApiError&&error.status>=400&&error.status<500&&!error.idempotencyKey&&!uncertainCode(error.code))attempted.current=false;
   setPhase(attempted.current||(error instanceof ApiError&&uncertainCode(error.code))?'unknown':'error');setPreview(null);setMessage(errorDescription(error));onRefresh();}}
  finally{if(turn===epoch.current)lock.current=false;}
 }
 async function query(){
  if(lock.current||!selected)return;lock.current=true;const turn=epoch.current,r=selected;
  try{const value=await api('/shadow-runs/'+r.id);if(turn!==epoch.current)return;
   if(value.id!==r.id||value.account_id!==r.account_id||value.strategy_version!==r.strategy_version)throw Error('查询响应不匹配原任务。');
   setResult(value);setPhase('queried');setMessage(completedRetry(value,r)?'原日记录显示已完成一次重试。这里只读取结果，原请求回执仍可能未知；未重发批准。':'原任务尚未确认重试完成。保留原请求与记录，不能换键重新批准。');onRefresh();
  }catch(error){if(turn===epoch.current)setMessage(errorDescription(error));}
  finally{if(turn===epoch.current)lock.current=false;}
 }
 const candidates=runs.filter(r=>canPreviewRetry(r,accountId,strategy));
 if(!selected&&!candidates.length)return null;
 return <section aria-label="合成失败的显式重试"><h3>核查合成任务失败</h3><Info warning>{retryNotice}</Info>
 {!selected?<Table headers={['原交易日','原日任务','操作']} rows={candidates.map(r=>[r.trade_date,r.id,<button key={r.id} type="button" disabled={disabled||!recordsReady} onClick={()=>void load(r)}>查看重试预览（不执行）</button>])}/>:<>
 <p>正在核对原任务 {selected.id}，原交易日 {selected.trade_date}。仅原账户 {selected.account_id}、原策略 {selected.strategy_version}。</p>
 {['reading','checking','submitting'].includes(phase)&&<p role="status">{phase==='reading'?'正在读取服务端预览，尚未批准。':phase==='checking'?'正在重新核验预览，尚未发送批准。':'已发送一次批准请求，请等待结果；不能取消或再次提交。'}</p>}
 {message&&<div role={['done','queried'].includes(phase)?'status':'alert'} style={{whiteSpace:'pre-line'}}>{message}</div>}
 {preview&&<RetryPreviewDetails value={preview} run={selected}/>}
 {phase==='ready'&&<form onSubmit={e=>{e.preventDefault();void confirm();}}>
 <Info warning>仅 owner 有权批准。界面确认窗口为 60 秒；提交前再次只读核验，后端仍独立检查全部条件。关闭本面板即放弃当前预览，不取消已经发送的请求。</Info>
 {(!recordsReady||!eligible)&&<Info warning>原记录正在刷新或资格已变化，当前不能确认。</Info>}
 <Field label="本次合成重试原因"><textarea required maxLength={1000} disabled={!ready} value={reason} onChange={e=>setReason(e.target.value)}/></Field>
 <Field label="明确批准一次原输入合成重试"><input type="checkbox" checked={consent} disabled={!ready} onChange={e=>setConsent(e.target.checked)}/>我已核对原任务与限制，只批准同一合成输入重试一次；不恢复未知任务、不增加真实观察日。</Field>
 <button type="submit" disabled={!ready||!consent||!reason.trim()||reason.trim().length>1000}>确认批准这一次合成重试</button></form>}
 {['expired','error','blocked'].includes(phase)&&!attempted.current&&current&&<button type="button" disabled={disabled||!recordsReady||!eligible} onClick={()=>void load(current)}>重新读取预览（不执行）</button>}
 {['unknown','queried'].includes(phase)&&<button type="button" onClick={()=>void query()}>只读查询原日运行</button>}
 {result&&<><Info warning>查询或提交结果均不是实盘许可；不要改状态、删锁或新建账户绕过未知任务。</Info><JsonDetails title="原日任务、重试审计与账本结果" value={result}/></>}
 <button type="button" disabled={phase==='checking'||phase==='submitting'} onClick={clear}>{attempted.current||['unknown','queried','done'].includes(phase)?'关闭面板（不撤销请求）':'取消，保留原任务'}</button>
 </>}</section>;
}
