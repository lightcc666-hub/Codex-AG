#!/usr/bin/env python3
"""本地声明文件研究 → 新JSON/HTML报告；不启动服务、队列或账户。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api.offline_research import research
from apps.api.sample_inspection import strict_json
spec = importlib.util.spec_from_file_location('offline_output_io', Path(__file__).with_name('paper-recovery-bundle.py'))
io = importlib.util.module_from_spec(spec); spec.loader.exec_module(io)


def read(path, limit):
    with Path(path).open('rb') as f:
        content = f.read(limit+1)
    if not 0 < len(content) <= limit:
        raise ValueError('INPUT_SIZE')
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('sample','reference','license-evidence','declaration','config'):
        parser.add_argument('--'+field)
    parser.add_argument('--output', required=True, help='新报告文件；不得已存在')
    parser.add_argument('--format', choices=('json','html'), default='json', help='html为无需服务或脚本的中文可读报告')
    parser.add_argument('--example', action='store_true', help='使用附带自编合成样本与固定研究参数，无需指定五个输入文件')
    parser.add_argument('--confirm-self-authored-research', action='store_true')
    parser.add_argument('--research-permission', help='独立的本地历史研究许可声明JSON；样本检查许可不能替代')
    parser.add_argument('--confirm-user-declared-history', action='store_true')
    args = parser.parse_args()
    try:
        if args.research_permission or args.confirm_user_declared_history:
            if not args.research_permission or not args.confirm_user_declared_history or args.example or args.confirm_self_authored_research:
                raise ValueError('HISTORICAL_PERMISSION_REQUIRED')
        fields = ('sample','reference','license_evidence','declaration','config')
        if args.example:
            if any(getattr(args, field) is not None for field in fields):
                raise ValueError('EXAMPLE_INPUT_CONFLICT')
            base = Path(__file__).resolve().parents[1] / 'examples/offline-research'
            for field, name in zip(fields, ('sample.json','reference.json','license.txt','declaration.json','config.json')):
                setattr(args, field, base / name)
        elif any(getattr(args, field) is None for field in fields):
            raise ValueError('RESEARCH_INPUTS_REQUIRED')
        if Path(args.output).exists() or Path(args.output).is_symlink():
            raise ValueError('OUTPUT_EXISTS')
        result = research(read(args.sample,5*1024*1024), read(args.reference,4*1024*1024),
            read(args.license_evidence,1024*1024), strict_json(read(args.declaration,65536)),
            strict_json(read(args.config,65536)),
            'USER_DECLARED_HISTORICAL_RESEARCH' if args.confirm_user_declared_history else 'SELF_AUTHORED_SYNTHETIC_RESEARCH' if args.confirm_self_authored_research else None,
            historical_permission=strict_json(read(args.research_permission,65536)) if args.research_permission else None)
        if len((json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()) > 16*1024*1024:
            raise ValueError('REPORT_SIZE_LIMIT')
        if args.format=='html':
            from apps.api.offline_report import write_new
            write_new(args.output,result)
        else:io.write_new(args.output,result)
        print(json.dumps({'status':'COMPLETED','result_sha256':result['result_sha256'],
                          'effective_forward_days':0,'live_enabled':False,
                          'message':('用户声明的历史研究已完成；许可未独立验证，不代表前向观察或实盘授权' if args.research_permission else '合成研究已完成；报告包含参数、净值、模拟成交与对照，不代表市场收益或前向观察'),
                          'sessions':len(result['result']['equity_curve']),
                          'research_window':({k:result['research_window'][k] for k in ('start_date','end_date','excluded_rows_including_revisions','continuous_full_source_return')} if result.get('research_window') else None),
                          'simulated_trades':len(result['result']['trades'])},ensure_ascii=False))
        return 0
    except Exception as exc:
        code = str(exc) if isinstance(exc,ValueError) else ''
        if not code.isupper() or len(code)>80:code = 'OFFLINE_RESEARCH_REJECTED'
        messages = {'HISTORICAL_PERMISSION_REQUIRED':'历史文件须提供独立研究许可声明并显式确认；不能与合成样本模式混用',
                    'HISTORICAL_LIMIT_PRICES_REQUIRED':'历史样本缺少明确涨跌停价格，当前模式拒绝估算',
                    'HISTORICAL_EXPLICIT_TRADING_BASIS_REQUIRED':'完整原件须明确交易状态、已知公司行为标记及原始价；所选区间须全部NONE，不能删除事件或修改标记绕过',
                    'HISTORICAL_PERMISSION_BINDING':'研究许可声明的来源或许可文件摘要不匹配',
                    'HISTORICAL_PERMISSION_EXPIRED_OR_NOT_YET_VALID':'研究许可声明当前未生效或已过期',
                    'OFFLINE_SAMPLE_REJECTED':'样本校验未通过；可先用 scripts/check-market-sample.py 查看具体校验错误',
                    'OUTPUT_EXISTS':'输出已存在，请选择新文件名；旧报告未覆盖',
                    'EXAMPLE_INPUT_CONFLICT':'附带样本模式不能同时指定输入文件；自定义研究请去掉 --example',
                    'RESEARCH_INPUTS_REQUIRED':'请使用 --example，或完整指定五个输入文件',
                    'RESEARCH_PERMISSION_REQUIRED':'请明确添加 --confirm-self-authored-research 确认本次合成研究'}
        from apps.api.sample_inspection import SampleCheckFailed, sample_error_message
        message = sample_error_message(exc) if isinstance(exc,SampleCheckFailed) else messages.get(code,'研究未完成；请保留错误码并核对输入、依赖及输出目录')
        if code.startswith('RESEARCH_WINDOW_'):
            from apps.api.history_research_ui import error_message
            message=error_message(exc)
        print(json.dumps({'status':'FAILED','error_code':code,'live_enabled':False,
                          'message':message},ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
