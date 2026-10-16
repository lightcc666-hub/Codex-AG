"""Real v46 schema upgrade preserves every old fact and can roll back failure."""
from pathlib import Path
import sqlite3
import pytest
from apps.api import ledger
from apps.api.ledger_lifecycle_schema import apply_schema, validate_schema
from scripts import application_releases as controller

BASE_TABLES=('accounts','orders','fills','lots','lot_reservations','ledger_events','reconciliations')
MIGRATION={'registered_id':'ledger-lifecycle-v1','database':'ledger_shadow.sqlite','from_version':0,'to_version':1,'reversible':True}


def old_database(tmp_path):
    path=tmp_path/'ledger_shadow.sqlite'
    with sqlite3.connect(path) as c:
        c.row_factory=sqlite3.Row
        c.executescript((Path(__file__).parent/'fixtures/cont47-ledger-v0.sql').read_text())
        c.execute("INSERT INTO accounts(id,name,environment,initial_cash,cash,last_trade_date,created_at) VALUES('a','old','shadow',500000,399500,'2026-10-02','old')")
        c.execute("INSERT INTO orders(id,account_id,client_order_id,payload_hash,symbol,side,quantity,price,trade_date,filled_quantity,filled_notional,commission,status,reason,created_at,updated_at) VALUES('buy','a','buy','old','SH.600000','BUY',100,1000,'2026-10-01',100,100000,500,'FILLED','old','old','old')")
        c.execute("INSERT INTO fills VALUES('fill','a','buy','execution','old',100,1000,'2026-10-01',500,0,0,'old')")
        c.execute("INSERT INTO lots VALUES('lot','a','SH.600000','2026-10-01',100,100500,'fill','old')")
        c.execute("INSERT INTO orders(id,account_id,client_order_id,payload_hash,symbol,side,quantity,price,trade_date,status,reason,created_at,updated_at) VALUES('sell','a','sell','old','SH.600000','SELL',40,900,'2026-10-02','ACCEPTED','old','old','old')")
        c.execute("INSERT INTO lot_reservations VALUES('sell','lot',40)")
        ledger.event(c,'a','ACCOUNT_OPENED',cash_delta=500000,details={'name':'old'})
        ledger.event(c,'a','ORDER_ACCEPTED',order_id='buy',symbol='SH.600000',trade_date='2026-10-01',frozen_cash_delta=100500)
        ledger.event(c,'a','FILL',order_id='buy',symbol='SH.600000',trade_date='2026-10-01',quantity_delta=100,cash_delta=-100500,frozen_cash_delta=-100500,details={'fill_id':'fill','execution_id':'execution'})
        ledger.event(c,'a','ORDER_ACCEPTED',order_id='sell',symbol='SH.600000',trade_date='2026-10-02',frozen_quantity_delta=40)
    return path


def facts(path):
    with sqlite3.connect(path) as c:
        return {t:sorted(c.execute('SELECT * FROM '+t).fetchall(),key=repr) for t in BASE_TABLES}


def test_registered_upgrade_preserves_all_old_rows_and_reservation_fk(tmp_path):
    path=old_database(tmp_path);before=facts(path)
    controller._migration({'manifest':{'migrations':[MIGRATION]}},tmp_path,{})
    assert facts(path)==before
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(1,)
        validate_schema(c)
        assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert c.execute("SELECT source_kind,source_key FROM ledger_lot_origins WHERE lot_id='lot'").fetchone()==('FILL','fill')
        assert c.execute("SELECT remaining_cents FROM ledger_reference_adjustments WHERE lot_id='lot'").fetchone()==(0,)
        assert next(r for r in c.execute('PRAGMA table_info(lots)') if r[1]=='fill_id')[3]==0
    # Registered repeat validates the completed schema without replaying writes.
    controller._migration({'manifest':{'migrations':[MIGRATION]}},tmp_path,{})
    assert facts(path)==before


def test_upgrade_failure_rolls_back_old_schema_and_all_facts(tmp_path,monkeypatch):
    path=old_database(tmp_path);before=facts(path)
    from apps.api import ledger_monthly_reports
    def fail_schema(c):raise RuntimeError('injected after account table migration')
    monkeypatch.setattr(ledger_monthly_reports,'apply_schema',fail_schema)
    with pytest.raises(RuntimeError,match='injected'):
        controller._migration({'manifest':{'migrations':[MIGRATION]}},tmp_path,{})
    assert facts(path)==before
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(0,)
        assert next(r for r in c.execute('PRAGMA table_info(lots)') if r[1]=='fill_id')[3]==1
        assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'ledger_monthly_%' OR name='ledger_account_protocols'").fetchall()


def test_old_database_read_does_not_silently_apply_migration(tmp_path):
    path=old_database(tmp_path)
    with sqlite3.connect(path) as c:
        ledger.schema(c)
        assert c.execute('PRAGMA user_version').fetchone()==(0,)
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='ledger_account_protocols'").fetchone()
