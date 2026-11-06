"""Explicitly artificial projected responses; no SDK, credentials or vendor I/O."""
import copy
import pytest
from apps.api.rqdata_candidate import inspect_candidate


def fixture_loader(plan):
    method, opts = plan['method'], plan['kwargs']
    if method == 'get_trading_dates': return ['2025-01-06','2025-01-07']
    if method == 'all_instruments':
        # An old-day member is absent on the next day: never use today's pool.
        return ['600000.XSHG'] if opts['date'] == '2025-01-06' else ['000001.XSHE']
    identifier = opts['order_book_ids'][0]
    if method == 'is_suspended': return {identifier:opts['start_date'] == '2025-01-07'}
    if method == 'is_st_stock': return {identifier:True}
    assert method == 'get_price'
    return [{'order_book_id':identifier,'date':opts['start_date'],'open':'10','high':'11','low':'9',
             'close':'10','volume':'1000','total_turnover':'10000','limit_up':'11','limit_down':'9'}]


def run(loader=fixture_loader, **kwargs):
    result = inspect_candidate(load_fixture=loader,synthetic=True,start_date='2025-01-06',end_date='2025-01-07',**kwargs)
    assert result['publishable_rows'] == [] and result['real_shadow_start'] == 'BLOCKED'
    assert result['real_data_authorization'] == 'UNVERIFIED' and result['effective_day_increment'] == 0
    assert result['provider_connected'] is False and result['live_permission'] is False
    return result


def test_default_and_non_synthetic_never_invoke_dependency():
    for args in ({},{'synthetic':False},{'synthetic':1}):
        result = inspect_candidate(load_fixture=lambda _:pytest.fail('disabled dependency invoked'),**args)
        assert result['errors'] == ['CANDIDATE_DISABLED'] and result['request_plan'] == []


def test_documented_request_parameters_and_lossless_candidate_fields():
    result = run(); assert result['candidate_checks_passed']
    rows = result['synthetic_projection']
    assert [r['symbol'] for r in rows] == ['SH.600000','SZ.000001']
    assert rows[0]['fields']['amount'] == '10000' and rows[0]['is_st'] is True
    assert all(r['available_at'] is None and r['units'] == 'UNVERIFIED_RAW_VALUES' for r in rows)
    assert result['excluded_rows'] == [{'symbol':'SZ.000001','date':'2025-01-07','reason':'SUSPENDED_VENDOR_FILL_NOT_EXECUTABLE'}]
    for p in result['request_plan']:
        if p['method']=='get_price':
            assert p['kwargs']['adjust_type']=='none' and p['kwargs']['skip_suspended'] is False
            assert p['kwargs']['frequency']=='1d' and p['kwargs']['expect_df'] is True
        if p['method']=='all_instruments': assert p['kwargs']['date'] in ('2025-01-06','2025-01-07')
    assert 'STOCK_UNITS_NOT_VERIFIED' in result['blocking_gates']


@pytest.mark.parametrize('fault',['duplicate_calendar','out_of_range','missing_st','string_st','duplicate_symbol',
    'unsupported_board','missing_bar','wrong_date','duplicate_bar','nan','fractional_volume','zero_amount',
    'bad_ohlc','unknown_unit_field','missing_limit','loader'])
def test_faults_clear_all_partial_rows(fault):
    def loader(plan):
        value = copy.deepcopy(fixture_loader(plan)); method = plan['method']
        if fault=='loader': raise RuntimeError('credential-like-private-exception-must-not-leak')
        if method=='get_trading_dates':
            if fault=='duplicate_calendar': value.append(value[-1])
            if fault=='out_of_range': value.append('2025-01-08')
        if method=='all_instruments':
            if fault=='duplicate_symbol': value.append(value[0])
            if fault=='unsupported_board': value=['688001.XSHG']
        if method=='is_st_stock':
            if fault=='missing_st': value={}
            if fault=='string_st': value={k:'False' for k in value}
        if method=='get_price' and plan['kwargs']['start_date']=='2025-01-07':
            if fault=='missing_bar': return []
            if fault=='duplicate_bar': value.append(copy.deepcopy(value[0]))
            if fault=='wrong_date': value[0]['date']='2025-01-06'
            if fault=='nan': value[0]['open']='NaN'
            if fault=='fractional_volume': value[0]['volume']='1.5'
            if fault=='zero_amount': value[0]['total_turnover']='0'
            if fault=='bad_ohlc': value[0]['high']='9'
            if fault=='unknown_unit_field': value[0]['volume_unit']='lots'
            if fault=='missing_limit': del value[0]['limit_up']
        return value
    result = run(loader)
    assert not result['candidate_checks_passed'] and result['synthetic_projection'] == []
    assert 'credential-like' not in str(result)


@pytest.mark.parametrize('kind',[ValueError,TypeError,KeyError,RuntimeError])
def test_loader_exceptions_never_echo_arbitrary_uppercase_text(kind):
    def loader(_): raise kind('PRIVATE_CREDENTIAL_CONTENT')
    result = run(loader)
    assert result['errors'] == ['FIXTURE_LOADER_FAILED']
    assert 'PRIVATE_CREDENTIAL_CONTENT' not in str(result)


def test_loader_cannot_rewrite_recorded_request_plan():
    def loader(plan):
        result=fixture_loader(plan)
        plan['kwargs'].clear()
        return result
    result=run(loader)
    assert result['candidate_checks_passed']
    assert result['request_plan'][0]['kwargs']['market']=='cn'


def test_documented_pre_default_and_volume_adjustment_are_never_inherited():
    adjustments=[]
    def fake_get_price(*, adjust_type='pre', **kwargs):
        adjustments.append(adjust_type)
        row=fixture_loader({'method':'get_price','kwargs':kwargs})[0]
        # Artificial split factor: defaults would halve raw volume.
        if adjust_type in ('pre','post'): row['volume']='500'
        return [row]
    def loader(plan):
        if plan['method']=='get_price': return fake_get_price(**plan['kwargs'])
        return fixture_loader(plan)
    result=run(loader)
    assert adjustments == ['none','none']
    assert result['candidate_checks_passed']
    assert all(row['fields']['volume']=='1000' for row in result['synthetic_projection'])


@pytest.mark.parametrize('field',['update_time','available_at'])
def test_update_status_cannot_supply_historical_first_availability(field):
    def loader(plan):
        value=fixture_loader(plan)
        if plan['method']=='get_price': value[0][field]='2025-01-06T15:01:00+08:00'
        return value
    result=run(loader)
    assert result['errors']==['BAR_FIELDS_INVALID']
    assert result['synthetic_projection']==[]
    assert 'LATEST_UPDATE_TIME_NOT_FIRST_AVAILABILITY' in result['blocking_gates']
    passed=run()
    assert all(plan['method']!='is_data_ready' for plan in passed['request_plan'])
    assert all(row['available_at'] is None for row in passed['synthetic_projection'])
