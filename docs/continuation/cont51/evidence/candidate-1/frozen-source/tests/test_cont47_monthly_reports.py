"""Manual accounting expectations, independent of the lifecycle reducer."""
from apps.api.ledger_monthly_reports import calculate_valuation


def account(cash='1000.00',liabilities='0.00',receivables='0.00',positions=None,rights=None):
    return {'account':{'cash':cash,'frozen_cash':'200.00','receivables_cny':receivables,
                       'liabilities_cny':liabilities,'positions':positions or [],'unsettled_positions':rights or []}}


def test_confirmed_expense_settlement_does_not_charge_twice():
    confirmed=calculate_valuation(account(liabilities='100.00'),[])
    settled=calculate_valuation(account(cash='900.00'),[])
    assert confirmed['net_asset_value_cny']==settled['net_asset_value_cny']=='900.00'
    assert confirmed['frozen_cash_included_cny']=='200.00'


def test_undelivered_shares_in_value_once_and_reference_cost_not_nav():
    snap=account(positions=[{'symbol':'SH.600000','quantity':1000,'unsettled_quantity':20,'reference_cost_cny':'-1000.00'}],
                 rights=[{'symbol':'SH.600000','quantity':20}])
    v=calculate_valuation(snap,[{'symbol':'SH.600000','price_cny':'9.00','status':'STALE'}])
    assert v['market_value_cny']=='9180.00'
    assert v['net_asset_value_cny']=='10180.00'
    assert v['shares_including_undelivered_rights']=={'SH.600000':1020}
    assert v['stale_symbols']==['SH.600000']
    assert v['qualified_net_asset_value_cny'] is None
    assert v['valuation_status']=='STALE_ESTIMATE_ONLY'


def test_missing_rights_price_is_unknown_not_zero():
    v=calculate_valuation(account(rights=[{'symbol':'SH.600000','quantity':20}]),[])
    assert v['net_asset_value_cny'] is None
    assert v['market_value_cny'] is None
    assert v['missing_prices']==['SH.600000']


def test_cash_dividend_tax_is_once_at_recognition():
    recognized=calculate_valuation(account(receivables='100.00',liabilities='20.00'),[])
    paid=calculate_valuation(account(cash='1080.00'),[])
    assert recognized['net_asset_value_cny']==paid['net_asset_value_cny']=='1080.00'


def test_declared_month_chain_compounds_without_summing_returns():
    from apps.api.ledger_monthly_reports import calculate_period
    sessions=['2026-09-30','2026-10-01','2026-10-02','2026-10-05','2026-11-02']
    previous=None
    for day,value in zip(sessions[:4],['2000.00','2200.00','1980.00','1980.00']):
        payload={'account_id':'manual-golden','month':day[:7],'as_of':day,
                 'ledger_bundle':{'snapshot':{'protocol':{'session_dates':sessions},'ledger_events':[]}},
                 'valuation':{'qualified_net_asset_value_cny':value},'previous_report':previous}
        previous={'snapshot':payload,'expected_sha256':'0'*64}
    result=calculate_period(payload)
    assert result['monthly_return']=='-0.010000000000'
    assert result['maximum_drawdown']=='0.100000000000'
    assert result['completeness']=='COMPLETE_DECLARED_MONTH'
    assert [d['net_return'] for d in result['daily_returns']]==['0.100000000000','-0.100000000000','0.000000000000']
    payload['valuation']['qualified_net_asset_value_cny']=None
    stale=calculate_period(payload)
    assert stale['monthly_return'] is None
    assert 'VALUATION_UNKNOWN_OR_STALE' in stale['unknown_reasons']
