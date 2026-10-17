"""Hand-compounded TWR periods and real-observation exclusion accounting."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from apps.api.shadow_reports import ReportPolicy, build_period_report, build_shadow_review

POLICY = {'enabled_periods': ['DAILY', 'WEEKLY', 'MONTHLY'], 'timezone': 'Asia/Shanghai',
          'week_boundary': 'MONDAY', 'month_boundary': 'CALENDAR_MONTH', 'valuation_cutoff': '15:00:00',
          'benchmark_id': None, 'fee_basis': 'AFTER_COST', 'cashflow_method': 'SEGMENTED_TWR', 'delivery_scope': 'IN_APP'}
DAYS = ['2026-01-05', '2026-01-06', '2026-01-07']


def records(returns=('0.1', '-0.1', '0.02')):
    values = []
    for day, value in zip(DAYS, returns):
        values.append({'run_id': 'run:' + day, 'business_date': day, 'strategy_version': 'v1',
                       'status': 'SUCCEEDED', 'exclusion_reasons': ['SYNTHETIC_SOURCE'],
                       'result': {'status': 'COMPLETED', 'synthetic': True, 'mode': 'SYNTHETIC_SHADOW',
                                  'actual_decision_at': day + 'T14:00:00+08:00',
                                  'evaluation': {'status': 'EXACT', 'strict_drawdown_eligible': True,
                                      'unit_nav_points': [{'date': day, 'daily_return': value, 'valuation_status': 'CURRENT'}]},
                                  'report': {'nav': [{'date': day, 'nav_cny': '10000.00', 'cash_cny': '1000.00',
                                                     'valuation_status': 'CURRENT', 'stale_symbols': [], 'positions': []}],
                                             'fills': [], 'orders': [], 'ledger': []}}})
    return values


def report(rows=None, policy=POLICY, period='MONTHLY', as_of='2026-01-07T16:00:00+08:00', **kw):
    return build_period_report(records() if rows is None else rows, policy, period=period, as_of=as_of,
                               strategy_version='v1', version_start=kw.pop('version_start', '2026-01-01'),
                               expected_sessions=kw.pop('expected_sessions', DAYS), **kw)


def review(rows=None, **kw):
    return build_shadow_review(records() if rows is None else rows, strategy_version='v1',
                               version_start=kw.pop('version_start', '2026-01-01'),
                               expected_sessions=kw.pop('expected_sessions', DAYS),
                               as_of=kw.pop('as_of', '2026-01-07T16:00:00+08:00'), **kw)


def test_three_day_hand_compounding_with_no_trades_does_not_zero_holding_return():
    value = report()['content']
    # 1.10 * .90 * 1.02 = 1.0098, rather than simple sum .02.
    assert value['total_return'] == '0.0098'
    assert value['return_display_percent'] == '0.9800'
    assert value['max_drawdown'] == '0.1'
    assert value['sample_days'] == 3
    assert value['coverage_label'] == 'MONTH_TO_DATE'
    assert value['complete_for_elapsed_sessions'] is True
    assert value['full_period_complete'] is False
    assert value['benchmark']['relative_return'] is None


def test_cashflow_neutral_evaluator_return_used_instead_of_raw_nav_return():
    rows = records(('0', '0', '0'))
    rows[1]['result']['report']['nav'][0].update(nav_cny='20000.00', daily_return='1')
    rows[1]['result']['report']['ledger'] = [{'date': DAYS[1], 'kind': 'EXTERNAL_FLOW', 'amount_cents': 1000000}]
    result = report(rows)['content']
    assert result['total_return'] == '0'
    assert result['daily_records'][1]['ledger'][0]['amount_cents'] == 1000000


def test_daily_weekly_monthly_use_same_authoritative_series():
    assert report(period='WEEKLY')['content']['total_return'] == report()['content']['total_return']
    assert report(period='DAILY')['content']['total_return'] == '0.02'


def test_cumulative_fills_filtered_by_business_day_not_recounted():
    rows = records()
    fills = [{'date': day, 'fill_id': str(i), 'fee_cny': str(i + 1) + '.00'} for i, day in enumerate(DAYS)]
    for i, row in enumerate(rows):
        row['result']['report']['fills'] = deepcopy(fills[:i + 1])
    result = report(rows)['content']
    assert result['fees_cny'] == '6.00'
    assert [len(s['fills']) for s in result['daily_records']] == [1, 1, 1]


def test_missing_session_preserved_without_silent_zero():
    rows = records()
    result = report([rows[0], rows[2]])['content']
    assert result['missing_session_dates'] == [DAYS[1]]
    assert result['total_return'] is None
    assert result['complete_for_elapsed_sessions'] is False


def test_duplicate_business_day_is_not_double_counted():
    rows = records()
    rows.append({**deepcopy(rows[0]), 'run_id': 'duplicate'})
    result = report(rows)['content']
    assert result['total_return'] is None and result['fees_cny'] is None
    assert any('DUPLICATE_BUSINESS_DAY' in s['exclusion_reasons'] for s in result['daily_records'])


def test_stale_or_approximate_valuation_prevents_strict_aggregate():
    rows = records()
    rows[1]['result']['evaluation']['status'] = 'APPROXIMATE'
    rows[1]['result']['report']['nav'][0]['stale_symbols'] = ['000001']
    result = report(rows)['content']
    assert result['total_return'] is None and result['stale_valuation'] is True
    assert result['daily_records'][1]['daily_return'] == '-0.1'


def test_initial_await_next_session_is_unavailable_not_zero():
    rows = records()
    rows[0]['result'] = {'status': 'AWAIT_NEXT_SESSION', 'synthetic': True, 'mode': 'SYNTHETIC_SHADOW'}
    result = report(rows)['content']
    assert result['daily_records'][0]['daily_return'] is None
    assert result['total_return'] is None


def test_regeneration_same_closed_interval_has_stable_hash():
    a = report(as_of='2026-02-02T16:00:00+08:00', period_date='2026-01-01')
    b = report(as_of='2026-02-03T16:00:00+08:00', period_date='2026-01-01')
    assert a['content_sha256'] == b['content_sha256']
    assert a['generated_at'] != b['generated_at']
    corrected = records()
    corrected[0]['result']['evaluation']['unit_nav_points'][0]['daily_return'] = '.11'
    assert report(corrected, as_of='2026-02-03T16:00:00+08:00', period_date='2026-01-01')['content_sha256'] != b['content_sha256']


def test_disabling_weekly_does_not_mutate_previous_report():
    historical = report(period='WEEKLY')
    frozen = deepcopy(historical)
    policy = {**POLICY, 'enabled_periods': ['DAILY', 'MONTHLY']}
    assert report(policy=policy, period='WEEKLY') == {'status': 'DISABLED', 'period': 'WEEKLY', 'new_report_generated': False}
    assert historical == frozen


def test_cutoff_uses_shanghai_time_and_omits_unclosed_current_day():
    value = report(as_of='2026-01-07T06:59:59+00:00')['content']
    assert value['interval_end'] == '2026-01-06'
    assert value['total_return'] == '-0.01'
    assert value['sample_days'] == 2


def test_new_strategy_version_start_does_not_include_earlier_losses():
    rows = records()
    rows[0]['strategy_version'] = 'old'
    value = report(rows, version_start=DAYS[1])['content']
    assert value['sample_days'] == 2 and value['total_return'] == '-0.082'
    item = review(rows, version_start=DAYS[1])['content']
    assert item['excluded_other_versions_run_ids'] == ['run:' + DAYS[0]]
    assert rows[0]['result']['evaluation']['unit_nav_points'][0]['daily_return'] == '0.1'


def test_synthetic_backfill_and_historical_days_never_real_observations():
    rows = records()
    rows[0]['result']['mode'] = 'BACKFILL'
    rows[1]['result']['mode'] = 'HISTORICAL_RESEARCH'
    value = review(rows)['content']
    assert value['effective_real_observation_days'] == 0
    assert all(s['observation_exclusion_reasons'] for s in value['daily_records'])
    assert value['live_permission'] is False


def test_trusted_real_day_still_does_not_automatically_promote():
    rows = records()
    for row in rows:
        row.update(exclusion_reasons=[], real_forward_verified=True)
        row['result'].update(mode='SHADOW', synthetic=False)
    value = review(rows)['content']
    assert value['effective_real_observation_days'] == 3
    assert value['strategy_decision'] == 'INCONCLUSIVE'
    assert value['promotion_authorized'] is False


def test_late_or_unverified_real_records_keep_exclusion_reasons_and_event_links():
    rows = records()
    rows[0]['result'].update(mode='SHADOW', synthetic=False, actual_decision_at='2026-01-06T14:00:00+08:00')
    rows[0].update(real_forward_verified=True, exclusion_reasons=['DATA_LATE'], downtime_events=[{'id': 'stop1'}], recovery_events=[{'id': 'resume1'}])
    item = review(rows)['content']['daily_records'][0]
    assert 'DECISION_NOT_FORMED_ON_BUSINESS_DAY' in item['observation_exclusion_reasons']
    assert 'DATA_LATE' in item['observation_exclusion_reasons']
    assert item['downtime_events'] == [{'id': 'stop1'}] and item['recovery_events'] == [{'id': 'resume1'}]


@pytest.mark.parametrize('raw', ['NaN', 'Infinity', '-1', None, .1])
def test_invalid_return_fails_closed(raw):
    rows = records()
    rows[0]['result']['evaluation']['unit_nav_points'][0]['daily_return'] = raw
    assert report(rows)['content']['total_return'] is None


@pytest.mark.parametrize('change', [{'enabled_periods': ['DAILY', 'DAILY']}, {'timezone': 'UTC'},
                                    {'fee_basis': 'BEFORE_COST'}, {'delivery_scope': 'EMAIL'},
                                    {'valuation_cutoff': '15:00'}, {'valuation_cutoff': '15:00:00+08:00'},
                                    {'cashflow_method': 'RAW_NAV'}])
def test_policy_rejects_unsupported_reporting_semantics(change):
    with pytest.raises(ValidationError):
        ReportPolicy.model_validate({**POLICY, **change})


def test_input_unchanged_and_invalid_calendar_rejected():
    rows = records()
    original = deepcopy(rows)
    report(rows)
    review(rows)
    assert rows == original
    with pytest.raises(ValueError):
        report(expected_sessions=[DAYS[0], DAYS[0]])


def test_sixty_verified_days_are_only_minimum_not_admission():
    from datetime import date, timedelta
    rows = []
    days = [(date(2026, 1, 1) + timedelta(days=n)).isoformat() for n in range(60)]
    for day in days:
        row = deepcopy(records()[0])
        row.update(run_id='r:' + day, business_date=day, exclusion_reasons=[], real_forward_verified=True)
        row['result'].update(mode='SHADOW', synthetic=False, actual_decision_at=day + 'T14:00:00+08:00')
        row['result']['evaluation']['unit_nav_points'][0]['date'] = day
        row['result']['report']['nav'][0]['date'] = day
        rows.append(row)
    value = review(rows, expected_sessions=days, as_of=days[-1] + 'T16:00:00+08:00')['content']
    assert value['effective_real_observation_days'] == 60
    assert value['minimum_days_reached'] is True
    assert value['strategy_decision'] == 'INCONCLUSIVE'
    assert value['promotion_authorized'] is False and value['live_permission'] is False


def test_future_decision_time_cannot_count_before_actual_occurrence():
    rows = records()
    row = rows[-1]
    row.update(exclusion_reasons=[], real_forward_verified=True)
    row['result'].update(mode='SHADOW', synthetic=False, actual_decision_at=DAYS[-1] + 'T17:00:00+08:00')
    value = review(rows)['content']
    assert value['effective_real_observation_days'] == 0
    assert 'DECISION_AFTER_REVIEW_CUTOFF' in value['daily_records'][-1]['observation_exclusion_reasons']


@pytest.mark.parametrize(('container', 'field'), [
    ('record', 'actual_decision_at'), ('result', 'actual_decision_at'),
    ('record', 'completed_at'), ('result', 'completed_at'),
    ('record', 'decision_completed_at'), ('result', 'decision_completed_at'),
])
def test_same_day_future_publication_or_decision_masks_economic_evidence(container, field):
    rows = records()
    target = rows[-1] if container == 'record' else rows[-1]['result']
    target[field] = DAYS[-1] + 'T16:00:01+08:00'
    rows[-1]['result']['report']['fills'] = [{'date': DAYS[-1], 'fill_id': 'later', 'fee_cny': '5.00'}]
    value = report(rows)['content']
    assert value['total_return'] is None and value['fees_cny'] is None
    snapshot = value['daily_records'][-1]
    assert snapshot['run_id'] == rows[-1]['run_id']
    assert 'RESULT_AFTER_REPORT_CUTOFF' in snapshot['exclusion_reasons']
    assert snapshot['daily_return'] is None and snapshot['nav'] is None
    assert snapshot['fills'] == snapshot['orders'] == snapshot['ledger'] == []


def test_publication_exactly_at_cutoff_allowed_but_invalid_timestamp_unknown():
    rows = records()
    rows[-1]['completed_at'] = DAYS[-1] + 'T16:00:00+08:00'
    assert report(rows)['content']['total_return'] == '0.0098'
    rows[-1]['completed_at'] = 'not-a-time'
    result = report(rows)['content']
    assert result['total_return'] is None
    assert 'SOURCE_TIME_INVALID' in result['daily_records'][-1]['exclusion_reasons']


def test_backfill_created_later_than_business_day_can_be_reported_after_publication():
    rows = records()
    for row in rows:
        row['completed_at'] = '2026-02-02T15:30:00+08:00'
        row['result'].update(mode='BACKFILL', actual_decision_at='2026-02-02T15:00:00+08:00')
    result = report(rows, as_of='2026-02-02T16:00:00+08:00', period_date='2026-01-01')['content']
    assert result['total_return'] == '0.0098'
    assert review(rows, as_of='2026-02-02T16:00:00+08:00')['content']['effective_real_observation_days'] == 0


def test_future_completion_excluded_from_real_day_review_even_if_decision_occurred():
    rows = records()
    row = rows[-1]
    row.update(exclusion_reasons=[], real_forward_verified=True, completed_at=DAYS[-1] + 'T16:01:00+08:00')
    row['result'].update(mode='SHADOW', synthetic=False)
    result = review(rows)['content']
    assert result['effective_real_observation_days'] == 0
    assert 'RESULT_AFTER_REPORT_CUTOFF' in result['daily_records'][-1]['observation_exclusion_reasons']
