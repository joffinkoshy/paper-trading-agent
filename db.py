"""SQLite database for the paper-trading-agent v2.

PAPER TRADING ONLY. Simulated trades, no broker, no real orders.

This module owns ALL SQL (ARCHITECTURE.md section 1, ``db.py`` row):
no other module opens sqlite3 directly. The database file is ``agent.db``
in this directory and replaces the v1 JSON state files (``portfolio.json`` /
``memory.json`` are kept in the repo as history but are no longer read).

Schema — ARCHITECTURE.md section 2, column-for-column for the six tables
it lists there, plus ``observations`` (named in the section 1 module table
as the seventh table, but with no columns given in section 2). The
``observations`` columns below are therefore this module's own design for
the planner loop's per-step observations (ARCHITECTURE.md section 3,
step 5: each tool-call result feeds the next observation), and are marked
as such — they are not quoted from section 2.

Timestamps are ISO-8601 text (``YYYY-MM-DD HH:MM:SS`` in Asia/Kolkata
unless noted). JSON blobs (``*_json`` columns) are stored as text.

Contract: ``connect()`` and ``init_db()``.
"""

import os
import sqlite3

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")

TABLES = (
    "trades",
    "episodes",
    "lessons",
    "strategies",
    "journal",
    "runs",
    "observations",
    "embeddings",
)

SCHEMA_SQL = """
-- ARCHITECTURE.md section 2: trades
CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT,
    symbol          TEXT,
    side            TEXT,       -- BUY / SELL
    qty             INTEGER,
    price           REAL,
    stop            REAL,       -- bracket stop-loss price (NULL if none)
    target          REAL,       -- bracket target price (NULL if none)
    strategy        TEXT,       -- strategy name, e.g. 'orb', 'graham_value'
    mode            TEXT,       -- 'value' | 'intraday'
    cost            REAL,       -- Indian cost model total for this leg (INR)
    reason          TEXT,
    status          TEXT,       -- e.g. 'open' | 'closed' | 'cancelled'
    exit_price      REAL,
    exit_ts         TEXT,
    pnl             REAL,       -- realised P&L before costs (INR)
    pnl_after_costs REAL        -- realised P&L after costs (INR)
);

-- ARCHITECTURE.md section 2: episodes
CREATE TABLE IF NOT EXISTS episodes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER,
    ts          TEXT,
    symbol      TEXT,
    goal        TEXT,
    steps_json  TEXT,           -- JSON list of planner steps
    outcome     TEXT,           -- e.g. 'pass' | 'fail' | 'stopped'
    reflection  TEXT            -- Reflexion-style verbal critique
);

-- ARCHITECTURE.md section 2: lessons
CREATE TABLE IF NOT EXISTS lessons (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts      TEXT,
    symbol          TEXT,
    setup           TEXT,       -- strategy/setup the lesson applies to
    what_failed     TEXT,
    why             TEXT,
    change          TEXT,       -- what changes as a result
    applied_count   INTEGER NOT NULL DEFAULT 0,
    last_applied_ts TEXT
);

-- ARCHITECTURE.md section 2: strategies
CREATE TABLE IF NOT EXISTS strategies (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT UNIQUE,
    mode         TEXT,           -- 'value' | 'intraday'
    source_url   TEXT,
    source_desc  TEXT,
    rules_json   TEXT,           -- JSON encoding of the testable rule set
    status       TEXT,           -- e.g. 'candidate' | 'active' | 'disabled'
    backtest_json TEXT,          -- JSON backtest report
    created_ts   TEXT
);

-- ARCHITECTURE.md section 2: journal
CREATE TABLE IF NOT EXISTS journal (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT,
    kind    TEXT,               -- signal | rejection | fill | halt | review
    symbol  TEXT,
    text    TEXT
);

-- ARCHITECTURE.md section 2: runs
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_ts  TEXT,
    ended_ts    TEXT,
    goal        TEXT,
    mode        TEXT,           -- 'value' | 'intraday'
    steps       INTEGER,
    status      TEXT,           -- e.g. 'running' | 'pass' | 'fail' | 'stopped'
    summary_json TEXT           -- JSON run summary / RunReport
);

-- NOT specified column-by-column in ARCHITECTURE.md section 2 (named only
-- in the section 1 module table). Schema designed here for the planner
-- loop (section 3): one row per observation fed back into the loop —
-- a tool result, a market read, or a memory recall.
CREATE TABLE IF NOT EXISTS observations (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id    INTEGER,
    ts        TEXT,
    step      INTEGER,          -- planner step number within the run
    symbol    TEXT,
    kind      TEXT,             -- e.g. 'tool_result' | 'market' | 'recall'
    detail    TEXT,
    data_json TEXT              -- JSON payload of the observation
);

CREATE INDEX IF NOT EXISTS idx_trades_symbol_ts ON trades (symbol, ts);
CREATE INDEX IF NOT EXISTS idx_episodes_run_id ON episodes (run_id);
CREATE INDEX IF NOT EXISTS idx_lessons_symbol_setup ON lessons (symbol, setup);
CREATE INDEX IF NOT EXISTS idx_journal_ts_kind ON journal (ts, kind);
CREATE INDEX IF NOT EXISTS idx_observations_run_step ON observations (run_id, step);
CREATE INDEX IF NOT EXISTS idx_runs_started_ts ON runs (started_ts);

-- Vector / lexical retrieval for memory.py (workstream 4). One row per
-- embedded lesson/episode. ``vector`` is a little-endian float32 blob of
-- length ``dim``; ``model`` names the backend that produced it
-- ("tfidf" for the stdlib TF-IDF backend, or a sentence-transformers
-- model id such as "all-MiniLM-L6-v2" when that backend is available).
-- Rows are replaced wholesale by ``memory.reindex_embeddings`` and
-- deleted when their lesson/episode is pruned by ``consolidate``.
CREATE TABLE IF NOT EXISTS embeddings (
    row_kind    TEXT,           -- 'lessons' | 'episodes'
    row_id      INTEGER,
    model       TEXT,
    dim         INTEGER,
    vector      BLOB,
    updated_ts  TEXT,
    PRIMARY KEY (row_kind, row_id)
);
CREATE INDEX IF NOT EXISTS idx_embeddings_kind_model
    ON embeddings (row_kind, model);
"""


def connect(path=None):
    """Open a connection to the agent database.

    ``path`` defaults to ``agent.db`` next to this file. The connection
    uses ``sqlite3.Row`` rows (column access by name) and enables foreign
    key enforcement. The caller owns closing it. Does NOT create tables —
    use :func:`init_db` for that.
    """
    conn = sqlite3.connect(path or DEFAULT_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path=None):
    """Create the database (if needed) and all tables, idempotently.

    Safe to call on an existing database: every statement is
    ``CREATE TABLE / INDEX IF NOT EXISTS``. Returns an open connection
    to the initialised database; the caller owns closing it.
    """
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    except Exception:
        conn.close()
        raise
    return conn


# ---------------------------------------------------------------------------
# Row helpers for the ``trades`` table (used by portfolio.py).
# ---------------------------------------------------------------------------

_TRADE_COLS = ("ts", "symbol", "side", "qty", "price", "stop", "target",
               "strategy", "mode", "cost", "reason", "status",
               "exit_price", "exit_ts", "pnl", "pnl_after_costs")


def add_trade(conn, trade):
    """Insert one trade row (dict of ``trades`` columns). Returns the new id.

    Only columns in the ARCHITECTURE.md section 2 schema are accepted;
    unknown keys are ignored, not inserted. Commits before returning.
    """
    cols = [c for c in _TRADE_COLS if c in trade]
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO trades ({', '.join(cols)}) VALUES ({placeholders})",
        [trade[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def list_trades(conn, status=None, symbol=None):
    """Trade rows as a list of dicts, oldest first.

    ``status`` filters e.g. 'open' / 'closed'; ``symbol`` filters one
    symbol. Both filters are optional.
    """
    sql = "SELECT * FROM trades WHERE 1=1"
    args = []
    if status is not None:
        sql += " AND status = ?"
        args.append(status)
    if symbol is not None:
        sql += " AND symbol = ?"
        args.append(symbol)
    sql += " ORDER BY id"
    return [dict(r) for r in conn.execute(sql, args)]


def update_trade(conn, trade_id, fields):
    """Update columns of one trade row. ``fields`` is {column: value}.

    Only schema columns are accepted (unknown keys raise ValueError, so
    a typo can never silently update nothing or inject SQL). Commits
    before returning. Returns the number of rows updated (0 or 1).
    """
    unknown = [k for k in fields if k not in _TRADE_COLS]
    if unknown:
        raise ValueError(f"update_trade: unknown trade column(s): {unknown}")
    if not fields:
        return 0
    assignments = ", ".join(f"{k} = ?" for k in fields)
    cur = conn.execute(
        f"UPDATE trades SET {assignments} WHERE id = ?",
        list(fields.values()) + [trade_id])
    conn.commit()
    return cur.rowcount


if __name__ == "__main__":
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB_PATH
    conn = init_db(target)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    print(f"initialised {target}: {[r['name'] for r in rows]}")
    conn.close()
