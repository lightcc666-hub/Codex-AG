import type { Row } from './api';
import { Info, JsonDetails, Table } from './ui';

const UNKNOWN = 'UNKNOWN（未知 / 不可计算）';
const LABELS: Record<string,string> = {
  order_count:'登记订单数',executed_order_count:'有成交订单数',fill_count:'成交笔数',round_trip_count:'完整往返交易数',win_rate:'完整持仓周期胜率',
  turnover:'累计双边成交额换手',cost_to_initial_nav:'费用 / 初始净资产',cost_to_traded_notional:'费用 / 买卖成交总额',fill_ratio:'股数成交比例',
  concentration_max:'最大单证券集中度',cash_share_mean:'会话末平均现金占比',fees_cny:'已扣账本交易费用',traded_notional_cny:'买卖合计成交金额',
};
const DEFINITIONS: Record<string,string> = {
  order_count:'全部登记的唯一逻辑订单，含取消及未成交订单。',
  executed_order_count:'至少有一条合法成交的唯一订单；部分成交也只算一个订单。',
  fill_count:'唯一成交事实笔数；同一订单可以产生多笔成交。不是成交股数。',
  round_trip_count:'未定义完整持仓周期匹配，不能从卖单或成交笔数推断。',
  win_rate:'未定义完整周期与初始/未平仓头寸归属，不能用日收益或成交次数替代。',
  turnover:'每会话买入加卖出成交额 / 前会话末资金流后 NAV，再对比率求和；不除以 2。',
  cost_to_initial_nav:'已经扣除的账本交易费用 / 初始 NAV；不是实际收益拖累。',
  cost_to_traded_notional:'已经扣除的账本交易费用 / 买入加卖出成交总额；不是费用 / 盈利。',
  fill_ratio:'成交股数 / 全部登记订单股数，含取消订单；不是成交订单比例或真实成交概率。',
  concentration_max:'会话末最大单证券（持股与应收股份）估值 / NAV 的最大值。',
  cash_share_mean:'各会话末现金 / NAV 的算术均值，现金含冻结现金；不是可立即动用资金比例。',
  fees_cny:'与权威账本核对的已扣交易费用，不能在净值中再扣一次。',
  traded_notional_cny:'买入及卖出成交金额合计，不扣费用、不除以 2。',
};
const reasonLabels: Record<string,string> = {
  LEGACY_COVERAGE_UNVERIFIED:'旧路径覆盖未核验，不能认证交易指标',
  POSITION_CYCLE_NOT_DEFINED:'未定义完整持仓周期匹配与未平仓归属',
  INCOMPLETE_POSITIVE_NAV_COVERAGE:'缺少完整正净资产分母覆盖，不能跳过异常日冒充全期统计',
  NONPOSITIVE_PRIOR_NAV:'前会话净资产分母非正或缺少会话',
  NONPOSITIVE_INITIAL_NAV:'初始净资产分母非正',
  NO_TRADED_NOTIONAL:'没有成交金额，费用占比分母为零',
  NO_REGISTERED_ORDER_SHARES:'没有登记委托股数，成交比分母为零',
};
const valueText = (value:unknown) => value == null || value === '' ? UNKNOWN : typeof value === 'object' ? JSON.stringify(value) : String(value);
const reasonText = (value:unknown) => typeof value === 'string' ? `${reasonLabels[value] || value}${reasonLabels[value] ? `（${value}）` : ''}` : valueText(value);
const metricIds: Record<string,string> = {order_count:'transaction-order-count',executed_order_count:'transaction-executed-order-count',fill_count:'transaction-fill-count',round_trip_count:'transaction-round-trip-count',win_rate:'transaction-win-rate'};

export function PortfolioTransactionMetrics({value}:{value:Row | null | undefined}) {
  if (!value) return <section aria-label="组合交易指标"><h3>组合交易指标</h3><Info warning>UNKNOWN：旧报告未包含独立账本交易指标。不会以零填补，也不会用当前代码回算或改写原报告。</Info></section>;
  const metrics=value.metrics || {},reasons=value.unavailable_reasons || {},daily=(value.daily || []) as Row[];
  const statusLabels: Record<string,string> = {AVAILABLE:'可用（限本报告覆盖）',APPROXIMATE:'近似 / 存在估值限制',UNAVAILABLE:'不可用，保留未知与原因'};
  return <section aria-label="组合交易指标">
    <h3>组合交易指标</h3>
    <Info warning={value.status !== 'AVAILABLE'}>独立账本交易指标 · {value.status || 'UNKNOWN'}：{statusLabels[value.status] || '状态待核查'}。研究结论 {value.research_decision || 'UNKNOWN'}；计算通过不代表策略有效或实盘准入。</Info>
    <p>指标版本 {value.schema_version || 'UNKNOWN'} · 评价器 {value.evaluator_version || 'UNKNOWN'}。仅展示后端完整重放的固定报告结果，不从页面图表重新估计指标。</p>
    <h4>订单、成交与持仓周期分开计数</h4>
    <Table headers={['数量或胜率','报告值','定义与未知原因']} rows={Object.keys(metricIds).map(key => [LABELS[key],<span data-testid={metricIds[key]}>{valueText(metrics[key])}</span>,<>{DEFINITIONS[key]}{reasons[key] != null && <p>{reasonText(reasons[key])}</p>}</>])}/>
    <h4>金额、交易比例与分母</h4>
    <Info>下列比例按原 Decimal 字符串展示，1 表示 100%，不添加收益正号。换手不除以 2，前会话资金流后 NAV 会影响后续分母；入金本身不是成交，也不把换手当资金流中性收益。</Info>
    <Table headers={['指标','报告值','单位','固定口径 / 缺失原因']} rows={['turnover','cost_to_initial_nav','cost_to_traded_notional','fill_ratio','concentration_max','cash_share_mean','fees_cny','traded_notional_cny'].map(key => [LABELS[key],valueText(metrics[key]),key.endsWith('_cny') ? '人民币元' : '比例（1 = 100%）',<>{DEFINITIONS[key]}{reasons[key] != null && <p>{reasonText(reasons[key])}</p>}</>])}/>
    <Info>费用比例不等于实际收益拖累，也不是无费用策略的反事实收益。滑点已进入模拟成交价，不额外重复扣费；外部 API 费和历史总资源成本仍独立。现金含冻结现金且只计一次，应收现金不是可用现金。陈旧估值不证明可以按该价格退出。</Info>
    <h4>逐会话换手与估值依据</h4>
    <Table headers={['日期','买卖合计成交额 / 元','前会话末流后 NAV / 元','当日双边换手（比例）','现金（含冻结） / 元','NAV / 元','现金占比','最大单证券敞口 / 元','集中度','估值状态']} rows={daily.map(row => [row.date,valueText(row.gross_traded_notional_cny),valueText(row.denominator_prior_session_nav_cny),valueText(row.gross_one_way_turnover),valueText(row.cash_cny),valueText(row.nav_cny),valueText(row.cash_share),valueText(row.max_security_exposure_cny),valueText(row.concentration),valueText(row.valuation_status)])} empty="没有已登记的逐会话指标；请核对覆盖与不可用原因。"/>
    <h4>覆盖、异常会话与未知原因</h4>
    <Table headers={['覆盖项','报告事实']} rows={Object.entries(value.coverage || {}).map(([key,entry]) => [({observed_sessions:'观测会话数',valid_ratio_sessions:'比例分母有效会话数',invalid_ratio_dates:'比例分母异常日期',invalid_turnover_denominator_dates:'换手分母异常日期',stale_valuation_dates:'陈旧估值日期',strict_valuation_eligible:'严格估值资格',unexecuted_order_count:'存在未成交余额的订单数',source_authority:'输入来源性质'} as Record<string,string>)[key] || key,valueText(entry)])} empty="UNKNOWN：报告未提供覆盖明细。"/>
    <Table headers={['不可用指标','原因']} rows={Object.entries(reasons).map(([key,reason]) => [LABELS[key] || key,reasonText(reason)])} empty="未登记额外不可用原因；仍须按各指标实际值与状态解释。"/>
    <h4>日线容量观测</h4>
    <Info warning>只是在固定日成交量与预登记参与率假设下的观测，不证明开盘流动性、真实盘口或实际成交保证。</Info>
    <Table headers={['日期','证券','累计成交股数','固定日成交量 / 股','实际参与率（比例）','登记上限（比例）']} rows={(value.capacity_observations || []).map((row:Row) => [row.date,row.symbol,valueText(row.filled_quantity),valueText(row.raw_daily_volume),valueText(row.participation),valueText(row.declared_max_participation)])} empty="无已登记容量观测；不能据此声明容量已验证。"/>
    <h4>未成交订单余额</h4>
    <Table headers={['订单','证券','剩余股数','状态','受阻历史']} rows={(value.unexecuted_orders || []).map((row:Row) => [row.order_id,row.symbol,valueText(row.remaining_quantity),row.status,valueText(row.blocks)])} empty="本字段未列出未成交余额；完整订单事实仍见原报告订单表。"/>
    {(value.warnings || []).map((warning:unknown,index:number) => <Info warning key={index}>{reasonText(warning)}</Info>)}
    <h4>固定来源身份</h4>
    <p>引擎摘要：<code>{value.source?.engine_sha256 || 'UNKNOWN'}</code></p>
    <p>账本 / 订单 / 成交 / 估值事实摘要：<code>{value.source?.report_facts_sha256 || 'UNKNOWN'}</code></p>
    <JsonDetails title="固定输入摘要与指标定义" value={{source:value.source,definitions:value.definitions}}/>
    <JsonDetails title="完整独立账本交易指标" value={value}/>
    <p>使用下方“导出成本后组合报告”保留完整指标、定义、来源及原账本证据。</p>
  </section>;
}
