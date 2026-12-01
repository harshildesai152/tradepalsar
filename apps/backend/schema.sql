-- Sectorial OI Analytics Database Schema (PostgreSQL / Neon)

CREATE TABLE IF NOT EXISTS sectorial_oi_snapshots (
    id SERIAL PRIMARY KEY,
    trade_date DATE NOT NULL,
    ts TIMESTAMPTZ NOT NULL,
    token VARCHAR(32) NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    sector VARCHAR(32) NOT NULL,
    expiry DATE NOT NULL,
    oi FLOAT NOT NULL DEFAULT 0.0,
    lot_size INT NOT NULL DEFAULT 1,
    ltp FLOAT NOT NULL DEFAULT 0.0,
    side VARCHAR(8) NOT NULL DEFAULT 'CE',
    CONSTRAINT uq_sectorial_oi_snapshot UNIQUE (trade_date, ts, token)
);

CREATE INDEX IF NOT EXISTS ix_sectorial_oi_date_sector ON sectorial_oi_snapshots(trade_date, sector);
CREATE INDEX IF NOT EXISTS ix_sectorial_oi_date_ts ON sectorial_oi_snapshots(trade_date, ts);

CREATE TABLE IF NOT EXISTS sectorial_oi_baseline (
    id SERIAL PRIMARY KEY,
    trade_date DATE NOT NULL,
    token VARCHAR(32) NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    expiry DATE NOT NULL,
    side VARCHAR(8) NOT NULL DEFAULT 'CE',
    oi FLOAT NOT NULL DEFAULT 0.0,
    lot_size INT NOT NULL DEFAULT 1,
    ltp FLOAT NOT NULL DEFAULT 0.0,
    CONSTRAINT uq_sectorial_baseline UNIQUE (trade_date, token)
);

CREATE INDEX IF NOT EXISTS ix_sectorial_baseline_date ON sectorial_oi_baseline(trade_date);
