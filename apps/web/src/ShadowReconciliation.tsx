import type { Row } from './api';
import { Info, Table } from './ui';
const states:Record<string,string>={COMPLETED:'日运行完成',RECONCILED_MISSING:'缺失日已核账（无决策）',WAITING_DATA:'等待数据',WAITING_FIELDS:'等待必需字段',FAILED:'运行失败',PAUSED:'账户暂停',RUNNING:'运行中'};
const reasons:Record<string,string>={REQUIRED_FIELDS_NOT_READY:'必需字段尚未到齐',INCOMPLETE_CURRENT_UNIVERSE:'当日证券范围不完整',FUTURE_DATA_AVAILABLE_AT:'数据可用时点晚于决策时点',SHADOW_RECONCILIATION_REQUIRED:'账本尚未精确对账',SHADOW_CASH_RECONCILIATION_FAILED:'现金核对不一致',SHADOW_NAV_RECONCILIATION_FAILED:'净资产核对不一致'};
const text=(v:unknown)=>typeof v==='string'?v:'未知';
export function cents(v:unknown):string {
 if(!Number.isSafeInteger(v))return '未知';
 const n=BigInt(v as number),a=n<0n?-n:n;
 return `${n<0n?'-':''}${a/100n}.${String(a%100n).padStart(2,'0')}`;
}
export function reconciliationLabel(run:Row):string {
 const r=run.reconciliation;
 if(!['COMPLETED','RECONCILED_MISSING'].includes(run.completion_state))return '尚未完成对账';
 if(r?.status!=='EXACT'||r?.prior_prefix_unchanged!==true)return '对账结果异常或证据不足';
 if(cents(r.cash_cents)==='未知'||cents(r.latest_checkpoint?.nav_cents)==='未知')return '对账金额缺失或格式异常';
 return run.completion_state==='RECONCILED_MISSING'?'缺失日账务核对一致；未补造决策或成交':'账本核对一致';
}
export function ShadowReconciliation({runs,strategyId}:{runs:Row[],strategyId:string}){
 const own=runs.filter(r=>r.strategy_version===strategyId);
 return <section aria-label="逐日纸面对账"><h3>逐日纸面对账</h3><Info warning>仅核对本系统合成账本，不是券商对账或真实成交确认；不代表数据授权，真实有效观察日增量为 0。缺失日核账不代表当日运行成功。</Info>
 <Table headers={['交易日','运行状态','对账结论','现金 / 元','净资产 / 元','异常与下一步']} rows={own.map(r=>{
 const label=reconciliationLabel(r),ok=label==='账本核对一致',missing=r.completion_state==='RECONCILED_MISSING';
 return [text(r.business_date||r.trade_date),states[r.completion_state]||text(r.completion_state),label,cents(r.reconciliation?.cash_cents),cents(r.reconciliation?.latest_checkpoint?.nav_cents),r.blocked_reason?`${reasons[r.blocked_reason]||'服务端报告阻塞'}（${text(r.blocked_reason)}）。核查数据和原任务状态；不要另建账户规避。`:missing?'核查缺失日与数据覆盖；不补造历史成交。':ok?'查看下方订单、成交与连续账本；核账一致不证明策略有效。':'先刷新原任务和账户健康状态；未知结果不要当作通过或重复提交。'];
 })} empty="当前策略尚无逐日记录；未运行不等于对账通过。"/></section>;
}
