"""Registered ledger v2 schema: immutable local research bindings and consumption."""
from __future__ import annotations
import re
import sqlite3
from .ledger_lifecycle_schema import validate_schema as validate_lifecycle

TABLE_SQL = {
 'research_simulation_bindings': 'id TEXT PRIMARY KEY NOT NULL,account_id TEXT NOT NULL REFERENCES accounts(id),sha256 TEXT NOT NULL CHECK(length(sha256)=64),manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),created_at TEXT NOT NULL',
 'research_simulation_applications': 'id TEXT PRIMARY KEY NOT NULL,binding_id TEXT NOT NULL REFERENCES research_simulation_bindings(id),target_item_id TEXT NOT NULL,order_id TEXT NOT NULL REFERENCES orders(id),request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),created_at TEXT NOT NULL,UNIQUE(binding_id,target_item_id),UNIQUE(order_id)',
 'research_simulation_commands': 'account_id TEXT NOT NULL REFERENCES accounts(id),business_key TEXT NOT NULL,operation TEXT NOT NULL CHECK(operation IN (\'REGISTER\',\'APPLY\')),request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),request_json TEXT NOT NULL CHECK(json_valid(request_json)),response_json TEXT NOT NULL CHECK(json_valid(response_json)),created_at TEXT NOT NULL,PRIMARY KEY(account_id,business_key)',
}

def definitions():
    values = {name: 'CREATE TABLE '+name+'('+body+')' for name, body in TABLE_SQL.items()}
    for table in TABLE_SQL:
        for action in ('UPDATE', 'DELETE'):
            name = table+'_'+action.lower()
            values[name] = f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'retained simulation binding'); END"
    name = 'research_simulation_applications_account'
    values[name] = f'''CREATE TRIGGER {name} BEFORE INSERT ON research_simulation_applications
      WHEN NOT EXISTS(SELECT 1 FROM research_simulation_bindings b JOIN orders o ON o.account_id=b.account_id
                      WHERE b.id=NEW.binding_id AND o.id=NEW.order_id)
      BEGIN SELECT RAISE(ABORT,'binding order account mismatch'); END'''
    return values

def normalized(sql):
    return re.sub(r'\s+', '', sql).lower().rstrip(';')

def validate_schema(c):
    validate_lifecycle(c)
    for name, sql in definitions().items():
        row = c.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if not row or normalized(row[0]) != normalized(sql):
            raise ValueError('simulation binding schema mismatch: '+name)
    if c.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('simulation binding foreign key violation')
    return {'validated': True, 'schema_version': 2}

def apply_schema(c):
    if not c.in_transaction:
        raise ValueError('migration requires caller transaction')
    validate_lifecycle(c)
    for name, sql in definitions().items():
        if not c.execute('SELECT 1 FROM sqlite_master WHERE name=?', (name,)).fetchone():
            c.execute(sql)
    validate_schema(c)
