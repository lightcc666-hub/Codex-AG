"""Exact, append-only manual shadow simulator; never talks to an execution gateway.

All authoritative amounts are integer CNY cents. These deliberately restricted
simulation rules are not exchange certification or evidence of forward trading.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from .core import database, db, digest, now, require_running, uid, account_coordinator

router = APIRouter()
DB_NAME = 'ledger_shadow.sqlite'
RULES_VERSION = 'manual-shadow-v1'
COMMISSION_RATE = Decimal('0.0003')
STAMP_RATE = Decimal('0.0005')
MIN_COMMISSION_CENTS = 500
MAX_CENTS = 100000000000000
SYMBOL = re.compile(r'^(?:SH\.60[0135]\d{3}|SZ\.00[0123]\d{3})$')


def fail(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})


def cents(value: str, *, positive=False) -> int:
    if not isinstance(value, str):
        raise ValueError('金额必须使用十进制字符串')
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError('金额格式错误') from exc
    if not number.is_finite() or number < 0 or (positive and number <= 0):
        raise ValueError('金额必须有限且非负，价格必须大于零')
    if number > Decimal('1000000000000') or number != number.quantize(Decimal('.01')):
        raise ValueError('金额最多两位小数且不得超过一万亿元')
    return int(number * 100)


def money(value: int) -> str:
    return format(Decimal(value) / 100, '.2f')


def fee(notional: int) -> int:
    return max(MIN_COMMISSION_CENTS, int((Decimal(notional) * COMMISSION_RATE).quantize(Decimal('1'), rounding=ROUND_HALF_UP))) if notional else 0


def stamp(notional: int) -> int:
    return int((Decimal(notional) * STAMP_RATE).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def valid_date(value: str) -> str:
    try:
        parsed = date.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise ValueError('交易日必须为 YYYY-MM-DD') from exc
    if value != parsed.isoformat() or parsed.weekday() >= 5:
        raise ValueError('手工模拟交易日必须为工作日；未接入交易所节假日日历')
    return value


def canonical_symbol(value):
    if re.fullmatch(r'\d{6}\.(SH|SZ)', value):
        code, exchange = value.split('.')
        value = f'{exchange}.{code}'
    if not SYMBOL.fullmatch(value):
        raise ValueError('模拟仅支持沪深主板代码，例如 SH.600000、SZ.000001')
    return value


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class AccountInput(Input):
    name: str = Field(min_length=1, max_length=80)
    initial_cash: str = '100000.00'
    environment: Literal['shadow'] = 'shadow'

    @field_validator('initial_cash')
    @classmethod
    def check_money(cls, value):
        return money(cents(value))


class OrderInput(Input):
    symbol: str
    side: Literal['BUY', 'SELL']
    quantity: Annotated[StrictInt, Field(gt=0, le=100000000)]
    price: str
    trade_date: str
    client_order_id: str | None = Field(default=None, min_length=1, max_length=128)
    quote_time: str | None = None
    reason: str = Field(default='手工影子模拟', max_length=1000)

    @field_validator('symbol')
    @classmethod
    def check_symbol(cls, value):
        return canonical_symbol(value)

    @field_validator('price')
    @classmethod
    def check_price(cls, value):
        return money(cents(value, positive=True))

    @field_validator('trade_date')
    @classmethod
    def check_date(cls, value):
        return valid_date(value)

    @field_validator('quote_time')
    @classmethod
    def check_time(cls, value):
        if value is None:
            return value
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError as exc:
            raise ValueError('quote_time 必须是带时区的时间戳') from exc
        if parsed.tzinfo is None:
            raise ValueError('quote_time 必须包含时区')
        return parsed.isoformat()


class FillInput(Input):
    execution_id: str = Field(min_length=1, max_length=128)
    quantity: Annotated[StrictInt, Field(gt=0, le=100000000)]
    price: str
    trade_date: str

    @field_validator('price')
    @classmethod
    def check_price(cls, value):
        return money(cents(value, positive=True))

    @field_validator('trade_date')
    @classmethod
    def check_date(cls, value):
        return valid_date(value)


class PositionInput(Input):
    symbol: str

    @field_validator('symbol')
    @classmethod
    def check_symbol(cls, value):
        return canonical_symbol(value)

    quantity: Annotated[StrictInt, Field(ge=0)]
    sellable_quantity: Annotated[StrictInt, Field(ge=0)] | None = None
    frozen_quantity: Annotated[StrictInt, Field(ge=0)] | None = None


class ReconciliationInput(Input):
    cash: str
    positions: list[PositionInput] = Field(default_factory=list, max_length=10000)
    available_cash: str | None = None
    frozen_cash: str | None = None
    notes: str = Field(default='', max_length=2000)

    @field_validator('cash', 'available_cash', 'frozen_cash')
    @classmethod
    def check_cash(cls, value):
        return None if value is None else money(cents(value))

    @model_validator(mode='after')
    def unique_positions(self):
        symbols = [position.symbol for position in self.positions]
        if len(symbols) != len(set(symbols)):
            raise ValueError('对账证券不得重复')
        return self


def init_db(var_dir):
    with account_coordinator(var_dir), database(var_dir, DB_NAME) as connection:
        fresh = not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone()
        schema(connection)
        if fresh:
            from .ledger_lifecycle_schema import apply_schema
            apply_schema(connection)
            from .research_simulation_schema import apply_schema as apply_bindings
            apply_bindings(connection)
            from .ledger_cash_flow_schema import apply_schema as apply_cash_flows
            apply_cash_flows(connection)
            from .ledger_period_schema import apply_schema as apply_periods
            apply_periods(connection)
            connection.execute('PRAGMA user_version=4')


def schema(c):
    # Core serializes writers across processes; retain this fallback for callers
    # supplying a plain sqlite connection. Never commit an outer transaction.
    if not c.in_transaction:
        c.execute('BEGIN IMMEDIATE')
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone():
        return
    schema_sql = '''
    CREATE TABLE IF NOT EXISTS accounts(
      id TEXT PRIMARY KEY,name TEXT NOT NULL,environment TEXT NOT NULL CHECK(environment='shadow'),
      initial_cash INTEGER NOT NULL,cash INTEGER NOT NULL CHECK(cash>=0),
      frozen_cash INTEGER NOT NULL DEFAULT 0 CHECK(frozen_cash>=0 AND frozen_cash<=cash),
      restricted INTEGER NOT NULL DEFAULT 0,last_trade_date TEXT,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS orders(
      id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),client_order_id TEXT NOT NULL,
      payload_hash TEXT NOT NULL,symbol TEXT NOT NULL,side TEXT NOT NULL,quantity INTEGER NOT NULL,
      price INTEGER NOT NULL,trade_date TEXT NOT NULL,filled_quantity INTEGER NOT NULL DEFAULT 0,
      filled_notional INTEGER NOT NULL DEFAULT 0,commission INTEGER NOT NULL DEFAULT 0,
      stamp_tax INTEGER NOT NULL DEFAULT 0,reserved_cash INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL,reason TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
      UNIQUE(account_id,client_order_id));
    CREATE TABLE IF NOT EXISTS fills(
      id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),order_id TEXT NOT NULL REFERENCES orders(id),
      execution_id TEXT NOT NULL,payload_hash TEXT NOT NULL,quantity INTEGER NOT NULL,price INTEGER NOT NULL,
      trade_date TEXT NOT NULL,commission INTEGER NOT NULL,stamp_tax INTEGER NOT NULL,
      realized_pnl INTEGER NOT NULL,created_at TEXT NOT NULL,UNIQUE(account_id,execution_id));
    CREATE TABLE IF NOT EXISTS lots(
      id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),symbol TEXT NOT NULL,
      buy_date TEXT NOT NULL,quantity INTEGER NOT NULL CHECK(quantity>=0),cost INTEGER NOT NULL CHECK(cost>=0),
      fill_id TEXT NOT NULL UNIQUE REFERENCES fills(id),created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS lot_reservations(
      order_id TEXT NOT NULL REFERENCES orders(id),lot_id TEXT NOT NULL REFERENCES lots(id),
      quantity INTEGER NOT NULL CHECK(quantity>0),PRIMARY KEY(order_id,lot_id));
    CREATE TABLE IF NOT EXISTS ledger_events(
      sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,account_id TEXT NOT NULL REFERENCES accounts(id),
      event_type TEXT NOT NULL,order_id TEXT,symbol TEXT,trade_date TEXT,quantity_delta INTEGER NOT NULL,
      cash_delta INTEGER NOT NULL,frozen_cash_delta INTEGER NOT NULL,frozen_quantity_delta INTEGER NOT NULL,
      details TEXT NOT NULL,previous_hash TEXT NOT NULL,event_hash TEXT NOT NULL,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS reconciliations(
      id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),status TEXT NOT NULL,
      expected TEXT NOT NULL,actual TEXT NOT NULL,differences TEXT NOT NULL,notes TEXT NOT NULL,created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_lots_account ON lots(account_id,symbol,buy_date);
    CREATE INDEX IF NOT EXISTS idx_orders_account ON orders(account_id,created_at);
    CREATE INDEX IF NOT EXISTS idx_events_account ON ledger_events(account_id,sequence);
    CREATE TRIGGER IF NOT EXISTS ledger_no_update BEFORE UPDATE ON ledger_events BEGIN SELECT RAISE(ABORT,'append-only ledger'); END;
    CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON ledger_events BEGIN SELECT RAISE(ABORT,'append-only ledger'); END;
    '''
    statement = ''
    for line in schema_sql.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            c.execute(statement)
            statement = ''


def account_row(c, account_id):
    row = c.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
    if row is None:
        fail('ACCOUNT_NOT_FOUND', '影子账户不存在', 404)
    return row


def order_row(c, order_id):
    row = c.execute('SELECT * FROM orders WHERE id=?', (order_id,)).fetchone()
    if row is None:
        fail('ORDER_NOT_FOUND', '订单不存在', 404)
    return row


def event(c, account_id, event_type, *, order_id=None, symbol=None, trade_date=None,
          quantity_delta=0, cash_delta=0, frozen_cash_delta=0, frozen_quantity_delta=0, details=None):
    previous = c.execute('SELECT event_hash FROM ledger_events WHERE account_id=? ORDER BY sequence DESC LIMIT 1', (account_id,)).fetchone()
    body = {'id': uid('evt'), 'account_id': account_id, 'event_type': event_type, 'order_id': order_id,
            'symbol': symbol, 'trade_date': trade_date, 'quantity_delta': quantity_delta,
            'cash_delta': cash_delta, 'frozen_cash_delta': frozen_cash_delta,
            'frozen_quantity_delta': frozen_quantity_delta, 'details': details or {},
            'previous_hash': previous['event_hash'] if previous else '', 'created_at': now()}
    from .ledger_lifecycle import protocol, capture
    if protocol(c,account_id):
        body['details']={**body['details'],'lifecycle_state':capture(c,account_id)}
    event_hash = digest(body)
    stored = dict(body, details=json.dumps(body['details'], ensure_ascii=False, sort_keys=True), event_hash=event_hash)
    keys = list(stored)
    c.execute(f"INSERT INTO ledger_events({','.join(keys)}) VALUES({','.join('?' for _ in keys)})", [stored[key] for key in keys])


def serialize_order(row):
    result = dict(row)
    result.pop('payload_hash', None)
    for field in ('price', 'filled_notional', 'commission', 'stamp_tax', 'reserved_cash'):
        result[field] = money(result[field])
    result['remaining_quantity'] = result['quantity'] - result['filled_quantity']
    result['environment'] = 'shadow'
    result['simulation'] = True
    result['rules_version'] = RULES_VERSION
    return result


def serialize_fill(row):
    result = dict(row)
    result.pop('payload_hash', None)
    for field in ('price', 'commission', 'stamp_tax', 'realized_pnl'):
        result[field] = money(result[field])
    result['simulation'] = True
    return result


def positions(c, account_id, as_of):
    rows = c.execute('''SELECT l.*,COALESCE((SELECT SUM(r.quantity) FROM lot_reservations r WHERE r.lot_id=l.id),0) frozen
                        FROM lots l WHERE account_id=? AND quantity>0 ORDER BY buy_date,created_at,id''', (account_id,)).fetchall()
    items = {}
    for lot in rows:
        item = items.setdefault(lot['symbol'], {'symbol': lot['symbol'], 'quantity': 0, 'sellable_quantity': 0,
                    'frozen_quantity': 0, 'today_buy_quantity': 0, '_cost': 0, 'lots': []})
        item['quantity'] += lot['quantity']
        item['frozen_quantity'] += lot['frozen']
        item['today_buy_quantity'] += lot['quantity'] if lot['buy_date'] == as_of else 0
        from .ledger_lifecycle import sellable_from
        item['sellable_quantity'] += max(0, lot['quantity'] - lot['frozen']) if sellable_from(c, lot, as_of) else 0
        item['_cost'] += lot['cost']
        item['lots'].append({'id': lot['id'], 'buy_date': lot['buy_date'], 'quantity': lot['quantity'],
                             'cost': money(lot['cost']), 'frozen_quantity': lot['frozen'], 'fill_id': lot['fill_id']})
    for item in items.values():
        cost = item.pop('_cost')
        item['cost'] = money(cost)
        item['average_cost'] = format(Decimal(cost) / 100 / item['quantity'], '.6f')
        item['valuation_status'] = 'COST_ONLY_NO_LIVE_QUOTE'
    return list(items.values())


def snapshot(c, account_id, as_of=None):
    row = account_row(c, account_id)
    effective_date = as_of or row['last_trade_date'] or datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    if as_of and row['last_trade_date'] and as_of < row['last_trade_date']:
        fail('HISTORICAL_SNAPSHOT_UNAVAILABLE', '当前余额不能伪装为过去持仓；请查询账本事件')
    result = dict(row)
    result['initial_cash'] = money(row['initial_cash'])
    result['cash'] = money(row['cash'])
    result['available_cash'] = money(row['cash'] - row['frozen_cash'])
    result['frozen_cash'] = money(row['frozen_cash'])
    result['restricted'] = bool(row['restricted'])
    result['positions'] = positions(c, account_id, effective_date)
    result['orders'] = [serialize_order(order) for order in c.execute('SELECT * FROM orders WHERE account_id=? ORDER BY created_at DESC', (account_id,))]
    result['as_of'] = effective_date
    result['simulation'] = True
    result['rules_version'] = RULES_VERSION
    result['cost_policy'] = {'commission_rate': str(COMMISSION_RATE), 'minimum_commission': '5.00', 'sell_stamp_tax': str(STAMP_RATE), 'cost_basis': 'FIFO_LOTS'}
    result['limitations'] = ['手工成交模拟，不是实际前向观察或券商回报', '仅工作日日期校验，交易所节假日日历与实时行情未接入', '未模拟排队、冲击、涨跌停、停牌、公司行为及生产风险限额']
    return result


def ensure_date(account, day):
    if account['last_trade_date'] and day < account['last_trade_date']:
        fail('TRADE_DATE_REGRESSION', '交易日早于账户最新活动；不可回写历史账务')


@router.get('/accounts')
def list_accounts(request: Request):
    with db(request, DB_NAME) as c:
        schema(c)
        return {'items': [snapshot(c, row['id']) for row in c.execute('SELECT id FROM accounts ORDER BY created_at DESC').fetchall()]}


@router.post('/accounts', status_code=201)
def create_account(body: AccountInput, request: Request):
    with account_coordinator(request.app.state.var_dir), db(request, DB_NAME) as c:
        schema(c)
        account_id = uid('acc')
        initial = cents(body.initial_cash)
        c.execute('INSERT INTO accounts(id,name,environment,initial_cash,cash,created_at) VALUES(?,?,?,?,?,?)',
                  (account_id, body.name, 'shadow', initial, initial, now()))
        event(c, account_id, 'ACCOUNT_OPENED', cash_delta=initial, details={'name': body.name, 'environment': 'shadow', 'rules_version': RULES_VERSION})
        return snapshot(c, account_id)


@router.get('/accounts/{account_id}')
def get_account(account_id: str, request: Request, as_of: date | None = None):
    with db(request, DB_NAME) as c:
        schema(c)
        return snapshot(c, account_id, as_of.isoformat() if as_of else None)


@router.get('/accounts/{account_id}/positions')
def get_positions(account_id: str, request: Request, as_of: date | None = None):
    result = get_account(account_id, request, as_of)
    return {'items': result['positions'], 'as_of': result['as_of'], 'simulation': True}


@router.post('/accounts/{account_id}/orders', status_code=201)
def create_order(account_id: str, body: OrderInput, request: Request):
    with account_coordinator(request.app.state.var_dir), db(request, DB_NAME) as c:
        return create_order_in_transaction(c, request.app.state.var_dir, account_id, body)


def create_order_in_transaction(c, var_dir, account_id, body):
    """Caller owns account coordinator and ledger transaction; no nested commit."""
    schema(c)
    account = account_row(c, account_id)
    payload_hash = digest(body.model_dump(exclude={'client_order_id'}))
    client_id = body.client_order_id or uid('client')
    old = c.execute('SELECT * FROM orders WHERE account_id=? AND client_order_id=?', (account_id, client_id)).fetchone()
    if old:
        if old['payload_hash'] != payload_hash:
            fail('CLIENT_ORDER_CONFLICT', '同一 client_order_id 对应不同订单内容')
        return serialize_order(old)
    require_running(var_dir)
    if account['restricted']:
        fail('ACCOUNT_RESTRICTED', '账户存在未解决对账差异，完成一致对账后方可下单')
    ensure_date(account, body.trade_date)
    from .ledger_lifecycle import assert_order_allowed
    assert_order_allowed(c, account_id, body.trade_date)
    if body.quote_time:
        timestamp = datetime.fromisoformat(body.quote_time)
        age = (datetime.now(timezone.utc) - timestamp).total_seconds()
        if age > 300 or age < -5:
            fail('STALE_QUOTE', '行情超过五分钟或时间倒退/位于未来')
    price = cents(body.price, positive=True)
    notional = price * body.quantity
    if notional > MAX_CENTS:
        fail('AMOUNT_LIMIT', '模拟单笔金额超过支持上限', 422)
    reserved = 0
    lots = []
    if body.side == 'BUY':
        if body.quantity % 100:
            fail('INVALID_LOT_SIZE', '买入数量必须为 100 股的整数倍', 422)
        reserved = notional + fee(notional)
        from .ledger_lifecycle import assert_buy_budget
        assert_buy_budget(c,account_id,body.symbol,reserved)
        if reserved > account['cash'] - account['frozen_cash']:
            fail('INSUFFICIENT_CASH', '可用现金不足，委托预留已包含最低佣金')
    else:
        held = positions(c, account_id, body.trade_date)
        position = next((item for item in held if item['symbol'] == body.symbol), None)
        if not position or body.quantity > position['sellable_quantity']:
            fail('INSUFFICIENT_SELLABLE', '可卖数量不足；当日买入或已冻结数量不可重复卖出')
        if body.quantity % 100 and body.quantity != position['sellable_quantity']:
            fail('INVALID_ODD_LOT', '零股卖出必须一次卖出全部剩余可卖数量', 422)
        remaining = body.quantity
        for lot in position['lots']:
            from .ledger_lifecycle import sellable_from
            raw_lot = c.execute('SELECT * FROM lots WHERE id=?',(lot['id'],)).fetchone()
            available = lot['quantity'] - lot['frozen_quantity'] if sellable_from(c, raw_lot, body.trade_date) else 0
            take = min(available, remaining)
            if take:
                lots.append((lot['id'], take))
                remaining -= take
            if not remaining:
                break
    order_id = uid('ord')
    at = now()
    c.execute('''INSERT INTO orders(id,account_id,client_order_id,payload_hash,symbol,side,quantity,price,trade_date,
                 reserved_cash,status,reason,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
              (order_id, account_id, client_id, payload_hash, body.symbol, body.side, body.quantity, price,
               body.trade_date, reserved, 'ACCEPTED', body.reason, at, at))
    for lot_id, quantity in lots:
        c.execute('INSERT INTO lot_reservations VALUES(?,?,?)', (order_id, lot_id, quantity))
    c.execute('UPDATE accounts SET frozen_cash=frozen_cash+?,last_trade_date=? WHERE id=?', (reserved, body.trade_date, account_id))
    event(c, account_id, 'ORDER_ACCEPTED', order_id=order_id, symbol=body.symbol, trade_date=body.trade_date,
          frozen_cash_delta=reserved, frozen_quantity_delta=body.quantity if body.side == 'SELL' else 0,
          details={'client_order_id': client_id, 'quantity': body.quantity, 'price': body.price, 'side': body.side,
                   'rules_version': RULES_VERSION, 'input_hash': payload_hash, 'account_snapshot_hash': digest(dict(account))})
    from .ledger_lifecycle import after_order
    after_order(c, account_id, order_id)
    return serialize_order(order_row(c, order_id))

@router.get('/orders')
def list_orders(request: Request, account_id: str | None = None):
    with db(request, DB_NAME) as c:
        schema(c)
        if account_id:
            account_row(c, account_id)
            rows = c.execute('SELECT * FROM orders WHERE account_id=? ORDER BY created_at DESC', (account_id,))
        else:
            rows = c.execute('SELECT * FROM orders ORDER BY created_at DESC')
        return {'items': [serialize_order(row) for row in rows]}


@router.post('/orders/{order_id}/fills', status_code=201)
def fill_order(order_id: str, body: FillInput, request: Request):
    with account_coordinator(request.app.state.var_dir), db(request, DB_NAME) as c:
        schema(c)
        order = order_row(c, order_id)
        account = account_row(c, order['account_id'])
        payload_hash = digest({'order_id': order_id, **body.model_dump()})
        previous = c.execute('SELECT * FROM fills WHERE account_id=? AND execution_id=?', (order['account_id'], body.execution_id)).fetchone()
        if previous:
            if previous['payload_hash'] != payload_hash:
                fail('EXECUTION_CONFLICT', '唯一成交标识已用于不同成交内容')
            return {'fill': serialize_fill(previous), 'order': serialize_order(order), 'duplicate': True}
        from .ledger_lifecycle import before_fill
        lifecycle_before = before_fill(c, order)
        allowed_status = ('ACCEPTED','PARTIALLY_FILLED','UNKNOWN','CANCEL_REQUESTED') if lifecycle_before is not None else ('ACCEPTED','PARTIALLY_FILLED')
        if order['status'] not in allowed_status:
            fail('ORDER_NOT_FILLABLE', '终态订单不可再添加模拟成交')
        ensure_date(account, body.trade_date)
        if body.trade_date < order['trade_date']:
            fail('TRADE_DATE_REGRESSION', '成交交易日不能早于订单')
        remaining = order['quantity'] - order['filled_quantity']
        if body.quantity > remaining:
            fail('OVERFILL', '成交数量超过委托剩余数量')
        price = cents(body.price, positive=True)
        if (order['side'] == 'BUY' and price > order['price']) or (order['side'] == 'SELL' and price < order['price']):
            fail('LIMIT_PRICE_VIOLATION', '模拟成交价违反限价保护')
        notional = price * body.quantity
        if notional > MAX_CENTS:
            fail('AMOUNT_LIMIT', '模拟成交金额超过支持上限', 422)
        total_notional = order['filled_notional'] + notional
        commission = fee(total_notional) - order['commission']
        total_stamp = stamp(total_notional) if order['side'] == 'SELL' else 0
        stamp_delta = total_stamp - order['stamp_tax']
        filled_quantity = order['filled_quantity'] + body.quantity
        remaining_after = order['quantity'] - filled_quantity
        projected_notional = total_notional + remaining_after * order['price']
        reserve_after = (remaining_after * order['price'] + fee(projected_notional) - fee(total_notional)) if remaining_after and order['side'] == 'BUY' else 0
        frozen_delta = reserve_after - order['reserved_cash']
        cash_delta = (-notional if order['side'] == 'BUY' else notional) - commission - stamp_delta
        if account['cash'] + cash_delta > MAX_CENTS:
            fail('AMOUNT_LIMIT', '模拟成交后现金超过支持上限', 422)
        if account['cash'] + cash_delta < account['frozen_cash'] + frozen_delta:
            fail('INSUFFICIENT_CASH_FOR_FILL', '模拟成交费用将侵占其他冻结资金或产生负现金')
        fill_id = uid('fill')
        realized_pnl = 0
        consumed_cost = 0
        if order['side'] == 'SELL':
            remaining_fill = body.quantity
            reservations = c.execute('''SELECT r.lot_id,r.quantity reserved,l.quantity,l.cost FROM lot_reservations r
                                        JOIN lots l ON l.id=r.lot_id WHERE r.order_id=? ORDER BY l.buy_date,l.created_at,l.id''', (order_id,)).fetchall()
            for lot in reservations:
                take = min(remaining_fill, lot['reserved'])
                cost_part = lot['cost'] if take == lot['quantity'] else int((Decimal(lot['cost']) * take / lot['quantity']).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
                consumed_cost += cost_part
                c.execute('UPDATE lots SET quantity=quantity-?,cost=cost-? WHERE id=?', (take, cost_part, lot['lot_id']))
                if take == lot['reserved']:
                    c.execute('DELETE FROM lot_reservations WHERE order_id=? AND lot_id=?', (order_id, lot['lot_id']))
                else:
                    c.execute('UPDATE lot_reservations SET quantity=quantity-? WHERE order_id=? AND lot_id=?', (take, order_id, lot['lot_id']))
                remaining_fill -= take
                if not remaining_fill:
                    break
            if remaining_fill:
                fail('LEDGER_INCONSISTENT', '卖出冻结批次不足，事务已回滚')
            realized_pnl = cash_delta - consumed_cost
        c.execute('''INSERT INTO fills VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                  (fill_id, order['account_id'], order_id, body.execution_id, payload_hash, body.quantity, price,
                   body.trade_date, commission, stamp_delta, realized_pnl, now()))
        if order['side'] == 'BUY':
            c.execute('INSERT INTO lots VALUES(?,?,?,?,?,?,?,?)',
                      (uid('lot'), order['account_id'], order['symbol'], body.trade_date, body.quantity, notional + commission, fill_id, now()))
        c.execute('UPDATE accounts SET cash=cash+?,frozen_cash=frozen_cash+?,last_trade_date=? WHERE id=?',
                  (cash_delta, frozen_delta, body.trade_date, order['account_id']))
        c.execute('''UPDATE orders SET filled_quantity=?,filled_notional=?,commission=?,stamp_tax=?,reserved_cash=?,status=?,updated_at=? WHERE id=?''',
                  (filled_quantity, total_notional, fee(total_notional), total_stamp, reserve_after,
                   'FILLED' if not remaining_after else 'PARTIALLY_FILLED', now(), order_id))
        event(c, order['account_id'], 'FILL', order_id=order_id, symbol=order['symbol'], trade_date=body.trade_date,
              quantity_delta=body.quantity if order['side'] == 'BUY' else -body.quantity,
              cash_delta=cash_delta, frozen_cash_delta=frozen_delta,
              frozen_quantity_delta=-body.quantity if order['side'] == 'SELL' else 0,
              details={'fill_id': fill_id, 'execution_id': body.execution_id, 'price': body.price,
                       'commission': money(commission), 'stamp_tax': money(stamp_delta), 'realized_pnl': money(realized_pnl)})
        from .ledger_lifecycle import after_fill
        after_fill(c, order, fill_id, lifecycle_before)
        return {'fill': serialize_fill(c.execute('SELECT * FROM fills WHERE id=?', (fill_id,)).fetchone()),
                'order': serialize_order(order_row(c, order_id)), 'duplicate': False}


@router.post('/orders/{order_id}/cancel')
def cancel_order(order_id: str, request: Request):
    with account_coordinator(request.app.state.var_dir), db(request, DB_NAME) as c:
        schema(c)
        order = order_row(c, order_id)
        if order['status'] in ('CANCELLED', 'FILLED'):
            return serialize_order(order)
        from .ledger_lifecycle import request_cancel
        if request_cancel(c, order): return serialize_order(order_row(c, order_id))
        remaining = order['quantity'] - order['filled_quantity']
        c.execute('DELETE FROM lot_reservations WHERE order_id=?', (order_id,))
        c.execute('UPDATE accounts SET frozen_cash=frozen_cash-? WHERE id=?', (order['reserved_cash'], order['account_id']))
        c.execute("UPDATE orders SET status='CANCELLED',reserved_cash=0,updated_at=? WHERE id=?", (now(), order_id))
        event(c, order['account_id'], 'CANCEL_CONFIRMED', order_id=order_id, symbol=order['symbol'],
              trade_date=account_row(c, order['account_id'])['last_trade_date'],
              frozen_cash_delta=-order['reserved_cash'], frozen_quantity_delta=-remaining if order['side'] == 'SELL' else 0,
              details={'source': 'manual-local-simulator', 'cancel_request_and_confirmation': 'atomic local simulation only'})
        from .ledger_lifecycle import after_cancel
        after_cancel(c, order)
        return serialize_order(order_row(c, order_id))


def recon_result(row):
    item = dict(row)
    for field in ('expected', 'actual', 'differences'):
        item[field] = json.loads(item[field])
    item['simulation'] = True
    item['scope'] = 'MANUAL_BALANCE_CHECK_NOT_BROKER_RECONCILIATION'
    return item


@router.get('/accounts/{account_id}/reconciliations')
def list_reconciliations(account_id: str, request: Request):
    with db(request, DB_NAME) as c:
        schema(c)
        account_row(c, account_id)
        return {'items': [recon_result(row) for row in c.execute('SELECT * FROM reconciliations WHERE account_id=? ORDER BY created_at DESC', (account_id,))]}


@router.post('/accounts/{account_id}/reconciliations', status_code=201)
def reconcile(account_id: str, body: ReconciliationInput, request: Request):
    with account_coordinator(request.app.state.var_dir), db(request, DB_NAME) as c:
        schema(c)
        state = snapshot(c, account_id)
        expected = body.model_dump(exclude_none=True)
        actual = {key: state[key] for key in ('cash', 'available_cash', 'frozen_cash', 'positions', 'as_of')}
        differences = []
        for field in ('cash', 'available_cash', 'frozen_cash'):
            if field in expected and expected[field] != actual[field]:
                differences.append({'field': field, 'supplied': expected[field], 'ledger': actual[field]})
        supplied_positions = {position['symbol']: position for position in expected['positions']}
        actual_positions = {position['symbol']: position for position in actual['positions']}
        for symbol in sorted(set(supplied_positions) | set(actual_positions)):
            supplied = supplied_positions.get(symbol, {'quantity': 0})
            held = actual_positions.get(symbol, {'quantity': 0, 'sellable_quantity': 0, 'frozen_quantity': 0})
            for field in ('quantity', 'sellable_quantity', 'frozen_quantity'):
                if field in supplied and supplied[field] != held[field]:
                    differences.append({'field': f'positions.{symbol}.{field}', 'supplied': supplied[field], 'ledger': held[field]})
        identity = uid('recon')
        status = 'MISMATCH' if differences else 'MATCH'
        c.execute('INSERT INTO reconciliations VALUES(?,?,?,?,?,?,?,?)',
                  (identity, account_id, status, json.dumps(expected, ensure_ascii=False), json.dumps(actual, ensure_ascii=False),
                   json.dumps(differences, ensure_ascii=False), body.notes, now()))
        c.execute('UPDATE accounts SET restricted=? WHERE id=?', (int(bool(differences)), account_id))
        from .ledger_lifecycle import protocol, restriction
        if protocol(c,account_id): restriction(c,account_id,'RECONCILIATION','account',bool(differences))
        event(c, account_id, 'RECONCILIATION', trade_date=state['last_trade_date'], details={'reconciliation_id': identity, 'status': status, 'differences': differences})
        return recon_result(c.execute('SELECT * FROM reconciliations WHERE id=?', (identity,)).fetchone())


@router.get('/accounts/{account_id}/events')
def list_events(account_id: str, request: Request):
    with db(request, DB_NAME) as c:
        schema(c)
        account_row(c, account_id)
        items = []
        for row in c.execute('SELECT * FROM ledger_events WHERE account_id=? ORDER BY sequence', (account_id,)):
            item = dict(row)
            item['details'] = json.loads(item['details'])
            item['cash_delta'] = money(item['cash_delta'])
            item['frozen_cash_delta'] = money(item['frozen_cash_delta'])
            items.append(item)
        return {'items': items, 'simulation': True}


@router.get('/accounts/{account_id}/replay')
def verify_replay(account_id: str, request: Request):
    with db(request, DB_NAME) as c:
        schema(c)
        account = account_row(c, account_id)
        cash = frozen = 0
        quantities, frozen_quantities = {}, {}
        previous_hash = ''
        chain_valid = True
        count = 0
        for row in c.execute('SELECT * FROM ledger_events WHERE account_id=? ORDER BY sequence', (account_id,)):
            body = dict(row)
            body.pop('sequence')
            saved_hash = body.pop('event_hash')
            body['details'] = json.loads(body['details'])
            chain_valid = chain_valid and body['previous_hash'] == previous_hash and digest(body) == saved_hash
            previous_hash = saved_hash
            cash += row['cash_delta']
            frozen += row['frozen_cash_delta']
            if row['symbol']:
                quantities[row['symbol']] = quantities.get(row['symbol'], 0) + row['quantity_delta']
                frozen_quantities[row['symbol']] = frozen_quantities.get(row['symbol'], 0) + row['frozen_quantity_delta']
            count += 1
        current = positions(c, account_id, account['last_trade_date'] or '9999-12-31')
        actual_quantities = {item['symbol']: item['quantity'] for item in current if item['quantity']}
        actual_frozen = {item['symbol']: item['frozen_quantity'] for item in current if item['frozen_quantity']}
        replay_quantities = {symbol: quantity for symbol, quantity in quantities.items() if quantity}
        replay_frozen = {symbol: quantity for symbol, quantity in frozen_quantities.items() if quantity}
        matched = chain_valid and cash == account['cash'] and frozen == account['frozen_cash'] and replay_quantities == actual_quantities and replay_frozen == actual_frozen
        return {'account_id': account_id, 'status': 'MATCH' if matched else 'MISMATCH', 'chain_valid': chain_valid,
                'event_count': count, 'cash': money(cash), 'frozen_cash': money(frozen), 'positions': replay_quantities,
                'frozen_positions': replay_frozen, 'last_hash': previous_hash, 'simulation': True}
