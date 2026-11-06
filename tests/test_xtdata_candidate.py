import copy
import pytest
from apps.api.xtdata_candidate import inspect_candidate,FIELDS,FACTORS

def run(change=None):
    calls=[]
    def load(plan):
        calls.append(copy.deepcopy(plan));method=plan['method']
        if method=='get_trading_calendar':value=['2026-01-05']
        elif method=='get_market_data':
            assert plan['kwargs']['fill_data'] is False and plan['kwargs']['dividend_type']=='none'
            value=[{'symbol':'600000.SH','date':'2026-01-05','open':'10','high':'11','low':'9','close':'10','volume':100,'amount':'1000','suspendFlag':0}]
        else:value=[{'date':'2026-01-05',**{k:'0' for k in FACTORS},'gugai':0,'dr':'1'}]
        return change(method,value) if change else value
    return inspect_candidate(load_fixture=load,synthetic=True,symbols=['600000.SH'],start_date='2026-01-05',end_date='2026-01-05'),calls

def test_default_never_calls_loader():
    assert inspect_candidate(load_fixture=lambda _:pytest.fail('called'))['errors']==['CANDIDATE_DISABLED']

def test_bounded_readonly_plans_and_no_publication():
    r,calls=run();assert r['fixture_checks_passed']
    assert [p['method'] for p in calls]==['get_trading_calendar','get_market_data','get_divid_factors']
    assert r['diagnostic_rows'][0]['symbol']=='SH.600000'
    assert r['diagnostic_rows'][0]['available_at'] is None
    assert r['publishable_rows']==[] and r['effective_day_increment']==0
    assert not r['license_authorized'] and not r['live_enabled'] and r['real_shadow_start']=='BLOCKED'

@pytest.mark.parametrize('field,value',[('volume','NaN'),('volume',True),('amount','0'),('suspendFlag',2),('suspendFlag',1),('high','8'),('available_at','2026-01-05T15:00:00+08:00')])
def test_invalid_or_invented_bar_metadata(field,value):
    def change(method,rows):
        if method=='get_market_data':rows[0][field]=value
        return rows
    r,_=run(change);assert not r['fixture_checks_passed'] and not r['diagnostic_rows']

def test_suspended_zero_is_diagnostic_only_not_filled_trade():
    def change(method,rows):
        if method=='get_market_data':rows[0].update(suspendFlag=1,volume=0,amount='0')
        return rows
    r,_=run(change);assert r['fixture_checks_passed'] and r['publishable_rows']==[]

@pytest.mark.parametrize('target',['get_market_data','get_trading_calendar'])
def test_missing_data_not_filled(target):
    r,_=run(lambda m,v:[] if m==target else v);assert not r['fixture_checks_passed']

def test_conflicting_dates_and_factor_metadata_rejected():
    for target in ('get_trading_calendar','get_market_data','get_divid_factors'):
        r,_=run(lambda m,v:v+v if m==target else v);assert not r['fixture_checks_passed']
    r,_=run(lambda m,v:[{**v[0],'available_at':'invented'}] if m=='get_divid_factors' else v)
    assert not r['fixture_checks_passed']

def test_callback_failure_is_sanitized_and_cannot_mutate_saved_plan():
    def broken(p):p['method']='trade';raise RuntimeError('sensitive detail')
    r=inspect_candidate(load_fixture=broken,synthetic=True,symbols=['600000.SH'],start_date='2026-01-05',end_date='2026-01-05')
    assert r['errors']==['FIXTURE_LOADER_FAILED'] and r['plans'][0]['method']=='get_trading_calendar'
