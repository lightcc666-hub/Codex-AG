"""Passive human-readable export of the existing synthetic research result."""
import html
import json
import os
from pathlib import Path
import tempfile
from .core import digest

EXECUTION_ESTIMATE_NOTICE = '本报告使用次交易日开盘价加减滑点及事后全日成交量上限估算模拟成交；不能证明开盘流动性、实际成交或前向执行表现。信号时点校验不等于撮合输入在开盘时全部可得。'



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
    labels={'transfer_fee':'过户费计算额（元）','transfer_fee_charged':'额外扣收过户费（元）','transfer_fee_treatment':'过户费处理','fee_model':'费用模型','commission':'配置佣金（元）','stamp_tax':'卖出印花税（元）','initial_cash':'初始现金（元）','final_equity':'期末权益（元）','total_return':'累计收益率','max_drawdown':'最大回撤','annualized_return':'年化收益率','annualized_volatility':'年化波动率','sharpe':'夏普比率','turnover':'换手率','total_fees':'费用合计（元）','trade_count':'模拟成交笔数','win_rate':'正收益日占比','annualization_days':'年化交易日假设','date':'日期','equity':'权益（元）','cash':'现金（元）','nav':'净值','drawdown':'回撤','symbol':'证券代码','side':'方向','quantity':'数量（股）','price':'价格（元）','fee':'费用（元）','name':'名称','strategy':'策略'}
    def escape(value):return html.escape(str(value),quote=True)
    def table(rows):
        if not rows:return '<p>无记录</p>'
        columns=list(rows[0])
        return '<div class="scroll"><table><thead><tr>'+''.join('<th scope="col">'+escape(labels.get(c,c))+'</th>' for c in columns)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(row.get(c,''))+'</td>' for c in columns)+'</tr>' for row in rows)+'</tbody></table></div>'
    metrics=[]
    for label,key in [('本次策略','result'),('现金对照','cash_baseline'),('同股票池等权对照','equal_weight_baseline')]:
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
    details=escape(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
    return '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>本地研究报告</title><style>body{font:16px/1.6 system-ui,sans-serif;max-width:1100px;margin:32px auto;padding:0 20px;color:#182538;background:#f7f9fc}h1,h2{line-height:1.3}.notice{padding:18px;background:#fff3cf;border-left:5px solid #a56a00}.scroll{overflow:auto}table{border-collapse:collapse;background:white;width:100%;font-size:14px}th,td{text-align:left;padding:9px;border:1px solid #d4dce6;white-space:nowrap}pre{white-space:pre-wrap;overflow-wrap:anywhere}code{overflow-wrap:anywhere}summary{cursor:pointer}</style></head><body>
<h1>'''+title+'''</h1><p class="notice">'''+escape(notice)+'''前向观察：0 天；未创建模拟账户；真实行情与实盘均关闭。模拟成交不是实际订单，结果不能证明市场收益。<br><strong>撮合限制：</strong>'''+escape(EXECUTION_ESTIMATE_NOTICE)+'''</p>
<h2>研究参数</h2>'''+table([report['configuration']])+fee_section+'''<h2>策略与对照</h2><p>收益、回撤等比率按小数展示（0.01 表示 1%）。指标为模型计算值；费用与撮合假设、完整字段定义见文末报告。</p>'''+table(metrics)+'''<h2>每日净值</h2>'''+table(report['result']['equity_curve'])+'''<h2>模拟成交</h2>'''+table(report['result']['trades'])+'''<h2>限制与来源声明</h2><ul>'''+warnings+'''</ul><p>结果摘要：<code>'''+escape(report['result_sha256'])+'''</code>。摘要用于核对内容，不证明数据许可或防回滚。</p><details><summary>完整机器可读报告与证据</summary><pre>'''+details+'''</pre></details></body></html>'''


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
