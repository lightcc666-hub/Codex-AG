import {useEffect,useRef,useState} from 'react';
import type {Row} from './api';
import {Field,Info,JsonDetails,Table} from './ui';

export type ProtocolTexts={daily:string;schedule:string;exit:string};
export type ProtocolDraft=Record<string,string>;
export const fixedSchedule={gap_policy:'KEEP_PENDING',cross_fold_policy:'CARRY',receivable_policy:'BLOCK_WHILE_RECEIVABLES',stale_policy:'BLOCK_REBALANCE',partial_universe_policy:'BLOCK_DAY',order_replace_policy:'KEEP_IDENTICAL_CANCEL_CHANGED'};
export const fixedExit={signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'};
export const protocolNotice='本向导只在本机生成合成协议草稿，不获取行情、不创建策略、不自动运行。日期与规则由你明确填写；实际日历、数据截止时间和版本一致性仍由后端校验。预算不代表真实观察天数，真实行情和实盘保持关闭。';
function integer(value:string,label:string,min:number,max:number):number {
 if(!/^\d+$/.test(value||'')||!Number.isSafeInteger(Number(value))||Number(value)<min||Number(value)>max)throw Error(`${label}须填写 ${min}—${max} 的整数。`);
 return Number(value);
}
function identifier(value:string,label:string):string {
 const v=(value||'').trim();if(!v||v.length>100)throw Error(label+'须为 1—100 个字符，请自行命名。');return v;
}
function date(value:string,label:string):string {
 if(!/^\d{4}-\d{2}-\d{2}$/.test(value||'')||Number(value.slice(0,4))<1)throw Error(label+'须为有效日期。');
 const d=new Date(value+'T00:00:00Z');if(!Number.isFinite(d.getTime())||d.toISOString().slice(0,10)!==value)throw Error(label+'须为有效日期。');return value;
}
function time(value:string,label:string):string {
 if(!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(value||''))throw Error(label+'须为上海时间 HH:MM。');return value;
}
export function percentageRatio(value:string):string {
 // Convert decimal percent to an exact decimal ratio without float rounding.
 if(!/^(?:0|[1-9]\d?)(?:\.\d{1,10})?$/.test(value||''))throw Error('回撤百分比须大于 0、小于 100，最多 10 位小数；例如 10 表示 10%。');
 const [whole,fraction='']=value.split('.'),units=BigInt(whole+fraction.padEnd(10,'0'));
 if(units<=0n||units>=1000000000000n)throw Error('回撤百分比须大于 0、小于 100。');
 return '0.'+units.toString().padStart(12,'0').replace(/0+$/,'');
}
export function buildSyntheticProtocols(d:ProtocolDraft):Row {
 const start=date(d.start,'开始日期'),end=date(d.end,'结束日期'),scheduled=time(d.scheduled,'计划决策时间'),latest=time(d.latest,'最晚决策时间');
 if(end<start)throw Error('结束日期不能早于开始日期。');if(latest<scheduled)throw Error('最晚决策时间不能早于计划决策时间。');
 if(!['SKIP','DEFER'].includes(d.late))throw Error('请明确选择迟到处理方式。');
 const daily_schedule={start_date:start,end_date:end,scheduled_time:scheduled,latest_decision_time:latest,late_policy:d.late,max_data_age_seconds:integer(d.age,'数据时效上限（秒）',1,86400),max_sessions:integer(d.budget,'合成会话预算',2,120)};
 const schedule_policy={id:identifier(d.scheduleId,'调仓协议标识'),version:integer(d.scheduleVersion,'调仓协议版本',1,Number.MAX_SAFE_INTEGER),rebalance_every_forecast_sessions:integer(d.frequency,'调仓间隔（预测会话）',1,60),...fixedSchedule};
 const exit_policy:Row={id:identifier(d.exitId,'退出协议标识'),version:integer(d.exitVersion,'退出协议版本',1,Number.MAX_SAFE_INTEGER),kind:d.kind,...fixedExit};
 if(d.kind==='MAX_HOLDING_SESSIONS')exit_policy.max_holding_sessions=integer(d.holding,'最长持有会话',1,60);
 else if(d.kind==='UNIT_NAV_DRAWDOWN')exit_policy.drawdown_threshold=percentageRatio(d.percent);
 else if(d.kind!=='NONE')throw Error('请明确选择退出方式。');
 return {daily_schedule,schedule_policy,exit_policy};
}
type Props={value:ProtocolTexts;scopeKey:string;disabled:boolean;onApply:(value:ProtocolTexts)=>void;onActiveChange:(active:boolean)=>void};
export function ShadowProtocolGuide({value,scopeKey,disabled,onApply,onActiveChange}:Props){
 const [open,setOpen]=useState(false),[draft,setDraft]=useState<ProtocolDraft>({}),[preview,setPreview]=useState<Row|null>(null),[confirmed,setConfirmed]=useState(false),[message,setMessage]=useState('');
 const revision=useRef(0),context=useRef(''),active=useRef(onActiveChange);active.current=onActiveChange;
 context.current=JSON.stringify({value,scopeKey});
 useEffect(()=>{active.current(open);return()=>active.current(false);},[open]);
 useEffect(()=>()=>{revision.current++;},[]);
 function invalidate(){revision.current++;setPreview(null);setConfirmed(false);setMessage('');}
 function edit(key:string,next:string){invalidate();setDraft({...draft,[key]:next});}
 function close(){invalidate();active.current(false);setOpen(false);setDraft({});}
 function inspect(){if(disabled)return;invalidate();try{setPreview({protocols:buildSyntheticProtocols(draft),revision:revision.current,context:context.current});}catch(error){setMessage(error instanceof Error?error.message:'无法生成草稿，请核对输入。');}}
 const valid=preview&&preview.revision===revision.current&&preview.context===context.current;
 function apply(){if(disabled||!confirmed||!preview||preview.revision!==revision.current||preview.context!==context.current)return;
  const p=preview.protocols;revision.current++;onApply({daily:JSON.stringify(p.daily_schedule,null,2),schedule:JSON.stringify(p.schedule_policy,null,2),exit:JSON.stringify(p.exit_policy,null,2)});close();}
 const input=(key:string,label:string,type='text',hint='',bounds:Row={})=><Field label={label} hint={hint}><input aria-label={label} type={type} disabled={disabled} value={draft[key]||''} {...bounds} onChange={e=>edit(key,e.target.value)}/></Field>;
 if(!open)return <button type="button" disabled={disabled} onClick={()=>{invalidate();active.current(true);setDraft({});setOpen(true);}}>用中文向导填写三个协议</button>;
 return <section aria-label="合成协议中文向导"><h3>合成协议中文向导</h3><Info warning>{protocolNotice}</Info>
 <p>向导不会读取或猜测已有 JSON 的参数；取消将保留原三份草稿。生成和应用均不发送创建请求。</p>
 <fieldset disabled={disabled}><legend>1. 日程与资源预算（上海时间）</legend>
 {input('start','开始日期','date')}{input('end','结束日期','date')}
 {input('scheduled','计划决策时间','time','必须不早于所选组合政策的数据截止时间。')}{input('latest','最晚决策时间','time')}
 <Field label="迟到处理方式" hint="当前时钟合成模式使用；BACKFILL 不因填写此项获得定时运行权限。"><select aria-label="迟到处理方式" value={draft.late||''} disabled={disabled} onChange={e=>edit('late',e.target.value)}><option value="">请明确选择</option><option value="SKIP">跳过迟到日</option><option value="DEFER">延后至下一会话重新计算（不重放旧信号）</option></select></Field>
 {input('age','数据时效上限（秒）','number','1—86400 秒；这是你设定的限制，不是数据实际延迟声明。',{min:1,max:86400,step:1})}
 {input('budget','合成会话预算','number','2—120。后端依据冻结日历检查实际会话；不是至少 60 个真实有效交易日的计数。',{min:2,max:120,step:1})}
 </fieldset><fieldset disabled={disabled}><legend>2. 调仓协议</legend>
 {input('scheduleId','调仓协议标识','text','为这份合成协议自行命名，不代表外部认证。',{maxLength:100})}{input('scheduleVersion','调仓协议版本','number','正整数。',{min:1,step:1})}
 {input('frequency','调仓间隔（预测会话）','number','1—60。按预测会话计数，不是自然日；缺数据不补造信号。',{min:1,max:60,step:1})}
 <Info>当前引擎仅支持这些既有政策：缺口保留挂单；跨折延续状态；存在应收项时阻断；陈旧估值阻断调仓；股票池不完整阻断当日；相同订单保留、变化订单取消。向导会显式写入这些固定值。</Info>
 </fieldset><fieldset disabled={disabled}><legend>3. 退出协议</legend>
 {input('exitId','退出协议标识','text','为这份合成协议自行命名。',{maxLength:100})}{input('exitVersion','退出协议版本','number','正整数。',{min:1,step:1})}
 <Field label="退出方式"><select aria-label="退出方式" value={draft.kind||''} disabled={disabled} onChange={e=>{invalidate();setDraft({...draft,kind:e.target.value,holding:'',percent:''});}}><option value="">请明确选择</option><option value="NONE">不启用额外退出触发（再平衡仍可能卖出）</option><option value="MAX_HOLDING_SESSIONS">首次买入后的最长持有会话</option><option value="UNIT_NAV_DRAWDOWN">单位净值相对高点的回撤</option></select></Field>
 {draft.kind==='MAX_HOLDING_SESSIONS'&&input('holding','最长持有会话','number','1—60，从该连续策略首次买入会话起计，包含首次买入会话；不是每个持仓批次单独计时。',{min:1,max:60,step:1})}
 {draft.kind==='UNIT_NAV_DRAWDOWN'&&input('percent','回撤百分比（%）','text','输入 10 表示 10%，会精确生成为比例字符串 0.1；须大于 0、小于 100。',{inputMode:'decimal'})}
 <Info warning>退出信号在资金流处理后的会话末形成，下一声明会话按日线收盘模型尝试执行，触发后禁止重新入场。受 T+1、停牌、涨跌停和成交能力限制，不保证即时退出或损失上限；NONE 不启用额外退出触发。</Info>
 </fieldset>
 {message&&<div role="alert">{message}</div>}
 <button type="button" disabled={disabled} onClick={inspect}>生成本地协议预览（不创建）</button>
 {preview&&<><h4>待应用预览</h4><Info warning>这是本地格式预览，尚未通过后端的跨版本、日历及数据校验。应用会替换下面三份高级 JSON 草稿，并取消先前的持续监督限制确认。</Info>
 <Table headers={['协议','明确输入']} rows={[["日程",`${preview.protocols.daily_schedule.start_date} 至 ${preview.protocols.daily_schedule.end_date}，上海 ${preview.protocols.daily_schedule.scheduled_time}—${preview.protocols.daily_schedule.latest_decision_time}；预算 ${preview.protocols.daily_schedule.max_sessions}`],["调仓",`${preview.protocols.schedule_policy.id} / v${preview.protocols.schedule_policy.version}；每 ${preview.protocols.schedule_policy.rebalance_every_forecast_sessions} 个预测会话`],["退出",`${preview.protocols.exit_policy.id} / v${preview.protocols.exit_policy.version}；${preview.protocols.exit_policy.kind}；${preview.protocols.exit_policy.drawdown_threshold??preview.protocols.exit_policy.max_holding_sessions??'无阈值'}`]]}/>
 <JsonDetails title="完整三份协议 JSON（待应用）" value={preview.protocols}/>
 {!valid&&<Info warning>原草稿或所选版本已变化，请重新生成预览。</Info>}
 <Field label="确认按预览替换三份协议草稿"><input aria-label="确认按预览替换三份协议草稿" type="checkbox" disabled={disabled||!valid} checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>我已核对明确输入及固定引擎限制，只应用这三份草稿；不创建或运行策略。</Field>
 <button type="button" disabled={disabled||!valid||!confirmed} onClick={apply}>应用预览并替换三份 JSON 草稿</button></>}
 <button type="button" disabled={disabled} onClick={close}>取消向导，保留原 JSON</button>
 </section>;
}
