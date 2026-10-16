"""Pure causal adjustment goldens, distinct from raw holdings/cash performance."""
import copy,math
from decimal import Decimal
import pytest
from apps.api.core import digest
from apps.api.portfolio_actions import ActionVersion
from apps.api.research_adjustments import build_adjustment_context,adjusted_window,adjusted_label
from tests.test_portfolio_actions import setup

def fixture():
    args,actions,_=setup();canonical=ActionVersion.model_validate(actions).model_dump(mode='json');key='published-actions-1'
    factors=[]
    for action in canonical['actions']:
        multiplier='1' if action['action_type']=='CASH_DIVIDEND' else str(1+Decimal(action['share_ratio']))
        factors.append({'action_id':action['action_id'],'revision':1,'known_at':action['available_at'],'action_version_id':key,'action_sha256':digest(action),'supersedes_revision':None,'share_multiplier':multiplier,'cash_per_old_share':action['cash_per_share']})
    view={'id':'adjustment-view-1','version':1,'synthetic':True,'method':'CAUSAL_TOTAL_RETURN_V1','coverage_available_at':'2025-01-01T00:00:00+08:00','coverage':canonical['coverage'],'action_versions':[{'version_id':key,'version_sha256':digest(canonical)}],'factors':factors}
    axis=sorted({r['date'] for r in args[3]});rows=[r for r in args[3] if '2025-01-03'<=r['date']<='2025-01-07']
    return rows,view,{key:canonical},axis

def call(rows,view,versions,axis,cutoff='2025-01-07T23:59:59+08:00'):
    return adjusted_window(rows,view,versions,decision_time=cutoff,session_dates=axis)

def test_cash_bonus_chain_neutral_raw_prices_untouched():
    rows,view,versions,axis=fixture();before=copy.deepcopy(rows)
    result=call(rows,view,versions,axis)
    assert list(map(Decimal,result['research_closes']))==[1,1,1]
    assert result['return_type']=='GROSS_ENTITLEMENT_REINVESTED_CHAIN'
    assert list(map(Decimal,result['volumes_current_share_units']))==[125000,125000,100000]
    assert rows==before and [r['close'] for r in rows]==['12.00','10.00','8.00']
    label=adjusted_label(rows,view,versions,label_available_at='2025-01-07T23:59:59+08:00',session_dates=axis)
    assert Decimal(label['gross_return'])==0 and label['log_return']==0
    assert Decimal(label['ending_share_quantity'])==Decimal('1.25') and Decimal(label['gross_cash_entitlement'])==2

def test_reinvestment_feature_differs_from_cash_retained_label():
    rows,view,versions,axis=fixture();versions['published-actions-1']['actions']=versions['published-actions-1']['actions'][:1]
    view['factors']=view['factors'][:1];view['action_versions'][0]['version_sha256']=digest(versions['published-actions-1'])
    rows[-1].update(open='11.00',close='11.00',high='12.00',low='10.00')
    result=call(rows,view,versions,axis)
    assert Decimal(result['research_closes'][-1])==Decimal('1.1')
    label=adjusted_label(rows,view,versions,label_available_at='2025-01-07T23:59:59+08:00',session_dates=axis)
    assert abs(Decimal(label['gross_return'])-Decimal(1)/Decimal(12))<Decimal('1e-27')
    assert label['label_return_type']=='BUY_HOLD_GROSS_CASH_RETAINED'

def test_same_ex_dividend_and_bonus_apply_once():
    rows,view,versions,axis=fixture();action=versions['published-actions-1']['actions'][1]
    action.update(record_date='2025-01-03',ex_date='2025-01-06');view['factors'][1]['action_sha256']=digest(action)
    view['action_versions'][0]['version_sha256']=digest(versions['published-actions-1'])
    rows=rows[:2];rows[-1].update(open='8.00',close='8.00',high='9.00',low='7.00')
    result=call(rows,view,versions,axis)
    assert Decimal(result['step_gross_returns'][0])==1

def test_entry_on_ex_open_gets_no_earlier_cash_entitlement():
    rows,view,versions,axis=fixture();versions['published-actions-1']['actions']=versions['published-actions-1']['actions'][:1];view['factors']=view['factors'][:1];view['action_versions'][0]['version_sha256']=digest(versions['published-actions-1'])
    rows=rows[1:];rows[-1].update(open='11.00',close='11.00',high='12.00',low='10.00')
    result=adjusted_label(rows,view,versions,label_available_at='2025-01-07T23:59:59+08:00',session_dates=axis)
    assert Decimal(result['gross_return'])==Decimal('.1') and Decimal(result['gross_cash_entitlement'])==0

def test_future_revision_preserves_effective_window_and_hash():
    rows,view,versions,axis=fixture();original=call(rows,view,versions,axis)
    corrected=copy.deepcopy(versions['published-actions-1']);corrected['version']=2;corrected['id']='later-version'
    action=corrected['actions'][0];action.update(cash_per_share='3',available_at='2025-01-08T12:00:00+08:00')
    key='published-actions-2';versions[key]=corrected;view['action_versions'].append({'version_id':key,'version_sha256':digest(corrected)})
    view['version']=2;view['id']='adjustment-view-2';view['factors'].append({**view['factors'][0],'revision':2,'known_at':'2025-01-08T12:00:00+08:00','supersedes_revision':1,'action_version_id':key,'action_sha256':digest(action),'cash_per_old_share':'3'})
    assert call(rows,view,versions,axis)==original
    updated=call(rows,view,versions,axis,'2025-01-08T23:59:59+08:00')
    assert updated['effective_sha256']!=original['effective_sha256'] and Decimal(updated['research_closes'][-1])>1

@pytest.mark.parametrize('bad',['missing','unknown','factor_value','late','raw_marker','record_gap','purpose'])
def test_missing_or_ambiguous_adjustment_never_defaults_one(bad):
    rows,view,versions,axis=fixture()
    if bad=='missing':view['factors']=view['factors'][1:]
    if bad=='unknown':view['coverage'][0]['status']='UNKNOWN'
    if bad=='factor_value':view['factors'][0]['cash_per_old_share']='0'
    if bad=='late':view['factors'][0]['known_at']='2025-01-08T12:00:00+08:00'
    if bad=='raw_marker':
        versions['published-actions-1']['actions']=[];view['factors']=[];view['action_versions'][0]['version_sha256']=digest(versions['published-actions-1']);rows[1]['company_action']='DIVIDEND'
    if bad=='record_gap':
        action=versions['published-actions-1']['actions'][0];action['record_date']='2025-01-02';view['factors'][0]['action_sha256']=digest(action);view['action_versions'][0]['version_sha256']=digest(versions['published-actions-1'])
    if bad=='purpose':rows[0]['price_type']='adjusted'
    with pytest.raises(Exception):call(rows,view,versions,axis)

def test_reused_context_and_raw_revision_select_at_each_cutoff():
    rows,view,versions,axis=fixture();context=build_adjustment_context(view,versions)
    original=call(rows,context,{},axis)
    changed={**rows[0],'revision':2,'close':'13.00','high':'14.00','available_at':'2025-01-08T12:00:00+08:00'}
    assert call(rows+[changed],context,{},axis)==original
    later=call(rows+[changed],context,{},axis,'2025-01-08T23:59:59+08:00')
    assert later['effective_sha256']!=original['effective_sha256']
