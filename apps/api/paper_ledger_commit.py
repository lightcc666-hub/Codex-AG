"""Internal synthetic calculation-to-ledger boundary; no approval or transport.

The existing paper_virtual_records DAY is the authoritative virtual ledger.
This module neither imports it into manual-shadow-v1 nor creates another ledger.
All fee assumptions are taken from the bound portfolio rules, never inferred.
"""
from pathlib import Path

from .core import digest
from .portfolio_engine import _context, _fees, _fee_state, aware, cents, money


class CalculationMismatch(ValueError):
    """Arithmetic inconsistency only; never an admission decision."""


def verify_fixed_entry_arithmetic(*, report, target_orders, symbols, initial,
        session_days, business_date, closes, rules_by_fill, reconciliation, has_previous):
    """Check existing cumulative BUY/HOLD arithmetic without source or storage I/O.

    Inputs are numbers/reports and already selected per-fill rule values, not
    trusted evidence. Rule/date/availability selection and all source, receipt,
    history and permission checks remain in the caller. This returns arithmetic
    totals only: it cannot authorize, create an account, commit or issue orders.
    The caller must retain each decision's own cutoff, not replace it with now.
    Fees still accumulate per stable logical order, including across dates;
    this is the existing contract, not a claim about broker commission policies.
    """
    def require(ok, code):
        if not ok:
            raise CalculationMismatch(code)

    try:
        require(len(symbols) == len(set(symbols)) == 2
                and 1 <= len(session_days) <= 10 and business_date in session_days
                and type(initial) is int and initial >= 0 and type(has_previous) is bool,
                'PAPER_LEDGER_RESULT_SHAPE')
        fills = report['fills']; events = report['ledger']; orders = report['orders']
        require(len(fills) <= len(symbols) * 10 and len(events) == len(fills) + 1
                and len(orders) <= len(symbols), 'PAPER_LEDGER_RESULT_SHAPE')
        require(len({o['order_id'] for o in orders}) == len(orders)
                and len({e['event_id'] for e in events}) == len(events)
                and len({f['fill_id'] for f in fills}) == len(fills), 'PAPER_LEDGER_DUPLICATE_ID')
        require(events[0]['event_type'] == 'INITIAL_CASH' and events[0]['symbol'] is None
                and events[0]['cash_delta_cents'] == initial and events[0]['quantity_delta'] == 0
                and events[0]['fee_components_cents'] == {}, 'PAPER_LEDGER_INITIAL_CASH')
        require(len(orders) == len(target_orders), 'PAPER_LEDGER_ORDER_BINDING')
        totals = {}; states = {}; fees_by_rule = []
        for order, economic in zip(orders, target_orders):
            require(all(order[k] == economic[k] for k in ('symbol', 'side', 'quantity'))
                    and order['symbol'] in symbols and order['side'] == 'BUY', 'PAPER_LEDGER_ORDER_BINDING')
            totals[order['order_id']] = {'quantity': 0, 'fees': 0}
            states[order['order_id']] = _fee_state()
        cash = initial; positions = dict.fromkeys(symbols, 0); charged = dict.fromkeys(('commission', 'stamp', 'transfer'), 0)
        expected_lots = []
        for fill, event in zip(fills, events[1:]):
            oid = fill['order_id']; symbol = fill['symbol']; quantity = fill['quantity']
            require(oid in totals and symbol in positions and fill['side'] == 'BUY'
                    and type(quantity) is int and quantity > 0, 'PAPER_LEDGER_FILL_BINDING')
            order = next(o for o in orders if o['order_id'] == oid)
            require(order['symbol'] == symbol and fill['date'] in session_days
                    and fill['date'] > session_days[0], 'PAPER_LEDGER_FILL_BINDING')
            price = cents(fill['price_cny']); notional = price * quantity
            require(price > 0 and cents(fill['notional_cny']) == notional, 'PAPER_LEDGER_NOTIONAL')
            rule = rules_by_fill[fill['fill_id']]
            require(fill['rule_id'] == rule.rule_id, 'PAPER_LEDGER_RULE_BINDING')
            fee, state = _fees(notional, rule, 'BUY', states[oid]); states[oid] = state
            total = sum(fee.values()); delta = -notional - total
            require(fill['fee_components'] == {k: money(v) for k, v in fee.items()}
                    and fill['fee_cny'] == money(total), 'PAPER_LEDGER_FEE_MISMATCH')
            require(event['event_type'] == 'SIMULATED_FILL' and event['event_id'] == fill['ledger_event_id']
                    and event['order_id'] == oid and event['symbol'] == symbol and event['date'] == fill['date']
                    and event['quantity_delta'] == quantity and event['cash_delta_cents'] == delta
                    and event['cash_delta_cny'] == money(delta) and event['fee_components_cents'] == fee,
                    'PAPER_LEDGER_EVENT_MISMATCH')
            cash += delta; positions[symbol] += quantity
            require(cash >= 0, 'PAPER_LEDGER_NEGATIVE_CASH')
            totals[oid]['quantity'] += quantity; totals[oid]['fees'] += total
            for key, value in fee.items(): charged[key] += value
            expected_lots.append((symbol, quantity, fill['date'], money(notional + total)))
            fees_by_rule.append({'fill_id': fill['fill_id'], 'rule_id': rule.rule_id,
                'rule_sha256': digest(rule.model_dump(mode='json')), 'date': fill['date'],
                'charged_cents': fee, 'transfer_fee_treatment': rule.transfer_fee_treatment})
        for order in orders:
            t = totals[order['order_id']]
            require(order['filled_quantity'] == t['quantity'] and order['remaining_quantity'] == order['quantity'] - t['quantity']
                    and order['remaining_quantity'] >= 0 and order['fee_cny'] == money(t['fees']),
                    'PAPER_LEDGER_ORDER_TOTAL_MISMATCH')
        lots = report['account_lots']
        require(len(lots) == len(expected_lots)
                and len({lot['lot_id'] for lot in lots}) == len(lots)
                and [(l['symbol'], l['remaining'], l['acquired_date'], l['reference_cost_cny']) for l in lots] == expected_lots
                and all(l['quantity'] == l['remaining'] for l in lots), 'PAPER_LEDGER_LOT_COST_MISMATCH')
        last = report['valuation_checkpoints'][-1]
        require(len(last['positions']) == len(symbols)
                and {p['symbol']: p['quantity'] for p in last['positions']} == positions,
                'PAPER_LEDGER_POSITION_MISMATCH')
        require(set(closes) == set(symbols) and all(p['mark_cents'] == closes[p['symbol']]
                    for p in last['positions']), 'PAPER_LEDGER_VALUATION_SOURCE')
        nav = cash + sum(p['quantity'] * p['mark_cents'] for p in last['positions'])
        require(last['cash_cents'] == cash and last['nav_cents'] == nav
                and last['receivable_cash_cents'] == 0 and last['receivable_shares'] == {}
                and reconciliation == {'status': 'EXACT_CENTS_AND_SHARES',
                    'cash_cents': cash, 'quantities': positions, 'nav_cents': nav}
                and report['metrics']['initial_nav_cny'] == money(initial)
                and report['metrics']['final_nav_cny'] == money(nav)
                and report['metrics']['total_fees_cny'] == money(sum(charged.values())),
                'PAPER_LEDGER_RECONCILIATION_MISMATCH')
        if has_previous:
            point = report['nav'][-1]
            require(report['metrics']['net_pnl_cny'] == money(nav - initial)
                    and point['date'] == business_date and point['cash_cny'] == money(cash)
                    and point['nav_cny'] == money(nav) and point['market_value_cny'] == money(nav - cash)
                    and point['receivable_cash_cny'] == '0.00' and point['receivable_shares'] == {}
                    and len(point['positions']) == sum(q > 0 for q in positions.values())
                    and {p['symbol']: p['total_qty'] for p in point['positions']} == {s:q for s,q in positions.items() if q}
                    and all(p['market_value_cny'] == money(positions[p['symbol']] * closes[p['symbol']])
                            for p in point['positions']), 'PAPER_LEDGER_NAV_MISMATCH')
        return {'fees_by_fill': fees_by_rule, 'charged_fee_components_cents': charged,
                'cash_cents': cash, 'quantities': positions, 'nav_cents': nav}
    except CalculationMismatch:
        raise
    except (KeyError, ValueError, TypeError, IndexError, AttributeError):
        raise CalculationMismatch('PAPER_LEDGER_CONTRACT_INVALID') from None


def build_contract(session, plan, records, reviewed, content):
    """Pure, bounded cents/share/fee verification of the server calculation."""
    from . import paper_virtual as virtual
    require = virtual.require
    try:
        spec = plan['content']['spec']; report = content['report']
        symbols = spec['symbols']; initial = cents(spec['initial_cash'])
        require(all(content.get(k) == v and type(content.get(k)) is type(v)
                    and session['content'].get(k) == v for k, v in virtual.LIMITS.items()),
                'PAPER_LEDGER_SYNTHETIC_ONLY')
        require(session['content']['strategy'] == 'FIXED_EQUAL_WEIGHT_ENTRY_THEN_HOLD_V1'
                and session['content']['no_rebalance_or_exit_or_external_flows'] is True,
                'PAPER_LEDGER_STRATEGY_UNSUPPORTED')
        require(content['report_sha256'] == digest(report), 'PAPER_LEDGER_REPORT_HASH')
        _, rules, _, rule_for, _ = _context(reviewed[0][0]['reference'], reviewed[0][0]['rules'],
                                          aware(content['economic_target']['decision_time']))
        rule_sha = digest(rules.model_dump(mode='json'))
        require(content['economic_target']['input_hashes']['rules'] == rule_sha,
                'PAPER_LEDGER_RULE_BINDING')
        # Selection retains the original economic decision cutoff, coverage and
        # synthetic rule guard. The helper receives no source or permission token.
        fills = report['fills']
        require(len(fills) <= len(symbols) * virtual.MAX_DAYS, 'PAPER_LEDGER_RESULT_SHAPE')
        selected = {fill['fill_id']: rule_for(fill['symbol'], fill['date']) for fill in fills}
        closes = {r['symbol']: cents(str(r['close'])) for r in reviewed[-1][1]
                  if r['date'] == content['business_date']}
        arithmetic = verify_fixed_entry_arithmetic(report=report,
            target_orders=content['economic_target']['orders'], symbols=symbols, initial=initial,
            session_days=session['content']['sessions'], business_date=content['business_date'],
            closes=closes, rules_by_fill=selected, reconciliation=content['reconciliation'],
            has_previous=bool(records))
        if records:
            prior = records[-1]['content']['report']
            for field in ('ledger', 'fills', 'valuation_checkpoints', 'nav', 'account_lots', 'daily_input_timing'):
                require(report[field][:len(prior[field])] == prior[field], 'PAPER_LEDGER_PREFIX_CHANGED')
        return {'schema': 'paper-shadow-ledger-commit-v1', 'environment': 'shadow',
            'synthetic': True, 'real_forward_day_credit': 0, 'broker_orders': False,
            'account_id': session['id'], 'plan_sha256': plan['sha256'],
            'previous_record_sha256': records[-1]['sha256'] if records else None,
            'business_date': content['business_date'], 'request_sha256': digest(content['request']),
            'material_prefix_sha256': digest(virtual.proof(reviewed)),
            'rules_sha256': rule_sha, 'fee_authority': 'BOUND_SYNTHETIC_RULES_NOT_BROKER_VERIFICATION',
            'fees_by_fill': arithmetic['fees_by_fill'],
            'charged_fee_components_cents': arithmetic['charged_fee_components_cents'],
            'report_sha256': content['report_sha256'], 'reconciliation_sha256': digest(content['reconciliation']),
            'code_sha256': content['code_sha256']}
    except CalculationMismatch as exc:
        virtual.require(False, str(exc))
    except (KeyError, ValueError, TypeError, IndexError, AttributeError):
        virtual.require(False, 'PAPER_LEDGER_CONTRACT_INVALID')


def append_day(c, var, plan, session, records, requests, evidence, content, checked_at):
    """Append in the caller's existing business.sqlite transaction; no commit here.

No authorization callback/flag is accepted. Actual stored synthetic materials
are re-resolved under the outer admission coordinator before storing one DAY.
"""
    from . import paper_virtual as virtual, paper_forward as paper
    current_plan = paper.read(c, plan['id'], 'PLAN')
    current_session, current = virtual.history(c, plan['id'], session['id'])
    require = virtual.require
    paths = {r[1]: r[2] for r in c.execute('PRAGMA database_list')}
    require(c.in_transaction and Path(paths['main']).resolve() == (Path(var) / 'business.sqlite').resolve(),
            'PAPER_LEDGER_TRANSACTION_REQUIRED')
    require(current_plan == plan and current_session == session
            and [r['id'] for r in current] == [r['id'] for r in records], 'PAPER_VIRTUAL_HEAD_CONFLICT')
    require(content['plan_id'] == plan['id'] and content['session_id'] == session['id']
            and content['observed_at'] == checked_at
            and content['previous_id'] == (current[-1]['id'] if current else None)
            and len(current) < len(session['content']['sessions'])
            and content['business_date'] == session['content']['sessions'][len(current)]
            and requests == [r['content']['request'] for r in current] + [content['request']],
            'PAPER_LEDGER_COMMIT_BINDING')
    reviewed = virtual.material_prefix(var, current_plan, requests, checked_at)
    require(virtual.identity() == session['content']['code_sha256'] == content['code_sha256']
            and virtual.proof(reviewed) == evidence and content['material_proof'] == evidence[-1],
            'PAPER_VIRTUAL_MATERIAL_CHANGED')
    from . import paper_engine_input as inputs
    frozen = inputs.freeze(current_session, current_plan, reviewed, current, checked_at)
    require(content.get('engine_input_binding') == inputs.binding(frozen), 'PAPER_ENGINE_INPUT_COMMIT_CHANGED')
    contract = build_contract(current_session, current_plan, current, reviewed, content)
    return virtual.store(c, 'DAY', {**content, 'ledger_contract': contract})
