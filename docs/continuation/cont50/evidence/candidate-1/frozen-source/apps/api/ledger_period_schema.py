"""Registered ledger v4: immutable local period reports and command receipts."""
from .ledger_cash_flow_schema import validate_schema as validate_v3
from .research_simulation_schema import normalized


def definitions():
    result = {
        'ledger_period_reports': '''CREATE TABLE ledger_period_reports(id TEXT PRIMARY KEY NOT NULL,
          account_id TEXT NOT NULL REFERENCES accounts(id),sha256 TEXT NOT NULL CHECK(length(sha256)=64),
          payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),created_at TEXT NOT NULL,
          content_sha256 TEXT NOT NULL UNIQUE CHECK(length(content_sha256)=64))''',
        'ledger_period_report_commands': '''CREATE TABLE ledger_period_report_commands(
          account_id TEXT NOT NULL REFERENCES accounts(id),business_key TEXT NOT NULL,
          request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),response_json TEXT NOT NULL CHECK(json_valid(response_json)),
          report_id TEXT NOT NULL REFERENCES ledger_period_reports(id),PRIMARY KEY(account_id,business_key))''',
    }
    result['ledger_period_policies'] = '''CREATE TABLE ledger_period_policies(
      sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,
      account_id TEXT NOT NULL REFERENCES accounts(id),sha256 TEXT NOT NULL CHECK(length(sha256)=64),
      payload_json TEXT NOT NULL CHECK(json_valid(payload_json)))'''
    result['ledger_period_policy_commands'] = '''CREATE TABLE ledger_period_policy_commands(
      account_id TEXT NOT NULL REFERENCES accounts(id),business_key TEXT NOT NULL,
      request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),policy_id TEXT NOT NULL REFERENCES ledger_period_policies(id),
      PRIMARY KEY(account_id,business_key))'''
    result['ledger_period_policy_commands_account'] = '''CREATE TRIGGER ledger_period_policy_commands_account
      BEFORE INSERT ON ledger_period_policy_commands WHEN NOT EXISTS(
        SELECT 1 FROM ledger_period_policies WHERE id=NEW.policy_id AND account_id=NEW.account_id)
      BEGIN SELECT RAISE(ABORT,'period policy account mismatch'); END'''
    for table in ('ledger_period_reports','ledger_period_report_commands','ledger_period_policies','ledger_period_policy_commands'):
        for action in ('UPDATE', 'DELETE'):
            name = table+'_'+action.lower()
            result[name] = f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'retained period report'); END"
    result['ledger_period_report_commands_account'] = '''CREATE TRIGGER ledger_period_report_commands_account
      BEFORE INSERT ON ledger_period_report_commands WHEN NOT EXISTS(
        SELECT 1 FROM ledger_period_reports WHERE id=NEW.report_id AND account_id=NEW.account_id)
      BEGIN SELECT RAISE(ABORT,'period report account mismatch'); END'''
    return result


def validate_schema(c):
    validate_v3(c)
    for name, sql in definitions().items():
        row = c.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if not row or normalized(row[0]) != normalized(sql):
            raise ValueError('period report schema mismatch: '+name)
    if c.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('period report foreign key violation')
    return {'validated': True, 'schema_version': 4}


def apply_schema(c):
    if not c.in_transaction:
        raise ValueError('migration requires caller transaction')
    validate_v3(c)
    for name, sql in definitions().items():
        if not c.execute('SELECT 1 FROM sqlite_master WHERE name=?', (name,)).fetchone():
            c.execute(sql)
    return validate_schema(c)
