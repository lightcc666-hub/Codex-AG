"""Self-authored actual API timing evidence; no provider or real observations."""
import copy
from decimal import Decimal

from apps.api.core import digest
from apps.api.portfolio_engine import aware
from test_cont50_data_continuity import ok
from test_paper_virtual import setup, session, day_input, advance, read


def test_report_separates_model_close_from_receipt_cutoff_and_processing(client, monkeypatch):
    plan, source, bars = setup(client, monkeypatch); s = ok(session(client, plan))
    first = ok(advance(client, plan, s, day_input(client, monkeypatch, source, bars, '2025-01-07')))
    body = day_input(client, monkeypatch, source, bars, '2025-01-08'); body['expected_previous_id'] = first['id']
    second = ok(advance(client, plan, s, body)); report = second['content']['report']
    contract = report['timing_contract']
    assert contract['schema'] == 'paper-virtual-timing-v1'
    assert contract['actual_execution_proven'] is False and contract['real_forward_day_credit'] == 0
    assert '全日成交量' in contract['disclosure_zh'] and '不是实际成交' in contract['disclosure_zh']
    daily = report['daily_input_timing'][-1]
    assert daily['run_id'] == body['run_id']
    assert daily['material_proof_sha256'] == digest(second['content']['material_proof'])
    assert daily['use'] == 'RETROSPECTIVE_FILL_AND_VALUATION_NO_NEW_SIGNAL'
    assert daily['receipts'] == second['content']['material_proof']['daily_check']['receipts']
    for fill in report['fills']:
        timing = fill['timing_evidence']
        assert timing['kind'] == 'DAILY_CLOSE_PRICE_REFERENCE_NOT_ACTUAL_EXECUTION'
        assert timing['actual_execution_at'] is None
        assert timing['modelled_execution_at'] == fill['execution_time'] == '2025-01-08T15:00:00+08:00'
        assert aware(timing['input_row']['declared_available_at']) == aware('2025-01-08T15:05:00+08:00')
        assert aware(timing['input_row']['server_received_at']) == aware('2025-01-08T15:06:00+08:00')
        assert aware(timing['input_row']['effective_available_at']) == aware('2025-01-08T15:06:00+08:00')
        assert aware(timing['input_cutoff_at']) == aware(fill['recorded_at_cutoff']) == aware('2025-01-08T18:00:00+08:00')
        assert timing['evaluation_requested_at'] == '2025-01-08T18:03:00+08:00'
        assert timing['decision_asof'] == '2025-01-07T18:03:00+08:00'
        assert timing['input_available_after_modelled_execution'] is True
        assert timing['day_evidence_sha256'] == digest(daily)
    assert second['content']['report_sha256'] == digest(report)
    assert report['daily_input_timing'][:1] == first['content']['report']['daily_input_timing']
    assert report['metrics']['total_fees_cny'] == '10.00'
    assert report['metrics']['final_nav_cny'] == '10000.00'


def test_later_prices_change_estimate_not_frozen_signal_or_published_prefix(client, monkeypatch):
    plan, source, bars = setup(client, monkeypatch); s = ok(session(client, plan))
    first = ok(advance(client, plan, s, day_input(client, monkeypatch, source, bars, '2025-01-07')))
    changed = copy.deepcopy(bars)
    for row in changed:
        if row['date'] == '2025-01-08':
            row.update(open='9.50', high='9.50', low='9.50', close='9.50', amount=str(Decimal('9.50') * row['volume']))
    body = day_input(client, monkeypatch, source, changed, '2025-01-08'); body['expected_previous_id'] = first['id']
    second = ok(advance(client, plan, s, body))
    assert second['content']['economic_target'] == first['content']['economic_target']
    assert [o['reference_price_cny'] for o in second['content']['economic_target']['orders']] == ['10.00', '10.00']
    assert [o['quantity'] for o in second['content']['economic_target']['orders']] == [500, 500]
    report = second['content']['report']
    assert [f['price_cny'] for f in report['fills']] == ['9.50', '9.50']
    assert second['content']['reconciliation']['cash_cents'] == 50000
    assert second['content']['reconciliation']['nav_cents'] == 1000000
    assert read(client, plan, s)['days'][0]['content'] == first['content']
    third_body = day_input(client, monkeypatch, source, changed, '2025-01-09'); third_body['expected_previous_id'] = second['id']
    third = ok(advance(client, plan, s, third_body))['content']['report']
    assert third['fills'] == report['fills']
    assert third['daily_input_timing'][:2] == report['daily_input_timing']
    assert third['ledger'] == report['ledger']
    assert all(f['timing_evidence']['evaluation_requested_at'].startswith('2025-01-08') for f in third['fills'])
