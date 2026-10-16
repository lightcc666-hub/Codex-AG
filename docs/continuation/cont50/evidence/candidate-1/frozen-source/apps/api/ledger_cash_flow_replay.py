"""Independent cash-flow declaration/receipt coverage for lifecycle v2 bundles.

This proves local historical accounting only. It cannot prove bank transfers or
the historical external STOP control, nor restore current execution authority.
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from .core import digest
from . import ledger as l
from . import ledger_lifecycle as lc


def verify_cash_flow_history(snapshot):
    events = snapshot['ledger_events']
    flows = [e for e in events if e['event_type'] in {'DEPOSIT', 'WITHDRAWAL'}]
    if snapshot['schema_version'] == 'ledger-lifecycle-v1':
        if flows or 'cash_flow_sources' in snapshot or 'cash_flow_commands' in snapshot:
            lc.fail('CASH_FLOW_LEGACY_FORMAT')
        return
    sources = snapshot['cash_flow_sources']; commands = snapshot['cash_flow_commands']
    if flows and (snapshot['protocol'].get('transport') != 'LOCAL_ASYNC_SIMULATOR'
                  or snapshot['protocol'].get('synthetic') is not True
                  or snapshot['account']['environment'] != 'shadow'):
        lc.fail('CASH_FLOW_LOCAL_SIM_PROTOCOL')
    if not isinstance(sources, list) or not isinstance(commands, list):
        lc.fail('CASH_FLOW_COVERAGE')
    expected = []; seen_sources = set(); seen_keys = set(); previous_time = None
    receipts = {r['business_key']: r for r in commands}
    if len(receipts) != len(commands): lc.fail('CASH_FLOW_RECEIPT_DUPLICATE')
    account_id = snapshot['account']['id']
    cash = frozen = 0
    obligations = {}
    fields = {'business_key','expected_head_sha256','direction','amount_cny','session',
              'business_time','source_key','source_evidence_sha256','reason','synthetic'}
    for event in events:
        details = json.loads(event['details'])
        body = details.get('command', {})
        kind = event['event_type']
        before = cash
        protected = frozen + sum(obligations.values())
        cash += event['cash_delta']; frozen += event['frozen_cash_delta']
        if kind == 'LIABILITY_CONFIRMED':
            obligations[details['liability_id']] = l.cents(body['amount_cny'])
        elif kind in {'LIABILITY_SETTLED','LIABILITY_REVERSED'}:
            obligations[details['liability_id']] -= l.cents(body['amount_cny'])
        elif kind == 'CORPORATE_ACTION_RECORDED' and body['kind'] == 'CASH_DIVIDEND':
            obligations[details['action_id']+'_tax'] = l.cents(body['tax_cny'])
        elif kind == 'CORPORATE_ACTION_CREDITED' and details['action_id']+'_tax' in obligations:
            obligations[details['action_id']+'_tax'] = 0
        time = None
        if 'business_time' in body:
            time = datetime.fromisoformat(body['business_time'].replace('Z','+00:00'))
            if time.tzinfo is None or previous_time is not None and time < previous_time:
                lc.fail('CASH_FLOW_BUSINESS_TIME')
        if event['event_type'] not in {'DEPOSIT', 'WITHDRAWAL'}:
            if time is not None: previous_time = time
            continue
        if set(body) != fields or body['synthetic'] is not True:
            lc.fail('CASH_FLOW_COMMAND')
        if (time is None or time.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat() != body['session']
                or body['session'] != event['trade_date'] or body['session'] not in snapshot['protocol']['session_dates']):
            lc.fail('CASH_FLOW_BUSINESS_TIME')
        previous_time = time
        key = body['business_key']; source = body['source_key']
        if any(not isinstance(v,str) or not v.strip() or len(v)>128 for v in (key,source)) or source != source.strip():
            lc.fail('CASH_FLOW_IDENTITY')
        if key in seen_keys or source in seen_sources: lc.fail('CASH_FLOW_SOURCE_DUPLICATE')
        seen_keys.add(key); seen_sources.add(source)
        lc.source(body)
        amount = l.cents(body['amount_cny'], positive=True)
        delta = amount if event['event_type'] == 'DEPOSIT' else -amount
        if any(type(event[k]) is not int for k in ('cash_delta','quantity_delta','frozen_cash_delta','frozen_quantity_delta')):
            lc.fail('CASH_FLOW_INTEGER_DELTAS')
        if not 0 <= cash <= l.MAX_CENTS or delta < 0 and amount > max(0,before-protected):
            lc.fail('CASH_FLOW_HISTORICAL_PROTECTED_CASH')
        if (body['direction'] != event['event_type'] or event['cash_delta'] != delta
                or body['expected_head_sha256'] != event['previous_hash']
                or any(event[k] != 0 for k in ('quantity_delta','frozen_cash_delta','frozen_quantity_delta'))
                or event['symbol'] is not None or event['order_id'] is not None
                or details.get('protocol_sha256') != digest(snapshot['protocol'])
                or details.get('actor') != 'owner'
                or details.get('source_authority') != 'USER_DECLARED_SYNTHETIC'
                or details.get('confirmation_actor') != 'authenticated_owner_role'
                or details.get('source_evidence') != {'sha256':body['source_evidence_sha256'],'authority':'USER_DECLARED'}):
            lc.fail('CASH_FLOW_EVENT_ECONOMICS')
        request_sha = digest({'operation':'CASH_FLOW','body':body})
        expected.append({'account_id':account_id,'source_key':source,'business_key':key,
                         'event_id':event['id'],'request_sha256':request_sha})
        receipt = receipts.get(key)
        if receipt is None or receipt['account_id'] != account_id or receipt['request_sha256'] != request_sha:
            lc.fail('CASH_FLOW_RECEIPT_COVERAGE')
        value = json.loads(receipt['response_json'])
        required = {'account_id':account_id,'source_key':source,'event_id':event['id'],
                    'direction':body['direction'],'amount_cny':l.money(amount),'business_time':body['business_time'],
                    'event_head_sha256':event['event_hash'],'business_session':body['session'],
                    'simulation':True,'live_authorized':False,
                    'cash_delta_cny':l.money(delta),'cash_before_cny':l.money(before),
                    'cash_after_cny':l.money(cash),'protected_cash_cny':l.money(protected),
                    'previous_head_sha256':event['previous_hash'],
                    'source_authority':'USER_DECLARED_SYNTHETIC'}
        if any(value.get(k) != v or (isinstance(v,bool) and type(value.get(k)) is not bool) for k,v in required.items()):
            lc.fail('CASH_FLOW_RECEIPT_ECONOMICS')
    if len(sources) != len(expected) or sorted(sources,key=lambda r:r['source_key']) != sorted(expected,key=lambda r:r['source_key']):
        lc.fail('CASH_FLOW_SOURCE_COVERAGE')
    if set(receipts) != seen_keys: lc.fail('CASH_FLOW_RECEIPT_COVERAGE')
