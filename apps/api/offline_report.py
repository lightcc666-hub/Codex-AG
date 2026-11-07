"""Passive human-readable export of the existing synthetic research result."""
import html
import json
import os
from pathlib import Path
import tempfile
from .core import digest

EXECUTION_ESTIMATE_NOTICE = '本报告使用次交易日开盘价加减滑点及事后全日成交量上限估算模拟成交；不能证明开盘流动性、实际成交或前向执行表现。信号时点校验不等于撮合输入在开盘时全部可得。'
COST_SCOPE_NOTICE = '单列税费合计只累计成交记录中的配置佣金、卖出印花税及额外扣收过户费（如模型支持），不含成交价内的滑点。税费为零不代表没有交易成本。模型先按滑点调整开盘价，再四舍五入到分（ROUND_HALF_UP），然后计算成交金额及税费；取分后的等效滑点可能为零或高于设置值，不保证买卖两侧对称。滑点影响已经计入现金和净值，不可再次扣减。该合计不证明已覆盖券商全部实际费用。'



def render(report):
    historical=report.get('schema_version')=='offline-user-history-research-v1'
    value={k:v for k,v in report.items() if k!='result_sha256'}
    if (report.get('result_sha256')!=digest(value)
            or report.get('schema_version') not in ('offline-synthetic-research-v1','offline-user-history-research-v1')
            or report.get('synthetic') is not (not historical) or report.get('live_enabled') is not False
            or report.get('account_created') is not False or report.get('effective_forward_days')!=0):
        raise ValueError('OFFLINE_REPORT_INVALID')
    if historical and (report.get('license_authorized') is not False or report.get('real_shadow_start')!='BLOCKED'
            or report.get('permission_status')!='USER_DECLARATION_NOT_INDEPENDENTLY_VERIFIED'
            or report.get('historical_permission_sha256')!=digest(report.get('historical_permission'))):
        raise ValueError('OFFLINE_REPORT_INVALID')
    notice=('用户提供历史行情文件。研究许可及历史可用时点由用户声明，未独立验证。' if historical else '自编合成数据研究。')
    labels={'transfer_fee':'过户费计算额（元）','transfer_fee_charged':'额外扣收过户费（元）','transfer_fee_treatment':'过户费处理','fee_model':'费用模型','commission':'配置佣金（元）','stamp_tax':'卖出印花税（元）','initial_cash':'初始现金（元）','final_equity':'期末权益（元）','total_return':'累计收益率','max_drawdown':'最大回撤','annualized_return':'年化收益率','annualized_volatility':'年化波动率','sharpe':'夏普比率','turnover':'换手率','total_fees':'单列税费合计（元，不含价格内滑点）','trade_count':'模拟成交笔数','win_rate':'正收益日占比','annualization_days':'年化交易日假设','date':'日期','equity':'权益（元）','cash':'现金（元）','nav':'净值','drawdown':'回撤','symbol':'证券代码','side':'方向','quantity':'数量（股）','price':'价格（元）','fee':'单笔单列税费（元）','name':'名称','strategy':'策略'}
    def escape(value):return html.escape(str(value),quote=True)
    def table(rows):
        if not rows:return '<p>无记录</p>'
        columns=list(rows[0])
        return '<div class="scroll"><table><thead><tr>'+''.join('<th scope="col">'+escape(labels.get(c,c))+'</th>' for c in columns)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(row.get(c,''))+'</td>' for c in columns)+'</tr>' for row in rows)+'</tbody></table></div>'
    metrics=[]
    for label,key in [('本次策略','result'),('现金对照','cash_baseline'),('同配置等额选股对照','equal_weight_baseline')]:
        metrics.append({'对照':label,**{k:v for k,v in report[key]['metrics'].items() if k!='metric_definitions'}})
    title=escape(report['configuration']['name'])
    warnings=''.join('<li>'+escape(w)+'</li>' for w in report['warnings'])
    policy=report.get('fee_policy')
    fee_section=('<h2>费用模型</h2>'+table([{'版本':policy['version'],
        '覆盖起始':policy.get('coverage_from','固定假设'), '覆盖截止':policy.get('coverage_through','未按历史日期核验'),
        '过户费处理':policy.get('transfer_fee_treatment','未建模'),
        '佣金说明':'用户配置假设，不是统一官方费率',
        '舍入说明':'逐笔四舍五入到分，不保证与券商按委托归并一致'}]) if policy else
        '<p>旧报告：按报告内原始费用假设解释，未重算。</p>')
    assumptions=[
        ('价格与公司行为','此历史入口的研究区间仅接受原始价及明确无公司行为样本；不处理复权、分红送转或配股。' if historical else '本报告为人工合成数据，不证明真实复权或公司行为处理能力。'),
        ('费用与券商差异','费用按报告所列模型及用户参数计算；未核实兴业或其他券商的实际协议、最低收费及归并舍入。不能据此认定实际交割费用。'),
        ('税费合计与价格内成本',COST_SCOPE_NOTICE),
        ('历史证券池','股票池由输入文件决定；系统未证明其包含当时全部上市、退市或停牌证券，幸存者偏差未消除。'),
        ('延迟与可得时点','信号按声明 available_at 截至当日18:00筛选；不证明实际历史接收时间。延迟数据可能没有信号，已有持仓可能沿用旧价估值。'),
        ('不可交易与收益边界','缺行情、停牌或零成交量、方向性涨跌停等可阻断模拟成交；见下方受限事件。未模拟真实排队或证明收益可复制。')]
    assumptions_section='<h2>阅读收益前：重要假设</h2>'+table([{'事项':k,'说明':v} for k,v in assumptions])
    inspection=report.get('inspection')
    inspection=inspection if isinstance(inspection,dict) else {}
    summary=inspection.get('summary');summary=summary if isinstance(summary,dict) else {}
    bindings=inspection.get('bindings');bindings=bindings if isinstance(bindings,dict) else {}
    def recorded(value):return value if isinstance(value,str) and value else '未记录'
    received=inspection.get('inspection_received_at')
    local_record=(received if isinstance(received,str) and received
        and inspection.get('receipt_authority')=='LOCAL_FILE_INSPECTION_NOT_PROVIDER_RECEIPT'
        and bindings.get('local_received_at')==received else '未记录或本地检查记录不一致')
    time_section='<h2>时间声明与本机检查记录</h2>'+table([
        {'时点':'完整行情原件声明的可用时间范围','记录值':recorded(summary.get('available_at_min'))+' 至 '+recorded(summary.get('available_at_max')),
         '如何理解':'available_at：用户声明，未独立核验；显示标准化后的时间，保留时区含义。范围来自完整原件，不限于所选研究子区间。'},
        {'时点':'本次本机检查记录时间','记录值':local_record,
         '如何理解':'来自本机时钟，不是历史接收时间、供应商回执或可信时间戳；不能证明当年已经收到这些数据。'},
        {'时点':'接收时间处理规则','记录值':('如原件提供 ingested_at，会校验格式；标准化行使用本次本机检查时间。' if summary.get('ingestion_time_policy')=='CLIENT_INGESTED_AT_REPLACED_BY_LOCAL_INSPECTION_TIME' else '未记录该处理规则。'),
         '如何理解':'不据此认证文件中的历史接收声明；原件字节及其摘要不因标准化而改写。'}])
    time_section+='<p>即使检查通过，也仅表示声明满足本次格式、顺序及一致性约束，不证明时间声明真实，不证明已排除未来函数。文件摘要绑定内容，不认证来源或时间；以上时间差不能直接解释为供应商延迟。缺失记录不以当前时间补齐，历史回填不增加真实前向观察天数。</p>'
    config=report['configuration']
    selection_section=('<h2>选股范围与对照含义</h2><p>每次选股最多 '+escape(config.get('top_n','未记录'))+' 只（top_n），不是总持仓数量上限。'
        '代码排序等额策略（equal_weight）从决策时点数据可用且合格的证券中按代码升序选择；'
        '动量策略按过去 '+escape(config.get('lookback','未记录'))+' 个交易日收益排序，同分按代码升序。'
        '资金、整手、流动性及买卖限制会影响实际数量和权重；旧仓卖出受阻时，实际持仓可能超过本次选股数量。'
        '现金策略不买入。</p><p>同配置等额选股对照仅将策略替换为 equal_weight，复用本次选股数量、持有周期、止损、费用与撮合参数。'
        '它不是全股票池买入持有，也不是市场指数；仍按退出规则卖出，后续信号可能再买入，不持续调仓至等权。</p>')
    endings=[]
    for label,key in [('本次策略','result'),('现金对照','cash_baseline'),('同配置等额选股对照','equal_weight_baseline')]:
        curve=report[key].get('equity_curve')
        last=curve[-1] if isinstance(curve,list) and curve and isinstance(curve[-1],dict) else {}
        def terminal_value(field):
            value=last.get(field)
            return value if value is not None and value!='' else '未记录'
        stale=last.get('stale_valuations')
        stale_text=('、'.join(stale) if stale else '引擎未标记（不表示持仓可变现）') if isinstance(stale,list) and all(isinstance(s,str) for s in stale) else '未记录'
        endings.append({'对照':label,'期末日期':terminal_value('date'),'模型现金（元）':terminal_value('cash'),
            '持仓估值（元）':terminal_value('market_value'),'期末账面权益（元）':terminal_value('equity'),
            '引擎标记的旧价证券':stale_text})
    terminal_section=('<h2>期末现金与未卖出持仓</h2><p>期末账面权益＝模型现金＋持仓估值；累计收益率＝期末账面权益÷初始资金−1。'
        '收益包含尚未卖出持仓的估值变化，不是清仓后现金或可提现金额。模型不强制平仓，未扣除尚未发生的卖出税费及成交价差；'
        '将来成交还受停牌、涨跌停与流动性等限制。即使期末空仓，模型现金也不是实际账户资金。</p>'
        +table(endings)+'<p>各行直接读取该策略或对照自己的最后一条净值记录，不模拟清仓，不重算指标。'
        '旧价标记只描述引擎使用的价格日期，不证明价格真实或可成交；缺失字段显示“未记录”，不推算为零。</p>')
    window_section=''
    if report.get('research_window') is not None:
        w=report['research_window']
        window_section='<h2>本次研究区间：不是完整原件的连续收益</h2>'+table([{
            '原件开始':w['source_start_date'],'原件结束':w['source_end_date'],
            '选定开始（含）':w['start_date'],'选定结束（含）':w['end_date'],
            '原件行数（含修订）':w['source_rows_including_revisions'],
            '参与研究行数（含修订）':w['selected_rows_including_revisions'],
            '区间外行数（含修订）':w['excluded_rows_including_revisions']}])
        window_section+='<p>完整原件仍经检查并保留摘要。策略及全部对照从同一配置资金、零持仓和零应收开始，不继承区间前登记权益，不使用区间前行情热身。分段报告不能拼接为长期收益；事后择窗存在选择偏差。区间内公司行为仍拒绝，未计算分红税。</p><h3>区间外公司行为标记（仅原件声明）</h3>'
        window_section+=table([{'日期':r['date'],'证券':r['symbol'],'标记':r['company_action'],'修订':r['revision'],'声明可用时点':r['available_at']} for r in w['excluded_action_markers']])
    reasons={'MISSING_BAR':'执行日缺少行情','SUSPENDED_OR_NO_VOLUME':'交易状态不允许该方向或成交量为零',
        'RISK_WARNING':'风险警示限制买入','UNVERIFIED_PRICE_LIMIT_RULES':'缺少可核验涨跌停规则',
        'LIMIT_UP':'买入价触及涨停限制','LIMIT_DOWN':'卖出价触及跌停限制',
        'VOLUME_CASH_OR_T1':'成交量、资金或可卖持仓约束','PARTIAL_FILL_RESIDUAL':'部分成交后的剩余数量',
        'QUARANTINED_OR_MISSING_FEATURE_WINDOW':'特征窗口缺失或被隔离','INVALID_EXECUTION_PRICE':'执行价格无效'}
    blocked=report['result'].get('blocked_events')
    blocked_section='<h2>未成交与受限事件</h2><p>此表为引擎记录的限制事件，可能包含同一意向的多次或部分成交记录；不是唯一订单数，也不是全部风险清单。</p>'
    if blocked is None:blocked_section+='<p>旧报告未提供限制事件字段，不能据此认定没有受限交易。</p>'
    else:blocked_section+=table([{'日期':row.get('date','未提供'),'决策日期':row.get('decision_date','未提供'),
        '证券':row.get('symbol','未提供'),'方向':row.get('side','未提供'),'请求股数':row.get('requested_quantity','未提供'),
        '已成交股数':row.get('filled_quantity','未提供'),'原因代码':row.get('reason','未提供'),
        '原因说明':reasons.get(row.get('reason'),'其他限制，核对原始原因代码')} for row in blocked])
    details=escape(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
    return '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>本地研究报告</title><style>body{font:16px/1.6 system-ui,sans-serif;max-width:1100px;margin:32px auto;padding:0 20px;color:#182538;background:#f7f9fc}h1,h2{line-height:1.3}.notice{padding:18px;background:#fff3cf;border-left:5px solid #a56a00}.scroll{overflow:auto}table{border-collapse:collapse;background:white;width:100%;font-size:14px}th,td{text-align:left;padding:9px;border:1px solid #d4dce6;white-space:nowrap}pre{white-space:pre-wrap;overflow-wrap:anywhere}code{overflow-wrap:anywhere}summary{cursor:pointer}</style></head><body>
<h1>'''+title+'''</h1><p class="notice">'''+escape(notice)+'''前向观察：0 天；未创建模拟账户；真实行情与实盘均关闭。模拟成交不是实际订单，结果不能证明市场收益。<br><strong>撮合限制：</strong>'''+escape(EXECUTION_ESTIMATE_NOTICE)+'''</p>
<h2>研究参数</h2>'''+table([report['configuration']])+window_section+fee_section+assumptions_section+time_section+selection_section+terminal_section+'''<h2>策略与对照</h2><p>收益、回撤等比率按小数展示（0.01 表示 1%）。指标为模型计算值；费用与撮合假设、完整字段定义见文末报告。</p>'''+table(metrics)+'''<h2>每日净值</h2>'''+table(report['result']['equity_curve'])+'''<h2>模拟成交</h2>'''+table(report['result']['trades'])+blocked_section+'''<h2>限制与来源声明</h2><ul>'''+warnings+'''</ul><p>结果摘要：<code>'''+escape(report['result_sha256'])+'''</code>。摘要用于核对内容，不证明数据许可或防回滚。</p><details><summary>完整机器可读报告与证据</summary><pre>'''+details+'''</pre></details></body></html>'''


def write_new(path, report):
    from .workbench_writer import require_owner, owner_session, WriterUnavailable
    path=Path(path);require_owner(path.parent)
    opening_owner=owner_session(path.parent)
    def check_owner():
        require_owner(path.parent)
        if owner_session(path.parent)!=opening_owner:raise WriterUnavailable('REPORT_OWNER_CHANGED')
    encoded=render(report).encode('utf-8')
    if len(encoded)>32*1024*1024:raise ValueError('REPORT_SIZE_LIMIT')
    check_owner()
    fd,temporary=tempfile.mkstemp(prefix='.offline-report-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as handle:
            handle.write(encoded);handle.flush();os.fsync(handle.fileno())
        check_owner()
        os.link(temporary,path)  # Existing files and symlinks are never replaced.
    finally:Path(temporary).unlink(missing_ok=True)
