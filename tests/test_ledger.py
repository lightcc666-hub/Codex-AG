"""Hand-calculated shadow-ledger golden cases, independent of internal fee helpers."""
import sqlite3
import tempfile
from cont55_retained_temp import TemporaryDirectory
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.core import database, init_core
from apps.api.ledger import DB_NAME, router


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.path = Path(self.directory.name)
        init_core(self.path)
        app = FastAPI()
        app.state.var_dir = self.path
        app.include_router(router, prefix='/api/v1')
        self.client = TestClient(app)
        self.account = self.post('/accounts', {'name': '黄金账户', 'initial_cash': '100000.00'})
        self.account_id = self.account['id']

    def tearDown(self):
        self.client.close()
        self.directory.cleanup()

    def post(self, path, body):
        response = self.client.post('/api/v1' + path, json=body)
        self.assertLess(response.status_code, 300, response.text)
        return response.json()

    def get(self, path):
        response = self.client.get('/api/v1' + path)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def state(self, **query):
        suffix = '?' + '&'.join(f'{key}={value}' for key, value in query.items()) if query else ''
        return self.get('/accounts/' + self.account_id + suffix)

    def order(self, **overrides):
        body = {'symbol': '600000.SH', 'side': 'BUY', 'quantity': 1000, 'price': '10.00', 'trade_date': '2026-09-28'}
        body.update(overrides)
        return self.post('/accounts/' + self.account_id + '/orders', body)

    def fill(self, order, execution_id, **overrides):
        body = {'execution_id': execution_id, 'quantity': order['quantity'], 'price': order['price'], 'trade_date': order['trade_date']}
        body.update(overrides)
        return self.post('/orders/' + order['id'] + '/fills', body)

    def assert_replay(self):
        replay = self.get('/accounts/' + self.account_id + '/replay')
        self.assertEqual(replay['status'], 'MATCH')
        self.assertTrue(replay['chain_valid'])

    def test_cash_lots_tax_and_fifo_golden(self):
        buy = self.order()
        self.assertEqual(self.state()['frozen_cash'], '10005.00')
        self.fill(buy, 'a', quantity=400, price='9.90')
        state = self.state()
        self.assertEqual((state['cash'], state['frozen_cash'], state['available_cash']), ('96035.00', '6000.00', '90035.00'))
        self.fill(buy, 'b', quantity=600)
        self.assertEqual(self.state()['cash'], '90035.00')
        self.assertEqual(self.state()['positions'][0]['cost'], '9965.00')
        sell = self.order(side='SELL', quantity=500, price='11.00', trade_date='2026-09-29')
        result = self.fill(sell, 'c')
        self.assertEqual(result['fill']['commission'], '5.00')
        self.assertEqual(result['fill']['stamp_tax'], '2.75')
        self.assertEqual(result['fill']['realized_pnl'], '527.25')
        state = self.state()
        self.assertEqual(state['cash'], '95527.25')
        self.assertEqual(state['positions'][0]['quantity'], 500)
        self.assertEqual(state['positions'][0]['cost'], '5000.00')
        self.assert_replay()

    def test_minimum_commission_once_and_partial_cancel(self):
        buy = self.order(quantity=1000)
        self.fill(buy, 'a', quantity=100)
        self.fill(buy, 'b', quantity=100)
        cancelled = self.post('/orders/' + buy['id'] + '/cancel', {})
        self.assertEqual(cancelled['commission'], '5.00')
        self.assertEqual(cancelled['filled_quantity'], 200)
        self.assertEqual(cancelled['status'], 'CANCELLED')
        self.assertEqual((self.state()['cash'], self.state()['frozen_cash']), ('97995.00', '0.00'))
        self.assert_replay()

    def test_commission_crossing_minimum_at_cumulative_order_level(self):
        buy = self.order(quantity=5000)
        first = self.fill(buy, 'a', quantity=100)
        second = self.fill(buy, 'b', quantity=4900)
        self.assertEqual(first['fill']['commission'], '5.00')
        self.assertEqual(second['fill']['commission'], '10.00')
        self.assertEqual(second['order']['commission'], '15.00')
        self.assertEqual(self.state()['cash'], '49985.00')
        self.assert_replay()

    def test_t_plus_one_frozen_lots_and_no_double_sell(self):
        buy = self.order()
        self.fill(buy, 'a')
        rejected = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': '600000.SH', 'side': 'SELL', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'})
        self.assertEqual(rejected.status_code, 409)
        sell = self.order(side='SELL', quantity=600, trade_date='2026-09-29')
        self.assertEqual(self.state()['positions'][0]['frozen_quantity'], 600)
        other = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': '600000.SH', 'side': 'SELL', 'quantity': 500, 'price': '10.00', 'trade_date': '2026-09-29'})
        self.assertEqual(other.status_code, 409)
        self.fill(sell, 'b', quantity=200)
        self.assertEqual(self.state()['positions'][0]['frozen_quantity'], 400)
        self.post('/orders/' + sell['id'] + '/cancel', {})
        self.assertEqual(self.state()['positions'][0]['sellable_quantity'], 800)
        self.assert_replay()

    def test_yesterday_lots_sell_today_buys_remain_locked(self):
        yesterday = self.order()
        self.fill(yesterday, 'a')
        today = self.order(quantity=500, trade_date='2026-09-29')
        self.fill(today, 'b')
        position = self.state()['positions'][0]
        self.assertEqual((position['quantity'], position['sellable_quantity'], position['today_buy_quantity']), (1500, 1000, 500))
        sell = self.order(side='SELL', quantity=1000, trade_date='2026-09-29')
        self.fill(sell, 'c')
        self.assertEqual((self.state()['positions'][0]['quantity'], self.state()['positions'][0]['sellable_quantity']), (500, 0))
        self.assert_replay()

    def test_permanent_client_id_and_execution_deduplication(self):
        buy = self.order(client_order_id='permanent-order')
        self.assertEqual(self.order(client_order_id='permanent-order')['id'], buy['id'])
        conflict = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': '600000.SH', 'side': 'BUY', 'quantity': 2000, 'price': '10.00', 'trade_date': '2026-09-28', 'client_order_id': 'permanent-order'})
        self.assertEqual(conflict.status_code, 409)
        self.fill(buy, 'permanent-execution')
        for _ in range(10):
            self.assertTrue(self.fill(buy, 'permanent-execution')['duplicate'])
        self.assertEqual(self.state()['cash'], '89995.00')
        conflict = self.client.post('/api/v1/orders/' + buy['id'] + '/fills', json={
            'execution_id': 'permanent-execution', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'})
        self.assertEqual(conflict.status_code, 409)
        self.assert_replay()

    def test_execution_id_cannot_be_reused_for_another_order(self):
        one = self.order(quantity=100)
        two = self.order(quantity=100)
        self.fill(one, 'globally-unique-in-account')
        conflict = self.client.post('/api/v1/orders/' + two['id'] + '/fills', json={
            'execution_id': 'globally-unique-in-account', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'})
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(self.state()['positions'][0]['quantity'], 100)

    def test_stop_preserves_fill_cancel_query_and_reconciliation(self):
        buy = self.order(quantity=200)
        with database(self.path) as c:
            c.execute('UPDATE runtime_controls SET stopped=1')
        blocked = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': '600000.SH', 'side': 'BUY', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'})
        self.assertEqual(blocked.status_code, 409)
        self.fill(buy, 'stopped-fill', quantity=100)
        self.post('/orders/' + buy['id'] + '/cancel', {})
        check = self.post('/accounts/' + self.account_id + '/reconciliations', {
            'cash': '98995.00', 'positions': [{'symbol': '600000.SH', 'quantity': 100}]})
        self.assertEqual(check['status'], 'MATCH')
        self.assert_replay()

    def test_reconciliation_restriction_persists_until_matching_check(self):
        bad = self.post('/accounts/' + self.account_id + '/reconciliations', {'cash': '99999.99', 'positions': []})
        self.assertEqual(bad['status'], 'MISMATCH')
        self.assertTrue(self.state()['restricted'])
        with database(self.path) as c:
            c.execute('UPDATE runtime_controls SET stopped=0')
        self.assertTrue(self.state()['restricted'])
        blocked = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': '600000.SH', 'side': 'BUY', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'})
        self.assertEqual(blocked.status_code, 409)
        good = self.post('/accounts/' + self.account_id + '/reconciliations', {'cash': '100000.00', 'positions': []})
        self.assertEqual(good['status'], 'MATCH')
        self.assertFalse(self.state()['restricted'])
        self.order()
        self.assertEqual(len(self.get('/accounts/' + self.account_id + '/reconciliations')['items']), 2)

    def test_invalid_money_live_mode_quantities_and_market_codes(self):
        for price in ('NaN', 'Infinity', '-1', '0', '0.001', '1e10000'):
            response = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
                'symbol': '600000.SH', 'side': 'BUY', 'quantity': 100, 'price': price, 'trade_date': '2026-09-28'})
            self.assertEqual(response.status_code, 422, price)
        for quantity in (1.5, True, '100', 0, -100):
            response = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
                'symbol': '600000.SH', 'side': 'BUY', 'quantity': quantity, 'price': '10.00', 'trade_date': '2026-09-28'})
            self.assertEqual(response.status_code, 422, str(quantity))
        self.assertEqual(self.client.post('/api/v1/accounts', json={'name': 'live', 'environment': 'live', 'initial_cash': '10.00'}).status_code, 422)
        self.assertEqual(self.client.post('/api/v1/accounts', json={'name': 'float', 'initial_cash': 10.0}).status_code, 422)

    def test_stale_future_weekend_and_regressing_dates_rejected(self):
        base = {'symbol': '600000.SH', 'side': 'BUY', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'}
        for quote in ('2000-01-01T00:00:00Z', '2099-01-01T00:00:00+00:00'):
            response = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={**base, 'quote_time': quote})
            self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={**base, 'trade_date': '2026-09-27'}).status_code, 422)
        self.order(trade_date='2026-09-29')
        self.assertEqual(self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json=base).status_code, 409)
        self.assertEqual(self.client.get('/api/v1/accounts/' + self.account_id + '?as_of=2026-09-28').status_code, 409)

    def test_overspend_includes_full_minimum_commission(self):
        self.account_id = self.post('/accounts', {'name': 'small', 'initial_cash': '1000.00'})['id']
        response = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': '600000.SH', 'side': 'BUY', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.state()['frozen_cash'], '0.00')

    def test_concurrent_cash_reservations_cannot_overspend(self):
        self.account_id = self.post('/accounts', {'name': 'parallel', 'initial_cash': '1500.00'})['id']
        def create(_):
            return self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
                'symbol': '600000.SH', 'side': 'BUY', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(create, [1, 2])), [201, 409])
        self.assertEqual(self.state()['available_cash'], '495.00')
        self.assert_replay()

    def test_fills_respect_limit_and_remaining_quantity(self):
        buy = self.order(quantity=100)
        for body in ({'quantity': 200, 'price': '10.00'}, {'quantity': 100, 'price': '10.01'}):
            response = self.client.post('/api/v1/orders/' + buy['id'] + '/fills', json={
                'execution_id': 'bad-fill', 'trade_date': '2026-09-28', **body})
            self.assertEqual(response.status_code, 409)
        self.assertEqual(self.state()['cash'], '100000.00')
        self.post('/orders/' + buy['id'] + '/cancel', {})
        response = self.client.post('/api/v1/orders/' + buy['id'] + '/fills', json={
            'execution_id': 'after-cancel', 'quantity': 100, 'price': '10.00', 'trade_date': '2026-09-28'})
        self.assertEqual(response.status_code, 409)
        self.assert_replay()

    def test_odd_lot_remainder_must_sell_in_full(self):
        buy = self.order(quantity=100)
        self.fill(buy, 'partial-odd', quantity=55)
        self.post('/orders/' + buy['id'] + '/cancel', {})
        response = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': '600000.SH', 'side': 'SELL', 'quantity': 50, 'price': '10.00', 'trade_date': '2026-09-29'})
        self.assertEqual(response.status_code, 422)
        sell = self.order(side='SELL', quantity=55, trade_date='2026-09-29')
        self.fill(sell, 'odd-exit')
        self.assertEqual(self.state()['positions'], [])
        self.assertEqual(self.state()['cash'], '99989.72')
        self.assert_replay()

    def test_symbol_aliases_share_permanent_identity_and_position(self):
        first = self.order(symbol='SH.600000', client_order_id='aliases')
        same = self.order(symbol='600000.SH', client_order_id='aliases')
        self.assertEqual(first['id'], same['id'])
        self.assertEqual(first['symbol'], 'SH.600000')
        self.fill(first, 'alias-fill')
        self.assertEqual(self.state()['positions'][0]['symbol'], 'SH.600000')
        check = self.post('/accounts/' + self.account_id + '/reconciliations', {
            'cash': '89995.00', 'positions': [{'symbol': '600000.SH', 'quantity': 1000}]})
        self.assertEqual(check['status'], 'MATCH')

    def test_amount_range_returns_structured_error(self):
        response = self.client.post('/api/v1/accounts/' + self.account_id + '/orders', json={
            'symbol': 'SH.600000', 'side': 'BUY', 'quantity': 100000000,
            'price': '1000000000000.00', 'trade_date': '2026-09-28'})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'AMOUNT_LIMIT')

    def test_events_append_only_and_database_reopens(self):
        buy = self.order()
        self.fill(buy, 'one')
        connection = sqlite3.connect(self.path / DB_NAME)
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute("UPDATE ledger_events SET cash_delta=0")
        connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute('DELETE FROM ledger_events')
        connection.close()
        init_core(self.path)
        self.assertEqual(self.state()['cash'], '89995.00')
        self.assertEqual(self.state()['positions'][0]['sellable_quantity'], 0)
        self.assert_replay()

    def test_reconciliation_checks_optional_frozen_and_sellable_fields(self):
        buy = self.order()
        result = self.post('/accounts/' + self.account_id + '/reconciliations', {
            'cash': '100000.00', 'frozen_cash': '0.00', 'available_cash': '100000.00', 'positions': []})
        self.assertEqual(result['status'], 'MISMATCH')
        self.assertEqual(len(result['differences']), 2)
        self.post('/orders/' + buy['id'] + '/cancel', {})
        self.assertTrue(self.state()['restricted'])


if __name__ == '__main__':
    unittest.main()
