-- Exact v46 base schema from e725e4c0315863080f4aa1983181eb7801f802c3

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
    