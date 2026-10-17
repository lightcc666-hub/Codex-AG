"""Explicit ledger v3 migration for retained LOCAL_SIM cash source identities."""
from .research_simulation_schema import validate_schema as validate_v2, normalized

TABLE = 'ledger_cash_flow_sources'

def definitions():
    values = {TABLE: '''CREATE TABLE ledger_cash_flow_sources(
      account_id TEXT NOT NULL REFERENCES accounts(id),source_key TEXT NOT NULL,
      business_key TEXT NOT NULL,event_id TEXT NOT NULL UNIQUE REFERENCES ledger_events(id),
      request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),
      PRIMARY KEY(account_id,source_key),UNIQUE(account_id,business_key),
      FOREIGN KEY(account_id,business_key) REFERENCES ledger_lifecycle_requests(account_id,business_key)
      DEFERRABLE INITIALLY DEFERRED)'''}
    for action in ('UPDATE', 'DELETE'):
        name = TABLE+'_'+action.lower()
        values[name] = f"CREATE TRIGGER {name} BEFORE {action} ON {TABLE} BEGIN SELECT RAISE(ABORT,'retained cash flow source'); END"
    name = TABLE+'_account'
    values[name] = '''CREATE TRIGGER ledger_cash_flow_sources_account BEFORE INSERT ON ledger_cash_flow_sources
      WHEN NOT EXISTS(SELECT 1 FROM ledger_events WHERE id=NEW.event_id AND account_id=NEW.account_id
                      AND event_type IN ('DEPOSIT','WITHDRAWAL'))
      BEGIN SELECT RAISE(ABORT,'cash flow event account mismatch'); END'''
    return values


def validate_schema(c):
    validate_v2(c)
    for name, sql in definitions().items():
        row = c.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if not row or normalized(row[0]) != normalized(sql):
            raise ValueError('cash flow schema mismatch: '+name)
    if c.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('cash flow foreign key violation')
    return {'validated': True, 'schema_version': 3}


def apply_schema(c):
    if not c.in_transaction:
        raise ValueError('migration requires caller transaction')
    validate_v2(c)
    for name, sql in definitions().items():
        if not c.execute('SELECT 1 FROM sqlite_master WHERE name=?', (name,)).fetchone():
            c.execute(sql)
    return validate_schema(c)
