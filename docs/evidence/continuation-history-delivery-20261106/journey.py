import sys,json,hashlib
from pathlib import Path
root=Path('/workspace/history-research-install-fc7ee98d-20261106');sys.path.insert(0,str(root))
from apps.api.history_declarations import generate
from apps.api.history_research_ui import HistoryFlow,compute,open_completed_report,error_message
from apps.api.sample_inspection import SampleCheckFailed,sample_error_message
folder=Path(__file__).parent/'journey';folder.mkdir();inputs=folder/'inputs';inputs.mkdir()
example=root/'examples/offline-research';rows=json.loads((example/'sample.json').read_bytes())
for row in rows:row.update(limit_up_price='10000',limit_down_price='0.01',company_action='NONE',price_type='raw',trade_status='TRADING')
reference=json.loads((example/'reference.json').read_bytes());reference.update(synthetic=False,provenance='manual_declaration',license='Self authored artificial acceptance input, not provider data')
(inputs/'行情.json').write_text(json.dumps(rows),encoding='utf-8');(inputs/'参考.json').write_text(json.dumps(reference),encoding='utf-8');(inputs/'许可.txt').write_text('Self authored artificial fixture. Local sample checks and research test permitted. Not real data or provider authorization.')
base={'sample':str(inputs/'行情.json'),'reference':str(inputs/'参考.json'),'license':str(inputs/'许可.txt'),'output_directory':str(folder/'新声明'),'source_id':'fresh-install-artificial-fixture','format':'json','volume':'shares','amount':'CNY','valid_from':'2020-01-01T00:00:00+08:00','valid_until':'2099-01-01T00:00:00+08:00','sample_check_confirmed':True,'local_research_confirmed':True}
result=generate(base)
form={k:base[k] for k in ('sample','reference','license')};form.update(declaration=result['declaration'],permission=result['permission'],output=str(folder/'中文 研究报告.html'),name='全新安装人工样例',strategy='equal_weight',initial_cash='100000.00',holding_days=5,confirmed=True)
flow=HistoryFlow();prepared=flow.begin(form);report=compute(prepared);receipt=flow.finish(prepared,report)
assert not report['license_authorized'] and report['effective_forward_days']==0
opened=[];open_completed_report(receipt,opener=lambda uri:opened.append(uri) or True)
assert opened==[Path(form['output']).as_uri()]
before=Path(form['output']).read_bytes()
try:flow.begin(form);raise AssertionError('overwrite accepted')
except ValueError as exc:assert str(exc)=='OUTPUT_EXISTS'
assert before==Path(form['output']).read_bytes()
cancelled={**form,'output':str(folder/'cancelled.html')};prepared=flow.begin(cancelled);flow.cancel();assert flow.finish(prepared,compute(prepared))['status']=='CANCELLED';assert not Path(cancelled['output']).exists()
# Bad CSV path produces actionable bounded diagnostics, not raw source content.
(inputs/'bad.csv').write_text('symbol;date\nSH.600000;2024-01-01\n')
try:generate({**base,'sample':str(inputs/'bad.csv'),'format':'csv','output_directory':str(folder/'坏声明')});raise AssertionError('bad format accepted')
except SampleCheckFailed as exc:
 assert 'MISSING_FIELDS' in exc.codes
 message=sample_error_message(exc);assert '逗号' in message
assert not (folder/'坏声明').exists()
changed=folder/'changed.html';changed.write_bytes(b'changed synthetic test only')
try:open_completed_report({**receipt,'path':str(changed)},opener=lambda uri:opened.append(uri) or True);raise AssertionError('modified file opened')
except ValueError as exc:assert str(exc)=='REPORT_CHANGED'
assert len(opened)==1
summary={'source_install':str(root),'fixture_origin':'HAND_AUTHORED_ARTIFICIAL_TEST_NOT_VENDOR_DATA','sessions':len(report['result']['equity_curve']),'simulated_trades':len(report['result']['trades']),'report':receipt,'generated_declarations':result,'bad_csv_message':message,'cancelled_export_created':False,'existing_report_unchanged':True,'report_opening':'INJECTED_OPENER_ONLY_NO_BROWSER','native_windows_verified':False}
Path(__file__).with_name('journey-result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'sessions':summary['sessions'],'trades':summary['simulated_trades'],'status':'PASSED'},ensure_ascii=False))
