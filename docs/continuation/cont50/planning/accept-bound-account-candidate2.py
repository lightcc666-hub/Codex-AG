"""Standalone I4 acceptance, not run on import. Root schedules after backend.
Uses declared synthetic research fixture, real domain APIs and independent Decimal
cash/fees/FIFO calculations. No service, real quote, brokerage or order gateway.
"""
from pathlib import Path
import argparse
import datetime
from decimal import Decimal, ROUND_HALF_UP
import fcntl
import hashlib
import json
import sys
import traceback

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]


def money(value):
    return format(value.quantize(Decimal('.01'), rounding=ROUND_HALF_UP), '.2f')


def commission(gross):
    return max(Decimal('5.00'), (gross*Decimal('.0003')).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))


def save(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def main():
    assert __debug__, 'Optimized Python forbidden'
    sys.dont_write_bytecode=True
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--runtime', required=True, type=Path)
    args = parser.parse_args()
    out=args.out.absolute();runtime=args.runtime.absolute()
    assert not out.exists() and not runtime.exists(), 'Use new output and runtime paths'
    assert not out.is_relative_to(runtime) and not runtime.is_relative_to(out), 'Separate evidence and runtime roots'
    with open('/workspace/c48-verify.lock','a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        out.mkdir(parents=True,exist_ok=False)
        result={'status':'FAIL','scope':'SYNTHETIC_LOCAL_SIM_BOUND_FILL_PARTIAL_EXIT_MONTHLY',
                'started_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                'runtime':str(runtime),'live_enabled':False,'real_forward_days':0,
                'limits':['Not all CONT47 corporate-action/liability journeys',
                          'Single monthly point is not a period return',
                          'No Windows or real provider verification']}
        try:
            freeze_path=ROOT/'docs/continuation/cont50/planning/final-source-candidate2.json'
            assert hashlib.sha256(freeze_path.read_bytes()).hexdigest()=='b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb'
            frozen=json.loads(freeze_path.read_text())
            def check_source():
                assert hashlib.sha256(freeze_path.read_bytes()).hexdigest()=='b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb'
                for group in ('files','metadata_files','harness_files','package_input_files'):
                    for rel,expected in frozen[group].items():
                        assert hashlib.sha256((ROOT/rel).read_bytes()).hexdigest()==expected, rel
                import importlib.util
                spec=importlib.util.spec_from_file_location('candidate2_inventory',ROOT/'docs/continuation/cont50/evidence/final-runner-candidate2.py')
                module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
                assert module.snapshot()==frozen['files']
                assert module.package_input_map(ROOT)==frozen['package_input_files']
            check_source()
            result['source_sha256']=frozen['source_sha256']
            from fastapi.testclient import TestClient
            from apps.api.main import create_app
            from test_cont48_bindings import bound_input, register
            from test_portfolio_research import ok, post
            from test_ledger_lifecycle import command
            from apps.api.research_simulation_replay import verify_binding_bundle
            from apps.api.research_simulation_integration import verify_integration_bundle
            app=create_app(runtime)
            with TestClient(app) as client:
                client.headers['Authorization']='Bearer '+app.state.tokens['owner']
                aid,source,dataset=bound_input.__wrapped__(client,app)
                binding,_=register(client,aid,source)
                bid=binding['binding_id'];prefix=f'/accounts/{aid}'
                def get(path):
                    r=client.get('/api/v1'+path);assert r.status_code==200,r.text
                    return r.json()
                baseline=get(prefix+'/lifecycle')
                item=next(x for x in binding['binding']['items'] if x['side']=='BUY' and x['quantity']>=200)
                assert not baseline['positions'] and baseline['frozen_cash']=='0.00'
                cash0=Decimal(baseline['cash']);qty=item['quantity'];price=Decimal(item['reference_price_cny'])
                day=source['execution_session'];symbol=item['symbol']
                gross=price*qty;buy_fee=commission(gross)
                request={'target_item_id':item['target_item_id'],'business_key':'i4-bound-buy',
                         'expected_head_sha256':baseline['event_head_sha256'],'approval_confirmed':True}
                order=ok(client,prefix+f'/research-bindings/{bid}/applications',request)['order']
                assert order['quantity']==qty and order['price']==money(price)
                pending=get(prefix+'/lifecycle')
                assert pending['cash']==money(cash0) and pending['frozen_cash']==money(gross+buy_fee)
                command(client,aid,f"/orders/{order['id']}/simulator-dispatch",{'outcome':'ACK'})
                first_fee=commission(price*100)
                first_payload={'execution_id':'i4-buy-first','quantity':100,'price':money(price),'trade_date':day}
                first=ok(client,f"/orders/{order['id']}/fills",first_payload)
                assert first['fill']['commission']==money(first_fee) and first['fill']['stamp_tax']=='0.00'
                after_first=get(prefix+'/lifecycle')
                duplicate=ok(client,f"/orders/{order['id']}/fills",first_payload)
                assert duplicate['fill']['id']==first['fill']['id']
                assert get(prefix+'/lifecycle')==after_first
                second=ok(client,f"/orders/{order['id']}/fills",{'execution_id':'i4-buy-rest','quantity':qty-100,'price':money(price),'trade_date':day})
                assert second['fill']['commission']==money(buy_fee-first_fee)
                held=get(prefix+'/lifecycle');pos=next(x for x in held['positions'] if x['symbol']==symbol)
                assert held['cash']==money(cash0-gross-buy_fee) and held['frozen_cash']=='0.00'
                assert pos['quantity']==qty and pos['trade_cost_cny']==money(gross+buy_fee)
                protocol=binding['binding']['account_baseline']['snapshot']['protocol']
                next_day=next(d for d in protocol['session_dates'] if d>day)
                sale_price=price+Decimal('1.00');sale_gross=sale_price*100
                sale_fee=commission(sale_gross);stamp=(sale_gross*Decimal('.0005')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
                fifo_cost=price*100+first_fee
                realized=sale_gross-sale_fee-stamp-fifo_cost
                sell=ok(client,prefix+'/orders',{'symbol':symbol,'side':'SELL','quantity':100,'price':money(sale_price),
                         'trade_date':next_day,'client_order_id':'i4-explicit-partial-exit','reason':'独立合成验收：绑定买入后显式部分退出，非新研究目标'})
                command(client,aid,f"/orders/{sell['id']}/simulator-dispatch",{'outcome':'ACK'})
                sold=ok(client,f"/orders/{sell['id']}/fills",{'execution_id':'i4-sell','quantity':100,'price':money(sale_price),'trade_date':next_day})
                assert sold['fill']['commission']==money(sale_fee) and sold['fill']['stamp_tax']==money(stamp)
                assert sold['fill']['realized_pnl']==money(realized)
                current=get(prefix+'/lifecycle');remaining=qty-100
                expected_cash=cash0-gross-buy_fee+sale_gross-sale_fee-stamp
                expected_cost=gross+buy_fee-fifo_cost
                pos=next(x for x in current['positions'] if x['symbol']==symbol)
                assert current['cash']==money(expected_cash) and current['frozen_cash']=='0.00'
                assert pos['quantity']==remaining and pos['trade_cost_cny']==money(expected_cost)
                report=command(client,aid,prefix+'/monthly-reports',{'month':next_day[:7],'as_of':next_day,
                       'valuations':[{'symbol':symbol,'price_cny':money(sale_price),'valuation_time':next_day+'T15:00:00+08:00','status':'DECLARED_CURRENT'}],
                       'source_evidence_sha256':hashlib.sha256(b'CONT48 independently declared synthetic valuation').hexdigest(),'synthetic':True})
                value=report['snapshot']['valuation'];market=remaining*sale_price;nav=expected_cash+market
                assert value['market_value_cny']==money(market) and value['net_asset_value_cny']==money(nav)
                assert report['snapshot']['period']['monthly_return'] is None
                native=get(prefix+f'/research-bindings/{bid}/bundle')
                integrated=get(prefix+f'/research-bindings/{bid}/integration-bundle')
                a=verify_binding_bundle(native['snapshot'],native['expected_sha256'])
                b=verify_integration_bundle(integrated['snapshot'],integrated['expected_sha256'])
                assert a['application_count']==1 and b['current_authority_restored'] is False
                rows=integrated['snapshot']['reports']
                assert [r['report_kind'] for r in rows]==['RESEARCH','ACCOUNT_MONTHLY']
                assert rows[0]['id']==source['source']['report_id'] and rows[1]['id']==report['id']
                other=next(x for x in binding['binding']['items'] if x['target_item_id']!=item['target_item_id'])
                rejected=post(client,prefix+f'/research-bindings/{bid}/applications',{'target_item_id':other['target_item_id'],
                              'business_key':'i4-after-manual-exit','expected_head_sha256':get(prefix+'/lifecycle')['event_head_sha256'],'approval_confirmed':True})
                assert rejected.status_code==409 and 'SIMULATION_UNRELATED_ACCOUNT_CHANGE' in rejected.text
                save(out/'native-bundle.json',native);save(out/'integration-bundle.json',integrated)
                save(out/'monthly-report.json',report)
                save(out/'manual-golden.json',{'dataset_id':dataset['id'],'source':source,'binding_id':bid,'selected_target':item,
                    'initial_cash':money(cash0),'buy_gross':money(gross),'buy_commission':money(buy_fee),
                    'first_fill_commission':money(first_fee),'second_fill_commission':money(buy_fee-first_fee),
                    'sell_quantity':100,'sell_price':money(sale_price),'sell_commission':money(sale_fee),'stamp_tax':money(stamp),
                    'fifo_cost_sold':money(fifo_cost),'realized_pnl':money(realized),'remaining_quantity':remaining,
                    'remaining_trade_cost':money(expected_cost),'cash':money(expected_cash),'market_value':money(market),
                    'nav':money(nav),'monthly_return':None,'research_return_not_used_for_account_value':True})
                result.update(status='PASS',native_verification=a,integration_verification=b,duplicate_fill_no_change=True,
                              unrelated_account_change_blocks_new_consume=True)
            check_source()
        except BaseException as exc:
            result.update(status='FAIL',error_type=type(exc).__name__,error=str(exc))
            (out/'failure.log').write_text(traceback.format_exc())
            raise
        finally:
            result['finished_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
            save(out/'result.json',result)
            print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
