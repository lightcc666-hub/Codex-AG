"""Independent arithmetic goldens: hand-derived two-session diagnostic metrics."""
from decimal import Decimal
import unittest

from apps.api.research_metrics import evaluate_research_metrics

SPEC = dict(frequency='DAILY_SESSION', periods_per_year=2,
            annualization_method='GEOMETRIC_PERIOD_COUNT', volatility_scaling='SQRT_PERIODS',
            minimum_observations=2)


def points(*returns):
    return [{'date': f'2026-01-{i+5:02d}', 'daily_return': value} for i, value in enumerate(returns)]


def evaluation(*returns):
    return {'status': 'EXACT', 'strict_drawdown_eligible': True,
            'unit_nav_points': points(*returns), 'total_return': '999999'}


class IndependentMetricGoldens(unittest.TestCase):
    def equal_decimal(self, metric, expected):
        self.assertEqual(metric['status'], 'AVAILABLE_DIAGNOSTIC')
        self.assertLess(abs(Decimal(metric['value'])-Decimal(expected)), Decimal('1e-25'))

    def test_loss_from_equal_up_down_returns_and_sample_not_population_variance(self):
        # 1.1 * .9 = .99; deviations ±.1, sample variance .02;
        # registered two sessions/year: annual SD sqrt(.02)*sqrt(2)=.2.
        report = evaluate_research_metrics(evaluation('.1', '-.1'), SPEC, points('0', '0'))
        m = report['metrics']
        self.equal_decimal(m['annualized_return'], '-.01')
        self.equal_decimal(m['annualized_volatility'], '.2')
        self.equal_decimal(m['sample_volatility'], Decimal('.02').sqrt())
        self.equal_decimal(m['information_ratio'], '0')
        self.equal_decimal(m['excess_return_difference'], '-.01')
        self.assertEqual(report['decision'], 'INCONCLUSIVE')

    def test_relative_wealth_ratio_is_distinct_from_return_difference(self):
        # wealth 1.2 versus 1.1: difference .1, ratio 1/11.
        # active [.1,0], mean .05, sample TE sqrt(.005), annual TE .1, IR 1.
        report = evaluate_research_metrics(evaluation('.2', '0'), SPEC, points('.1', '0'))
        m = report['metrics']
        self.equal_decimal(m['excess_return_difference'], '.1')
        self.equal_decimal(m['excess_return_ratio'], Decimal(1)/11)
        self.equal_decimal(m['annualized_tracking_error'], '.1')
        self.equal_decimal(m['information_ratio'], '1')
        self.equal_decimal(m['active_return_mean'], '.05')

    def test_constant_positive_active_return_does_not_create_infinite_ir(self):
        report = evaluate_research_metrics(evaluation('.1', '.1'), SPEC, points('0', '0'))
        m = report['metrics']
        self.equal_decimal(m['tracking_error'], '0')
        self.assertIsNone(m['information_ratio']['value'])
        self.assertEqual(m['information_ratio']['reason'], 'ZERO_DENOMINATOR')

    def test_spec_absence_or_preregistered_minimum_never_infers_defaults(self):
        missing = evaluate_research_metrics(evaluation('.1', '.1'))
        short = evaluate_research_metrics(evaluation('.1', '.1'), {**SPEC, 'minimum_observations': 3})
        for report, reason in [(missing, 'NOT_REGISTERED'), (short, 'INSUFFICIENT_SAMPLE')]:
            self.assertTrue(all(x['value'] is None and x['reason'] == reason for x in report['metrics'].values()))

    def test_benchmark_alignment_failure_does_not_erase_own_diagnostics(self):
        baseline = points('0', '0')
        baseline[-1]['date'] = '2026-01-07'
        report = evaluate_research_metrics(evaluation('.1', '-.1'), SPEC, baseline)
        self.equal_decimal(report['metrics']['annualized_return'], '-.01')
        self.assertEqual(report['metrics']['information_ratio']['reason'], 'SESSION_AXES_DIFFER')

    def test_real_ledger_initial_close_is_not_counted_as_return_period(self):
        from tests.test_walkforward_portfolio_engine import setup, run
        args, actions, flows, batches = setup()
        result = run(args, actions, flows, batches)
        self.assertEqual(result['report']['valuation_checkpoints'][0]['date'], '2025-01-02')
        self.assertEqual([p['date'] for p in result['evaluation']['unit_nav_points']],
                         ['2025-01-03', '2025-01-06', '2025-01-07', '2025-01-08'])
        metrics = evaluate_research_metrics(result['evaluation'], {**SPEC, 'periods_per_year': 4})['metrics']
        self.assertEqual(metrics['annualized_return']['sample_size'], 4)
        # Four full close-to-close sessions, cash10005 less fee5 at flat prices.
        self.equal_decimal(metrics['annualized_return'], Decimal(10000)/Decimal(10005)-1)

    def test_nonexact_and_duplicate_session_inputs_fail_closed(self):
        nonexact = evaluation('.1', '.1')
        nonexact['strict_drawdown_eligible'] = False
        duplicate = evaluation('.1', '.1')
        duplicate['unit_nav_points'][1]['date'] = duplicate['unit_nav_points'][0]['date']
        for data, reason in [(nonexact, 'NONEXACT_LEDGER_EVALUATION'), (duplicate, 'INVALID_RETURN_SERIES')]:
            report = evaluate_research_metrics(data, SPEC, points('0', '0'))
            self.assertTrue(all(x['value'] is None and x['reason'] == reason for x in report['metrics'].values()))


if __name__ == '__main__':
    unittest.main()
