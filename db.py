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
    "diagnoses",
    "strategy_variants",
    "specialists",
    "ir_programs",
    "reflections",
    "hypotheses",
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

-- Critic/Diagnosis agent (diagnosis.py): one row per diagnosis of a
-- backtest / walk-forward report or a planner run. The *_json columns
-- hold the matching sub-dicts of the diagnosis dict (see diagnosis.py).
CREATE TABLE IF NOT EXISTS diagnoses (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts          TEXT,
    kind                TEXT,       -- 'backtest' | 'walkforward' | 'run'
    subject             TEXT,       -- strategy name (backtest) or run id (run)
    verdict             TEXT,       -- copied from the report / run status
    summary             TEXT,       -- 2-4 sentence plain-language summary
    cost_json           TEXT,
    regime_json         TEXT,
    source_json         TEXT,
    per_trade_json      TEXT,
    statistical_json    TEXT,
    recommendations_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_diagnoses_subject_ts
    ON diagnoses (subject, created_ts);

-- Strategy Designer / Innovator (innovator.py): one row per mutated or
-- invented strategy variant that was walk-forward backtested. A variant
-- is kept (status 'active') only when its out-of-sample expectancy
-- after Indian costs is > 0 over >= 10 OOS round trips; otherwise it is
-- 'disabled' with the diagnosis id that explains why. ``parent_strategy``
-- is the strategy the variant was derived from, or 'invented' for a
-- novel rule combination with no parent. ``mode`` is 'mutation' |
-- 'discovery' | 'invention'. ``rules_json`` holds the variant's rule
-- list (and, for stacked mutations, its lineage). ``is_return_pct`` is
-- the mean in-sample return across walk-forward folds, when recorded.
CREATE TABLE IF NOT EXISTS strategy_variants (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts          TEXT,
    parent_strategy     TEXT,       -- strategy mutated, or 'invented'
    variant_name        TEXT,       -- runtime registry name, e.g. 'vwap_pullback_adx_gate'
    change_made         TEXT,       -- the one change vs the parent, in plain language
    hypothesis          TEXT,       -- why the change was expected to help
    mode                TEXT,       -- 'mutation' | 'discovery' | 'invention'
    rules_json          TEXT,       -- JSON list of the variant's rules
    status              TEXT,       -- 'active' | 'disabled' | 'candidate'
    is_return_pct       REAL,       -- mean in-sample return % across WF folds
    oos_return_pct      REAL,       -- mean out-of-sample return % across WF folds
    oos_expectancy_rs   REAL,       -- pooled OOS expectancy per round trip, after costs (Rs)
    oos_round_trips     INTEGER,    -- pooled OOS round trips
    wfe                 REAL,       -- walk-forward efficiency (mean OOS / mean IS return)
    holdout_return_pct  REAL,       -- final hold-out segment return %
    diagnosis_id        INTEGER,    -- diagnoses.id explaining the WF result, if stored
    source              TEXT        -- e.g. 'diagnosis:<id>' | 'discover_conditions' | 'invent:<hypothesis>'
);
CREATE INDEX IF NOT EXISTS idx_variants_parent_ts
    ON strategy_variants (parent_strategy, created_ts);
CREATE INDEX IF NOT EXISTS idx_variants_name
    ON strategy_variants (variant_name);

-- Specialist pool registry (TradingTeam-style orchestration, pool.py):
-- one row per specialist that can be picked for a decision — an
-- analyst, a strategy (base, researched, or innovator variant), a
-- debater, the Critic, or the Risk agent. ``weight`` is the pool
-- weight used when combining specialists; ``decisions`` / ``correct``
-- / ``wrong`` are the specialist's recorded track record, counted
-- ONLY from real recorded outcomes (see pool.py) — never invented.
-- ``suited_regimes`` / ``suited_modes`` are JSON lists, e.g.
-- ["trending"], ["ranging"], ["trending","ranging"]; modes e.g.
-- ["intraday"]. ``kind`` is 'analyst' | 'strategy' | 'debater' |
-- 'critic' | 'risk' | 'memory'. ``status`` is 'active' | 'demoted' |
-- 'retired'. ``last_outcome`` is the latest recorded verdict
-- ('PASS' | 'FAIL') or NULL when no outcome has been recorded yet.
CREATE TABLE IF NOT EXISTS specialists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE,
    kind TEXT,
    role TEXT,
    suited_regimes TEXT,
    suited_modes TEXT,
    weight REAL NOT NULL DEFAULT 1.0,
    decisions INTEGER NOT NULL DEFAULT 0,
    correct INTEGER NOT NULL DEFAULT 0,
    wrong INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    last_outcome TEXT,
    created_ts TEXT,
    updated_ts TEXT
);
CREATE INDEX IF NOT EXISTS idx_specialists_kind_status
    ON specialists (kind, status);

-- IR (Information Retrieval) programs: a generated program (a
-- retrieval / research plan) produced for one decision, with its
-- inputs and outputs. ``status`` is 'generated' | 'executed' |
-- 'replayed'.
CREATE TABLE IF NOT EXISTS ir_programs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts TEXT,
    decision_id TEXT,
    symbol TEXT,
    mode TEXT,
    market_state_json TEXT,
    program_json TEXT,
    inputs_json TEXT,
    outputs_json TEXT,
    status TEXT
);
CREATE INDEX IF NOT EXISTS idx_ir_programs_symbol_ts
    ON ir_programs (symbol, created_ts);

-- Reflections: what was learned from one decision's outcome, and
-- what changes as a result. ``decision_kind`` is 'trade' | 'proposal'
-- | 'debate' | 'team' | 'variant'. ``outcome`` is 'right' | 'wrong' |
-- 'inconclusive'. ``journal_id`` links to the journal row that
-- recorded the reflection, when one exists.
CREATE TABLE IF NOT EXISTS reflections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts TEXT,
    decision_id TEXT,
    decision_kind TEXT,
    subject TEXT,
    outcome TEXT,
    outcome_detail TEXT,
    what_learned TEXT,
    changes_json TEXT,
    journal_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_reflections_subject_ts
    ON reflections (subject, created_ts);

-- Hypotheses from the paper-reading researcher (papers.py): one row
-- per testable hypothesis derived from a paper's MECHANISM (why the
-- effect should exist, under what conditions) — not just its rules.
-- ``status`` is 'proposed' | 'testing' | 'confirmed' | 'refuted' |
-- 'inconclusive'. ``result_json`` holds the latest test outcome
-- (walk-forward numbers, diagnosis id, mutation round, and — for a
-- hypothesis the indicator library cannot encode — {"encodable":
-- false, "reason": ...}); it is never a substitute for the status.
-- ``mechanism_kind`` is the rule-based classification papers.py
-- assigned (e.g. 'time_series_momentum', 'mean_reversion',
-- 'orchestration', 'ml_architecture'); ``prediction`` is the
-- falsifiable prediction; ``conditions`` states the symbols / regime /
-- horizon the prediction is claimed under.
CREATE TABLE IF NOT EXISTS hypotheses (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    paper           TEXT,       -- paper title
    arxiv_id        TEXT,       -- e.g. '1702.07374v1'
    mechanism       TEXT,       -- 2-3 sentence mechanism summary
    mechanism_kind  TEXT,       -- rule-based classification, or NULL
    prediction      TEXT,       -- falsifiable prediction
    conditions      TEXT,       -- symbols / regime / horizon it holds under
    status          TEXT NOT NULL DEFAULT 'proposed',
    created_ts      TEXT,
    updated_ts      TEXT,
    result_json     TEXT        -- JSON test outcome / encoding verdict
);
CREATE INDEX IF NOT EXISTS idx_hypotheses_status_ts
    ON hypotheses (status, created_ts);
CREATE INDEX IF NOT EXISTS idx_hypotheses_arxiv_id
    ON hypotheses (arxiv_id);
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


# ---------------------------------------------------------------------------
# Row helpers for the ``diagnoses`` table (used by diagnosis.py).
# ---------------------------------------------------------------------------

_DIAGNOSIS_COLS = ("created_ts", "kind", "subject", "verdict", "summary",
                   "cost_json", "regime_json", "source_json",
                   "per_trade_json", "statistical_json",
                   "recommendations_json")


def add_diagnosis(conn, d):
    """Insert one diagnosis row (dict of ``diagnoses`` columns, JSON
    sub-dicts already serialised to text by the caller — or pass dicts
    and they are serialised here). Returns the new id. Commits before
    returning. Follows the add_trade style: only schema columns are
    accepted; unknown keys are ignored, not inserted.
    """
    import json as _json

    row = {}
    for c in _DIAGNOSIS_COLS:
        if c not in d:
            continue
        v = d[c]
        if c.endswith("_json") and isinstance(v, (dict, list)):
            v = _json.dumps(v, default=str)
        row[c] = v
    cols = list(row)
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO diagnoses ({', '.join(cols)}) VALUES ({placeholders})",
        [row[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def list_diagnoses(conn, subject=None):
    """Diagnosis rows as a list of dicts, newest first.

    ``subject`` filters one strategy name (or run id for kind='run').
    JSON sub-dict columns are parsed back to dicts/lists where possible;
    unparseable text is left as-is.
    """
    import json as _json

    sql = "SELECT * FROM diagnoses WHERE 1=1"
    args = []
    if subject is not None:
        sql += " AND subject = ?"
        args.append(subject)
    sql += " ORDER BY created_ts DESC, id DESC"
    out = []
    for r in conn.execute(sql, args):
        row = dict(r)
        for c in _DIAGNOSIS_COLS:
            if c.endswith("_json") and isinstance(row.get(c), str):
                try:
                    row[c] = _json.loads(row[c])
                except (ValueError, TypeError):
                    pass
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# Row helpers for the ``strategy_variants`` table (used by innovator.py).
# ---------------------------------------------------------------------------

_STRATEGY_VARIANT_COLS = (
    "created_ts", "parent_strategy", "variant_name", "change_made",
    "hypothesis", "mode", "rules_json", "status", "is_return_pct",
    "oos_return_pct", "oos_expectancy_rs", "oos_round_trips", "wfe",
    "holdout_return_pct", "diagnosis_id", "source")


def add_strategy_variant(conn, row):
    """Insert one strategy-variant row (dict of ``strategy_variants``
    columns). ``rules_json`` may be passed as a list/dict and is
    serialised here. Returns the new id. Commits before returning.
    Follows the add_diagnosis style: only schema columns are accepted;
    unknown keys are ignored, not inserted.
    """
    import json as _json

    data = {}
    for c in _STRATEGY_VARIANT_COLS:
        if c not in row:
            continue
        v = row[c]
        if c == "rules_json" and isinstance(v, (dict, list)):
            v = _json.dumps(v, default=str)
        data[c] = v
    cols = list(data)
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO strategy_variants ({', '.join(cols)}) "
        f"VALUES ({placeholders})",
        [data[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def list_strategy_variants(conn, parent=None):
    """Strategy-variant rows as a list of dicts, newest first.

    ``parent`` filters one parent strategy name (or 'invented').
    ``rules_json`` is parsed back to a list where possible; unparseable
    text is left as-is.
    """
    import json as _json

    sql = "SELECT * FROM strategy_variants WHERE 1=1"
    args = []
    if parent is not None:
        sql += " AND parent_strategy = ?"
        args.append(parent)
    sql += " ORDER BY created_ts DESC, id DESC"
    out = []
    for r in conn.execute(sql, args):
        row = dict(r)
        if isinstance(row.get("rules_json"), str):
            try:
                row["rules_json"] = _json.loads(row["rules_json"])
            except (ValueError, TypeError):
                pass
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# Row helpers for the ``specialists`` table (used by pool.py).
# ---------------------------------------------------------------------------

_SPECIALIST_COLS = (
    "name", "kind", "role", "suited_regimes", "suited_modes", "weight",
    "decisions", "correct", "wrong", "status", "last_outcome",
    "created_ts", "updated_ts")

_SPECIALIST_UPDATE_COLS = (
    "weight", "decisions", "correct", "wrong", "status", "last_outcome",
    "updated_ts", "suited_regimes", "suited_modes")


def _json_or_text(value):
    """Serialise a dict/list to JSON text; pass anything else through."""
    import json as _json

    if isinstance(value, (dict, list)):
        return _json.dumps(value, default=str)
    return value


def _parse_json_col(row, col):
    """Parse a JSON text column back to a list/dict where possible;
    unparseable text is left as-is."""
    import json as _json

    if isinstance(row.get(col), str):
        try:
            row[col] = _json.loads(row[col])
        except (ValueError, TypeError):
            pass
    return row


def add_specialist(conn, spec):
    """Insert one specialist row (dict of ``specialists`` columns).
    ``suited_regimes`` / ``suited_modes`` may be passed as lists and
    are serialised here. Returns the new id. Commits before returning.
    Follows the add_diagnosis style: only schema columns are accepted;
    unknown keys are ignored, not inserted.
    """
    row = {}
    for c in _SPECIALIST_COLS:
        if c not in spec:
            continue
        v = spec[c]
        if c in ("suited_regimes", "suited_modes"):
            v = _json_or_text(v)
        row[c] = v
    cols = list(row)
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO specialists ({', '.join(cols)}) VALUES ({placeholders})",
        [row[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def list_specialists(conn, kind=None, status=None):
    """Specialist rows as a list of dicts, ordered by name.

    ``kind`` filters e.g. 'analyst' / 'strategy' / 'debater';
    ``status`` filters e.g. 'active' / 'demoted' / 'retired'. Both
    filters are optional. ``suited_regimes`` / ``suited_modes`` are
    parsed back to lists where possible.
    """
    sql = "SELECT * FROM specialists WHERE 1=1"
    args = []
    if kind is not None:
        sql += " AND kind = ?"
        args.append(kind)
    if status is not None:
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY name"
    out = []
    for r in conn.execute(sql, args):
        row = dict(r)
        _parse_json_col(row, "suited_regimes")
        _parse_json_col(row, "suited_modes")
        out.append(row)
    return out


def get_specialist(conn, name):
    """One specialist row by name, as a dict, or None if not present.
    ``suited_regimes`` / ``suited_modes`` are parsed back to lists
    where possible.
    """
    r = conn.execute(
        "SELECT * FROM specialists WHERE name = ?", (name,)).fetchone()
    if r is None:
        return None
    row = dict(r)
    _parse_json_col(row, "suited_regimes")
    _parse_json_col(row, "suited_modes")
    return row


def update_specialist(conn, specialist_id, fields):
    """Update columns of one specialist row. ``fields`` is {column: value}.

    Only the allowlisted columns are accepted (unknown keys raise
    ValueError, so a typo can never silently update nothing or inject
    SQL). ``suited_regimes`` / ``suited_modes`` may be passed as lists
    and are serialised here. Commits before returning. Returns the
    number of rows updated (0 or 1). Follows the update_trade style.
    """
    unknown = [k for k in fields if k not in _SPECIALIST_UPDATE_COLS]
    if unknown:
        raise ValueError(
            f"update_specialist: unknown specialist column(s): {unknown}")
    if not fields:
        return 0
    values = []
    for k, v in fields.items():
        if k in ("suited_regimes", "suited_modes"):
            v = _json_or_text(v)
        values.append(v)
    assignments = ", ".join(f"{k} = ?" for k in fields)
    cur = conn.execute(
        f"UPDATE specialists SET {assignments} WHERE id = ?",
        values + [specialist_id])
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------------------
# Row helpers for the ``ir_programs`` table.
# ---------------------------------------------------------------------------

_IR_PROGRAM_COLS = (
    "created_ts", "decision_id", "symbol", "mode", "market_state_json",
    "program_json", "inputs_json", "outputs_json", "status")

_IR_PROGRAM_UPDATE_COLS = ("outputs_json", "status")


def add_ir_program(conn, prog):
    """Insert one IR-program row (dict of ``ir_programs`` columns).
    The ``*_json`` columns may be passed as dicts/lists and are
    serialised here. Returns the new id. Commits before returning.
    Follows the add_diagnosis style: only schema columns are accepted;
    unknown keys are ignored, not inserted.
    """
    row = {}
    for c in _IR_PROGRAM_COLS:
        if c not in prog:
            continue
        v = prog[c]
        if c.endswith("_json"):
            v = _json_or_text(v)
        row[c] = v
    cols = list(row)
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO ir_programs ({', '.join(cols)}) VALUES ({placeholders})",
        [row[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def get_ir_program(conn, program_id):
    """One IR-program row by id, as a dict, or None if not present.
    The ``*_json`` columns are parsed back to dicts/lists where
    possible; unparseable text is left as-is.
    """
    r = conn.execute(
        "SELECT * FROM ir_programs WHERE id = ?", (program_id,)).fetchone()
    if r is None:
        return None
    row = dict(r)
    for c in _IR_PROGRAM_COLS:
        if c.endswith("_json"):
            _parse_json_col(row, c)
    return row


def list_ir_programs(conn, symbol=None):
    """IR-program rows as a list of dicts, newest first.

    ``symbol`` filters one symbol. The ``*_json`` columns are parsed
    back to dicts/lists where possible; unparseable text is left as-is.
    """
    sql = "SELECT * FROM ir_programs WHERE 1=1"
    args = []
    if symbol is not None:
        sql += " AND symbol = ?"
        args.append(symbol)
    sql += " ORDER BY created_ts DESC, id DESC"
    out = []
    for r in conn.execute(sql, args):
        row = dict(r)
        for c in _IR_PROGRAM_COLS:
            if c.endswith("_json"):
                _parse_json_col(row, c)
        out.append(row)
    return out


def update_ir_program(conn, program_id, fields):
    """Update columns of one IR-program row. ``fields`` is {column: value}.

    Only the allowlisted columns (``outputs_json``, ``status``) are
    accepted (unknown keys raise ValueError). ``outputs_json`` may be
    passed as a dict/list and is serialised here. Commits before
    returning. Returns the number of rows updated (0 or 1). Follows
    the update_trade style.
    """
    unknown = [k for k in fields if k not in _IR_PROGRAM_UPDATE_COLS]
    if unknown:
        raise ValueError(
            f"update_ir_program: unknown ir_programs column(s): {unknown}")
    if not fields:
        return 0
    values = []
    for k, v in fields.items():
        if k == "outputs_json":
            v = _json_or_text(v)
        values.append(v)
    assignments = ", ".join(f"{k} = ?" for k in fields)
    cur = conn.execute(
        f"UPDATE ir_programs SET {assignments} WHERE id = ?",
        values + [program_id])
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------------------
# Row helpers for the ``reflections`` table.
# ---------------------------------------------------------------------------

_REFLECTION_COLS = (
    "created_ts", "decision_id", "decision_kind", "subject", "outcome",
    "outcome_detail", "what_learned", "changes_json", "journal_id")


def add_reflection(conn, refl):
    """Insert one reflection row (dict of ``reflections`` columns).
    ``changes_json`` may be passed as a dict/list and is serialised
    here. Returns the new id. Commits before returning. Follows the
    add_diagnosis style: only schema columns are accepted; unknown
    keys are ignored, not inserted.
    """
    row = {}
    for c in _REFLECTION_COLS:
        if c not in refl:
            continue
        v = refl[c]
        if c == "changes_json":
            v = _json_or_text(v)
        row[c] = v
    cols = list(row)
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO reflections ({', '.join(cols)}) VALUES ({placeholders})",
        [row[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def list_reflections(conn, subject=None):
    """Reflection rows as a list of dicts, newest first.

    ``subject`` filters one subject (strategy / specialist / decision
    name). ``changes_json`` is parsed back to a dict/list where
    possible; unparseable text is left as-is.
    """
    sql = "SELECT * FROM reflections WHERE 1=1"
    args = []
    if subject is not None:
        sql += " AND subject = ?"
        args.append(subject)
    sql += " ORDER BY created_ts DESC, id DESC"
    out = []
    for r in conn.execute(sql, args):
        row = dict(r)
        _parse_json_col(row, "changes_json")
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# Row helpers for the ``hypotheses`` table (used by papers.py /
# hypothesise.py).
# ---------------------------------------------------------------------------

_HYPOTHESIS_COLS = (
    "paper", "arxiv_id", "mechanism", "mechanism_kind", "prediction",
    "conditions", "status", "created_ts", "updated_ts", "result_json")

_HYPOTHESIS_UPDATE_COLS = (
    "mechanism", "mechanism_kind", "prediction", "conditions", "status",
    "updated_ts", "result_json")

_HYPOTHESIS_STATUSES = (
    "proposed", "testing", "confirmed", "refuted", "inconclusive")


def add_hypothesis(conn, hyp):
    """Insert one hypothesis row (dict of ``hypotheses`` columns).
    ``result_json`` may be passed as a dict/list and is serialised
    here. ``status`` defaults to 'proposed' when not given and must
    be one of the five statuses above (anything else raises
    ValueError). Returns the new id. Commits before returning.
    Follows the add_diagnosis style: only schema columns are accepted;
    unknown keys are ignored, not inserted.
    """
    row = {}
    for c in _HYPOTHESIS_COLS:
        if c not in hyp:
            continue
        v = hyp[c]
        if c == "result_json":
            v = _json_or_text(v)
        row[c] = v
    if "status" not in row:
        row["status"] = "proposed"
    if row["status"] not in _HYPOTHESIS_STATUSES:
        raise ValueError(
            f"add_hypothesis: unknown status {row['status']!r} "
            f"(must be one of {_HYPOTHESIS_STATUSES})")
    cols = list(row)
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO hypotheses ({', '.join(cols)}) VALUES ({placeholders})",
        [row[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def get_hypothesis(conn, hypothesis_id):
    """One hypothesis row by id, as a dict, or None if not present.
    ``result_json`` is parsed back to a dict/list where possible;
    unparseable text is left as-is.
    """
    r = conn.execute(
        "SELECT * FROM hypotheses WHERE id = ?", (hypothesis_id,)).fetchone()
    if r is None:
        return None
    row = dict(r)
    _parse_json_col(row, "result_json")
    return row


def list_hypotheses(conn, status=None, arxiv_id=None):
    """Hypothesis rows as a list of dicts, newest first.

    ``status`` filters e.g. 'proposed' / 'confirmed'; ``arxiv_id``
    filters one paper. Both filters are optional. ``result_json`` is
    parsed back to a dict/list where possible; unparseable text is
    left as-is.
    """
    sql = "SELECT * FROM hypotheses WHERE 1=1"
    args = []
    if status is not None:
        sql += " AND status = ?"
        args.append(status)
    if arxiv_id is not None:
        sql += " AND arxiv_id = ?"
        args.append(arxiv_id)
    sql += " ORDER BY created_ts DESC, id DESC"
    out = []
    for r in conn.execute(sql, args):
        row = dict(r)
        _parse_json_col(row, "result_json")
        out.append(row)
    return out


def update_hypothesis(conn, hypothesis_id, fields):
    """Update columns of one hypothesis row. ``fields`` is {column:
    value}.

    Only the allowlisted columns are accepted (unknown keys raise
    ValueError, so a typo can never silently update nothing or inject
    SQL); ``status`` must be one of the five statuses above.
    ``result_json`` may be passed as a dict/list and is serialised
    here. Commits before returning. Returns the number of rows
    updated (0 or 1). Follows the update_trade style.
    """
    unknown = [k for k in fields if k not in _HYPOTHESIS_UPDATE_COLS]
    if unknown:
        raise ValueError(
            f"update_hypothesis: unknown hypothesis column(s): {unknown}")
    if "status" in fields and fields["status"] not in _HYPOTHESIS_STATUSES:
        raise ValueError(
            f"update_hypothesis: unknown status {fields['status']!r} "
            f"(must be one of {_HYPOTHESIS_STATUSES})")
    if not fields:
        return 0
    values = []
    for k, v in fields.items():
        if k == "result_json":
            v = _json_or_text(v)
        values.append(v)
    assignments = ", ".join(f"{k} = ?" for k in fields)
    cur = conn.execute(
        f"UPDATE hypotheses SET {assignments} WHERE id = ?",
        values + [hypothesis_id])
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
