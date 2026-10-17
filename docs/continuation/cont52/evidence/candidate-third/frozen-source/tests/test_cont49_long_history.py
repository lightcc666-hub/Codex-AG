"""Flat cross-month history and independent CLI acceptance, synthetic only."""
from datetime import date, timedelta
import json
from pathlib import Path
import subprocess
import sys
from test_portfolio_research import ok, post
from test_ledger_lifecycle import command
from test_cont49_valuation_independent import point, transfer, head


def test_45_sessions_cross_month_peak_and_flat_cli(client, tmp_path):
    days=[];day=date(2026,1,15)
    while len(days)<45:
        if day.weekday()<5:days.append(day.isoformat())
        day+=timedelta(days=1)
    aid=ok(client,'/accounts',{'name':'45 session declared synthetic','initial_cash':'100.00'})['id']
    command(client,aid,f'/accounts/{aid}/lifecycle-protocol',{
        'cost_method':'FIFO_CENTS_V1','transport':'LOCAL_ASYNC_SIMULATOR',
        'session_dates':days,'calendar_label':'synthetic not exchange calendar','synthetic':True})
    transfer(client,aid,days[0]);h=head(client,aid)
    policy=ok(client,f'/accounts/{aid}/period-report-policies',{
        'business_key':'long-policy','expected_head_sha256':h,'expected_policy_id':None,
        'enabled_periods':['DAILY','WEEKLY','MONTHLY'],'approximation_policy':'NONE',
        'effective_after_session':days[0],'source_evidence_sha256':'a'*64,'synthetic':True})
    points=[point('INITIAL',days[0],h,'1.00')]+[
        point('SESSION_END',d,h,'1.20' if i==1 else '0.98') for i,d in enumerate(days) if i]
    body={'business_key':'long-report','expected_head_sha256':h,'policy_id':policy['id'],
          'source_evidence_sha256':'b'*64,'synthetic':True,'approximation_policy':'NONE',
          'enabled_periods':['DAILY','WEEKLY','MONTHLY'],'points':points}
    value=ok(client,f'/accounts/{aid}/period-reports',body)
    calc=value['snapshot']['output']['calculation']
    assert calc['total_return']=='-0.010000000000'
    assert calc['maximum_drawdown']=='0.100000000000'
    assert len(calc['daily'])==44 and len(calc['periods']['monthly'])==3
    assert len(value['snapshot']['output']['derived_checkpoints'])==45
    assert value['snapshot']['authority']['live_authorized'] is False
    # Identical content with a new retry key keeps a single immutable report.
    assert ok(client,f'/accounts/{aid}/period-reports',dict(body,business_key='same-content'))==value
    history=client.get(f'/api/v1/accounts/{aid}/period-report-history/export')
    assert history.status_code==200,history.text
    export=history.json();assert len(export['snapshot']['reports'])==1
    path=tmp_path/'history.json';path.write_text(json.dumps(export))
    output=tmp_path/'cli-result.json'
    result=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/replay-account-bundle.py'),
                           str(path),'--expected-sha256',export['expected_sha256'],'--output',str(output)],
                          capture_output=True,text=True,timeout=30)
    (tmp_path/'cli.log').write_text(result.stdout+result.stderr)
    assert result.returncode==0,result.stderr
    assert json.loads(output.read_text())['status']=='VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY'

    export['canonical_snapshot_json'] += ' '
    bad=tmp_path/'bad-canonical.json';bad.write_text(json.dumps(export))
    rejected=tmp_path/'rejected-cli.json'
    failed=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/replay-account-bundle.py'),
                           str(bad),'--expected-sha256',export['expected_sha256'],'--output',str(rejected)],
                          capture_output=True,text=True,timeout=30)
    assert failed.returncode!=0 and not rejected.exists()
    assert 'canonical bytes differ' in failed.stderr
