"""Memory for the paper-trading-agent v2 — four tiers over SQLite.

PAPER TRADING ONLY. Simulated trades, no broker, no real orders.

Tiers (ARCHITECTURE.md section 1, ``memory.py`` row; checklist sections 6-8):
  * working    — in-run buffer only, lost when the run ends (checklist 6.1).
  * episodic   — ``episodes`` table: timestamped (goal, steps, outcome,
                 reflection), retrievable by symbol / time (checklist 6.2).
  * semantic   — ``lessons`` table: distilled facts detached from any single
                 event (checklist 6.3). Written here and by ``learning.py``.
  * procedural — ``strategies`` table: the skill library of named, tested
                 rule sets (checklist 6.4). Written by ``strategies.py`` /
                 ``research.py``; read here.

Retrieval (checklist 6.5): hybrid — vector similarity + keyword +
symbol + recency, with re-ranking. The vector backend is whichever
:class:`EmbeddingBackend` is available in this environment:

  * neural — ``sentence-transformers`` (all-MiniLM-L6-v2) when the
    package is installed and its model loads (see ``requirements.txt``);
  * otherwise the stdlib TF-IDF backend
    (:class:`TfidfEmbeddingBackend`), which is **lexical vector
    retrieval, not neural semantic search** — it matches shared
    (stemmed) terms weighted by IDF, so it can surface a differently
    worded lesson only when the wording still shares discriminative
    terms. It is labelled as such everywhere it appears.

Vectors live in the ``embeddings`` table (``db.py``), one float32 blob
per lesson/episode row. ``recall()`` never crashes because a backend is
missing: with no backend it falls back to the keyword path. New rows
are embedded immediately when the neural backend is in use; with the
TF-IDF backend they are marked for lazy indexing and (re)built on the
next hybrid recall (the corpus is small, so a rebuild is cheap).

Consolidation (checklist 6.6): :func:`consolidate` summarises old episodes
into semantic lessons and prunes low-signal rows so the store does not
grow unboundedly. It never invents a cause: a consolidated lesson reports
only the observed counts and the episode ids it came from.

All persistence goes through ``db.py`` (``connect()`` / ``init_db()``) —
this module never imports sqlite3 and never creates tables itself. It is
a hard dependency: ``db.py`` must exist next to this file (it does in v2).

Usage (planner / agent code):
    from memory import Memory
    mem = Memory()                      # agent.db next to this file
    mem.remember_episode(run_id=3, symbol="TCS.NS", goal="intraday ORB",
                         steps=[...], outcome="fail",
                         reflection="Entered after the breakout faded.")
    mem.recall("ORB breakout failed", kind="episodes", symbol="TCS.NS")
    mem.consolidate()
"""

import json
import math
import os
import re
import struct
from collections import deque
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import db

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

# Consolidation policy (checklist 6.6). These are housekeeping choices,
# not market data: old episodes are summarised, not silently deleted, and
# only low-signal rows (no reflection, non-failure outcome) are pruned.
CONSOLIDATE_OLDER_THAN_DAYS = 30   # episodes older than this are summarised
PRUNE_OLDER_THAN_DAYS = 90         # low-signal episodes older than this go
MAX_EPISODES = 500                 # hard cap on the episodes table
MIN_GROUP_SIZE = 3                 # episodes needed before a pattern is a lesson
WORKING_CAPACITY = 50              # working-memory buffer size (checklist 6.1)

_STOPWORDS = frozenset(
    "a an the and or of to in on for with at by is was were be been it its "
    "this that these those i we you he she they as from re".split()
)

# Hybrid retrieval weights (checklist 6.5, workstream 4). The final
# score is VECTOR_WEIGHT * cosine + KEYWORD_WEIGHT * keyword share +
# RECENCY_WEIGHT * recency + SYMBOL_BONUS on a symbol match, so the
# maximum is 1.2. Vector similarity leads, keyword share keeps exact
# matches (e.g. a symbol or setup name) influential, recency breaks
# ties. A row with no keyword hit can still surface on vector
# similarity alone, but only above VECTOR_MIN_SIM.
VECTOR_WEIGHT = 0.5
KEYWORD_WEIGHT = 0.3
RECENCY_WEIGHT = 0.2
SYMBOL_BONUS = 0.2
VECTOR_MIN_SIM = 0.10


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts(ts):
    """Parse an ISO timestamp string; unparseable/missing -> None."""
    if not ts:
        return None
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=_TZ)
    except ValueError:
        return None


def _age_days(ts):
    dt = _parse_ts(ts)
    if dt is None:
        return 0.0
    return max(0.0, (datetime.now(_TZ) - dt).total_seconds() / 86400.0)


def _keywords(text):
    """Lowercased content words from free text (for keyword retrieval)."""
    words = re.findall(r"[a-z0-9]+(?:\.[a-z]+)?", (text or "").lower())
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


def _score(query_words, text, ts, symbol=None, row_symbol=None):
    """Retrieval score: keyword hits + symbol match + recency decay.

    Returns (score, keyword_hits). Recency is a tie-breaker, not the
    driver: a keyword-relevant old row beats a keyword-irrelevant new one.
    """
    hits = len(query_words & _keywords(text))
    recency = 1.0 / (1.0 + _age_days(ts))          # 1.0 today, ~0.03 at 30d
    symbol_bonus = 2.0 if (symbol and row_symbol == symbol) else 0.0
    return 3.0 * hits + symbol_bonus + recency, hits


def _hybrid_score(cos, hits, n_query_words, ts, symbol=None,
                  row_symbol=None):
    """Hybrid retrieval score: vector + keyword + recency + symbol.

    ``cos`` is cosine similarity in [0, 1] (clamped), ``hits`` is the
    keyword-hit count and ``n_query_words`` the query length, so the
    keyword term is the *share* of query words matched (0..1) rather
    than a raw count — a short, on-topic row is not beaten by a long
    row that happens to contain more query words. Weights are the
    VECTOR_/KEYWORD_/RECENCY_WEIGHT constants above.
    """
    kw_share = hits / max(1, n_query_words)
    recency = 1.0 / (1.0 + _age_days(ts))          # 1.0 today, ~0.03 at 30d
    sym = SYMBOL_BONUS if (symbol and row_symbol == symbol) else 0.0
    return (VECTOR_WEIGHT * max(0.0, min(1.0, cos))
            + KEYWORD_WEIGHT * kw_share
            + RECENCY_WEIGHT * recency + sym)


def _row_text(kind, row):
    """The text embedded / keyword-searched for one lesson/episode row."""
    if kind == "lessons":
        cols = ("setup", "what_failed", "why", "change")
    else:  # episodes
        cols = ("goal", "outcome", "reflection", "steps_json")
    return " ".join(str(row.get(c) or "") for c in cols)


def _pack_vector(vec):
    """A list of floats -> little-endian float32 blob for the DB."""
    return struct.pack(f"<{len(vec)}f", *vec)


def _unpack_vector(blob):
    """A float32 blob from the DB -> list of floats."""
    n = len(blob) // 4
    return list(struct.unpack(f"<{n}f", blob[: n * 4]))


def _cosine(a, b):
    """Cosine similarity of two equal-length float lists (0.0 if either
    is zero-length / zero-norm)."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


# ---------------------------------------------------------------------------
# Embedding backends (workstream 4). A backend encodes text to a dense
# float vector. Two implementations exist; :func:`get_embedding_backend`
# picks the neural one when it can run, otherwise the stdlib TF-IDF one.
# ---------------------------------------------------------------------------

_TFIDF_EXTRA_STOPWORDS = frozenset({"re", "vs"})


def _tfidf_tokens(text):
    """Tokens for the TF-IDF backend: lowercased words minus stopwords,
    with a light stemmer (``failed`` -> ``fail``, ``breakouts`` ->
    ``breakout``, ``chasing`` -> ``chas``). The stemmer is deliberately
    crude — what matters is that query and corpus are stemmed the same
    way, so matching terms still meet."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    out = []
    for w in words:
        if w in _STOPWORDS or w in _TFIDF_EXTRA_STOPWORDS or len(w) <= 1:
            continue
        if w.endswith("ing") and len(w) > 5:
            w = w[:-3]
        elif w.endswith("ed") and len(w) > 4:
            w = w[:-2]
        elif w.endswith("es") and len(w) > 4 and not w.endswith("sses"):
            w = w[:-2]
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        out.append(w)
    return out


class EmbeddingBackend:
    """Interface for a vector backend used by hybrid recall.

    ``model`` is stored in the ``embeddings`` table so a row is never
    scored against vectors from a different backend. ``fit`` is a no-op
    for backends that do not learn from the corpus (neural); the TF-IDF
    backend builds its vocabulary + IDF there.
    """

    name = "base"
    model = "base"
    dim = None

    def fit(self, texts):
        """(Re)build any corpus-derived state from ``texts``."""
        return None

    def encode(self, texts):
        """Encode a list of texts -> list of dense float vectors."""
        raise NotImplementedError


class TfidfEmbeddingBackend(EmbeddingBackend):
    """TF-IDF similarity (lexical vector retrieval, NOT neural semantic
    embeddings).

    Stdlib-only: sublinear TF (1 + log count), IDF = log((1+N)/(1+df))+1,
    L2-normalised dense vectors. Retrieval is cosine similarity over
    shared (stemmed) terms, so a differently worded query is retrieved
    only when it still shares discriminative terms with the stored text
    — e.g. ``failed`` / ``breakout`` match, but a true synonym with no
    shared term (``whipsaw`` for ``failed breakout``) scores 0. That
    limit is the difference from neural embeddings, and this class is
    labelled accordingly everywhere it is named.
    """

    name = "tfidf"
    model = "tfidf"

    def __init__(self):
        self.vocab = {}   # term -> column index
        self.idf = []     # per-column IDF weight
        self.dim = 0

    def fit(self, texts):
        """Build vocabulary + IDF from the corpus texts."""
        docs = [_tfidf_tokens(t) for t in texts]
        df = {}
        for toks in docs:
            for t in set(toks):
                df[t] = df.get(t, 0) + 1
        n = max(1, len(docs))
        self.vocab = {t: i for i, t in enumerate(sorted(df))}
        self.idf = [math.log((1 + n) / (1 + df[t])) + 1.0
                    for t in sorted(df)]
        self.dim = len(self.vocab)
        return self

    def encode(self, texts):
        """TF-IDF vectors (L2-normalised) for ``texts``.

        Terms outside the fitted vocabulary are ignored — a query word
        never seen in the corpus contributes nothing.
        """
        vecs = []
        for text in texts:
            vec = [0.0] * self.dim
            counts = {}
            for t in _tfidf_tokens(text):
                j = self.vocab.get(t)
                if j is not None:
                    counts[j] = counts.get(j, 0) + 1
            for j, c in counts.items():
                vec[j] = (1.0 + math.log(c)) * self.idf[j]
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [v / norm for v in vec]
            vecs.append(vec)
        return vecs


class SentenceTransformerBackend(EmbeddingBackend):
    """Neural semantic embeddings via ``sentence-transformers``.

    Only constructed when the package imports and the model loads;
    :func:`get_embedding_backend` catches every failure and falls back
    to TF-IDF, so a missing/broken install can never break recall.
    """

    name = "sentence-transformers"
    model = "all-MiniLM-L6-v2"

    def __init__(self, model_name="all-MiniLM-L6-v2"):
        from sentence_transformers import SentenceTransformer
        self.model = model_name
        self._st = SentenceTransformer(model_name)
        self.dim = self._st.get_sentence_embedding_dimension()

    def encode(self, texts):
        vecs = self._st.encode(list(texts), normalize_embeddings=True)
        return [list(map(float, v)) for v in vecs]


_backend = None
_backend_tried = False


def get_embedding_backend():
    """The embedding backend for this environment (cached).

    Tries the neural ``sentence-transformers`` backend first; on any
    failure (not installed, model cannot download/load) falls back to
    the stdlib TF-IDF backend, which is always available. Never raises
    and never returns None in practice — TF-IDF is the floor — but
    callers still treat a None defensively.
    """
    global _backend, _backend_tried
    if _backend_tried:
        return _backend
    _backend_tried = True
    try:
        _backend = SentenceTransformerBackend()
    except Exception:
        _backend = TfidfEmbeddingBackend()
    return _backend


def embedding_backend_name():
    """Short name of the backend :func:`get_embedding_backend` picks."""
    backend = get_embedding_backend()
    return backend.name if backend is not None else "none"


class WorkingMemory:
    """Short-term / working memory (checklist 6.1).

    The current run's context only: goal, recent steps, recent tool
    outputs. Held in a bounded in-memory buffer and lost when the run
    ends — nothing here is written to the database.
    """

    def __init__(self, capacity=WORKING_CAPACITY):
        self._buf = deque(maxlen=capacity)

    def add(self, item):
        """Append one item (any JSON-able value, e.g. a step dict)."""
        self._buf.append({"ts": _now(), "item": item})

    def recent(self, n=10):
        """The last ``n`` items, most recent first."""
        return [e["item"] for e in list(self._buf)[-n:]][::-1]

    def find(self, symbol):
        """Buffered items mentioning ``symbol`` (most recent first)."""
        return [e["item"] for e in reversed(self._buf)
                if symbol in json.dumps(e["item"], default=str)]

    def clear(self):
        self._buf.clear()

    def __len__(self):
        return len(self._buf)


class Memory:
    """The four memory tiers over the SQLite store (via ``db.py``)."""

    def __init__(self, db_path=None):
        self.db_path = db_path or DEFAULT_DB_PATH
        self.working = WorkingMemory()

    # -- plumbing ------------------------------------------------------
    def _conn(self):
        """Open an initialised connection. Caller owns closing it."""
        return db.init_db(self.db_path)

    # -- episodic (checklist 6.2) --------------------------------------
    def remember_episode(self, run_id, symbol, goal, steps, outcome,
                         reflection="", ts=None):
        """Append one episode row. ``steps`` is a list of step dicts.

        Returns the new episode id.
        """
        conn = self._conn()
        try:
            cur = conn.execute(
                "INSERT INTO episodes (run_id, ts, symbol, goal, steps_json,"
                " outcome, reflection) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, ts or _now(), symbol, goal,
                 json.dumps(steps, default=str), outcome, reflection),
            )
            conn.commit()
            row_id = cur.lastrowid
            self._embed_new_row(conn, "episodes", row_id)
            return row_id
        finally:
            conn.close()

    def episodes_for(self, symbol=None, run_id=None, since=None, limit=50):
        """Episodes filtered by symbol / run / earliest ts, newest first."""
        conn = self._conn()
        try:
            sql = ("SELECT * FROM episodes WHERE 1=1")
            args = []
            if symbol is not None:
                sql += " AND symbol = ?"
                args.append(symbol)
            if run_id is not None:
                sql += " AND run_id = ?"
                args.append(run_id)
            if since is not None:
                sql += " AND ts >= ?"
                args.append(since)
            sql += " ORDER BY ts DESC, id DESC LIMIT ?"
            args.append(limit)
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    # -- semantic (checklist 6.3) --------------------------------------
    def remember_lesson(self, symbol, setup, what_failed, why, change):
        """Store one distilled lesson. Returns the new lesson id.

        Duplicate lessons (same symbol + setup + what_failed) are not
        stored twice — the existing id is returned instead (checklist 6.3:
        duplicates merged).
        """
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT id FROM lessons WHERE symbol = ? AND setup = ?"
                " AND what_failed = ?",
                (symbol, setup, what_failed),
            ).fetchone()
            if row:
                return row["id"]
            cur = conn.execute(
                "INSERT INTO lessons (created_ts, symbol, setup, what_failed,"
                " why, change) VALUES (?, ?, ?, ?, ?, ?)",
                (_now(), symbol, setup, what_failed, why, change),
            )
            conn.commit()
            row_id = cur.lastrowid
            self._embed_new_row(conn, "lessons", row_id)
            return row_id
        finally:
            conn.close()

    def lessons_for(self, symbol=None, setup=None, limit=10):
        """Lessons for a symbol/setup, most-applied then most-recent first.

        The planner reads these before deciding (ARCHITECTURE.md s.3 step 2).
        """
        conn = self._conn()
        try:
            sql = "SELECT * FROM lessons WHERE 1=1"
            args = []
            if symbol is not None:
                sql += " AND symbol = ?"
                args.append(symbol)
            if setup is not None:
                sql += " AND setup = ?"
                args.append(setup)
            sql += " ORDER BY applied_count DESC, created_ts DESC, id DESC LIMIT ?"
            args.append(limit)
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    # -- procedural (checklist 6.4) ------------------------------------
    def strategies(self, mode=None, status="active"):
        """Named skills from the strategies table (the skill library).

        A repeated task reuses a saved strategy instead of re-deriving it.
        """
        conn = self._conn()
        try:
            sql = "SELECT * FROM strategies WHERE 1=1"
            args = []
            if mode is not None:
                sql += " AND mode = ?"
                args.append(mode)
            if status is not None:
                sql += " AND status = ?"
                args.append(status)
            sql += " ORDER BY name"
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    def get_strategy(self, name):
        """One strategy by name, or None."""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM strategies WHERE name = ?", (name,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    # -- vector / hybrid indexing (workstream 4) -----------------------
    def _embed_new_row(self, conn, kind, row_id):
        """Embed one just-inserted row — neural backend only.

        With the neural backend the row is encoded immediately, so it is
        retrievable by the next recall. With the TF-IDF backend the row
        is left for lazy indexing: TF-IDF vectors depend on the whole
        corpus (vocabulary + IDF), so a single-row insert cannot produce
        a final vector — the next hybrid recall rebuilds the index when
        it sees the row count has changed (see :meth:`_ensure_indexed`).
        Never raises: a backend failure must not break the write.
        """
        try:
            backend = get_embedding_backend()
            if backend is None or backend.name != "sentence-transformers":
                return  # TF-IDF: lazily indexed on next hybrid recall
            row = conn.execute(
                f"SELECT * FROM {kind} WHERE id = ?", (row_id,)
            ).fetchone()
            if row is None:
                return
            vec = backend.encode([_row_text(kind, dict(row))])[0]
            conn.execute(
                "INSERT OR REPLACE INTO embeddings (row_kind, row_id, model,"
                " dim, vector, updated_ts) VALUES (?, ?, ?, ?, ?, ?)",
                (kind, row_id, backend.model, backend.dim,
                 _pack_vector(vec), _now()),
            )
            conn.commit()
        except Exception:
            return  # embedding is best-effort; the row itself is stored

    def _fit_tfidf(self, conn, backend):
        """Fit the TF-IDF backend on the combined lessons+episodes corpus.

        One shared vocabulary for both kinds: a query is encoded once
        and scored against either kind, and the stored dimension stays
        consistent. (Fitting per kind would leave the backend holding
        whichever kind was fitted last.)
        """
        texts = []
        for kind in ("lessons", "episodes"):
            texts += [_row_text(kind, dict(r)) for r in conn.execute(
                f"SELECT * FROM {kind} ORDER BY id")]
        backend.fit(texts)

    def _ensure_indexed(self, conn, kind):
        """Make sure ``kind``'s rows are indexed for the active backend.

        TF-IDF: refit vocabulary + IDF on the combined corpus every
        time (cheap at this scale, and the query encoder needs the
        fitted vocabulary anyway); if the stored row count differs from
        the table row count, rebuild the stored vectors too. Neural:
        encode only rows missing an embedding for this model. Returns
        the backend, or None if no backend is available.
        """
        backend = get_embedding_backend()
        if backend is None:
            return None
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM {kind} ORDER BY id")]
        if backend.name == "tfidf":
            self._fit_tfidf(conn, backend)
            have = conn.execute(
                "SELECT COUNT(*) AS n FROM embeddings WHERE row_kind = ?"
                " AND model = ?", (kind, backend.model)).fetchone()["n"]
            if have != len(rows):
                self._store_vectors(conn, kind, rows, backend)
            return backend
        # Neural: fill in missing rows only.
        have_ids = {r["row_id"] for r in conn.execute(
            "SELECT row_id FROM embeddings WHERE row_kind = ? AND model = ?",
            (kind, backend.model))}
        missing = [r for r in rows if r["id"] not in have_ids]
        if missing:
            self._store_vectors(conn, kind, missing, backend)
        return backend

    def _store_vectors(self, conn, kind, rows, backend):
        """Encode ``rows`` with ``backend`` and upsert their vectors."""
        if not rows:
            return
        vecs = backend.encode([_row_text(kind, r) for r in rows])
        now = _now()
        for row, vec in zip(rows, vecs):
            conn.execute(
                "INSERT OR REPLACE INTO embeddings (row_kind, row_id, model,"
                " dim, vector, updated_ts) VALUES (?, ?, ?, ?, ?, ?)",
                (kind, row["id"], backend.model, backend.dim,
                 _pack_vector(vec), now),
            )
        conn.commit()

    def _load_vectors(self, conn, kind):
        """Stored vectors for ``kind``/active model: {row_id: vector}."""
        backend = get_embedding_backend()
        if backend is None:
            return {}
        return {r["row_id"]: _unpack_vector(r["vector"]) for r in conn.execute(
            "SELECT row_id, vector FROM embeddings WHERE row_kind = ?"
            " AND model = ?", (kind, backend.model))}

    def reindex_embeddings(self, kind=None):
        """(Re)build embeddings for all lessons and/or episodes.

        Fits the active backend on the current corpus and rewrites the
        ``embeddings`` rows for it. ``kind`` is "lessons", "episodes" or
        None (both). Called lazily on the first hybrid recall when the
        table is empty or stale, and exposed via the ``reindex`` CLI
        subcommand. Returns a summary dict (backend, model, dim, rows
        indexed per kind). Never raises for a missing backend — it
        returns ``{"backend": "none", ...}`` instead.
        """
        backend = get_embedding_backend()
        if backend is None:
            return {"backend": "none", "model": None, "dim": None,
                    "lessons": 0, "episodes": 0}
        kinds = ("lessons", "episodes") if kind is None else (kind,)
        if any(k not in ("lessons", "episodes") for k in kinds):
            raise ValueError(f"unknown reindex kind: {kind!r}")
        conn = self._conn()
        try:
            summary = {}
            if backend.name == "tfidf":
                # One shared fit over both kinds (see _fit_tfidf).
                self._fit_tfidf(conn, backend)
            for k in kinds:
                rows = [dict(r) for r in conn.execute(
                    f"SELECT * FROM {k} ORDER BY id")]
                conn.execute(
                    "DELETE FROM embeddings WHERE row_kind = ? AND model = ?",
                    (k, backend.model))
                self._store_vectors(conn, k, rows, backend)
                summary[k] = len(rows)
            # dim is known only after fit for TF-IDF, so read it last.
            summary.update({"backend": backend.name,
                            "model": backend.model, "dim": backend.dim})
            return summary
        finally:
            conn.close()

    # -- retrieval (checklist 6.5) -------------------------------------
    def recall(self, query, kind="episodes", symbol=None, top_k=5,
               hybrid=True):
        """Hybrid retrieval: vector + keyword + symbol + recency.

        ``kind`` is "episodes", "lessons" or "strategies". Returns up to
        ``top_k`` rows as dicts, each with ``_score`` and ``_hits`` added
        (hybrid rows also carry ``_vector``, the cosine similarity),
        ordered by score. With an empty query, returns the most recent
        rows for the symbol.

        ``hybrid`` (default True) blends the vector similarity with the
        keyword share and recency (see the VECTOR_/KEYWORD_/RECENCY_
        WEIGHT constants). A row with no keyword hit can still surface
        on vector similarity above VECTOR_MIN_SIM — that is the point:
        a differently worded lesson about the same failure is found.
        ``hybrid=False`` is the old keyword-only path, kept for
        comparison and as the fallback. Strategies have no embeddings,
        so they always use the keyword path. If the embedding backend
        is unavailable, hybrid recall degrades to the keyword path
        instead of raising.
        """
        if kind not in ("episodes", "lessons", "strategies"):
            raise ValueError(f"unknown recall kind: {kind!r}")
        conn = self._conn()
        try:
            if kind == "episodes":
                text_cols = ("goal", "outcome", "reflection", "steps_json")
                table = "episodes"
            elif kind == "lessons":
                text_cols = ("setup", "what_failed", "why", "change")
                table = "lessons"
            else:
                text_cols = ("name", "mode", "source_desc", "rules_json")
                table = "strategies"
            sql = f"SELECT * FROM {table} WHERE 1=1"
            args = []
            if symbol is not None:
                sql += " AND symbol = ?" if kind != "strategies" else ""
                if kind != "strategies":
                    args.append(symbol)
            # Strategies have no symbol column: filter by symbol in text.
            rows = [dict(r) for r in conn.execute(sql, args)]

            # Hybrid vector scores, when applicable. Any failure here
            # degrades to keyword-only — recall must never crash because
            # the embedding backend is missing or stale.
            vectors = {}
            query_vec = None
            if hybrid and kind in ("episodes", "lessons"):
                try:
                    backend = self._ensure_indexed(conn, kind)
                    if backend is not None:
                        vectors = self._load_vectors(conn, kind)
                        if query:
                            query_vec = backend.encode([query])[0]
                except Exception:
                    vectors, query_vec = {}, None
        finally:
            conn.close()

        query_words = _keywords(query)
        scored = []
        for row in rows:
            text = " ".join(str(row.get(c) or "") for c in text_cols)
            if kind == "strategies" and symbol:
                text += " " + symbol  # symbol match counts as a keyword hit
            hits = len(query_words & _keywords(text))
            if query_vec is not None and row["id"] in vectors:
                cos = _cosine(query_vec, vectors[row["id"]])
                score = _hybrid_score(
                    cos, hits, len(query_words),
                    row.get("ts") or row.get("created_ts"),
                    symbol=symbol, row_symbol=row.get("symbol"))
                # A zero-hit row surfaces only on real vector similarity
                # (or a symbol match); recency alone must not surface junk.
                if (query_words and hits == 0
                        and row.get("symbol") != symbol
                        and cos < VECTOR_MIN_SIM):
                    continue
                row["_vector"] = round(cos, 3)
            else:
                score, hits = _score(query_words, text, row.get("ts")
                                     or row.get("created_ts"),
                                     symbol=symbol,
                                     row_symbol=row.get("symbol"))
                # With a non-empty query, drop rows with no keyword hit
                # and no symbol match — recency alone must not surface
                # junk.
                if query_words and hits == 0 and row.get("symbol") != symbol:
                    continue
            row["_score"] = round(score, 3)
            row["_hits"] = hits
            scored.append(row)
        scored.sort(key=lambda r: (r["_score"], r.get("id", 0)), reverse=True)
        return scored[:top_k]

    # -- consolidation & forgetting (checklist 6.6) --------------------
    def consolidate(self, older_than_days=CONSOLIDATE_OLDER_THAN_DAYS,
                    prune_older_than_days=PRUNE_OLDER_THAN_DAYS,
                    max_episodes=MAX_EPISODES, min_group_size=MIN_GROUP_SIZE):
        """Summarise old episodes into lessons; prune low-signal rows.

        1. Episodes older than ``older_than_days`` are grouped by
           (symbol, goal). A group of >= ``min_group_size`` becomes one
           semantic lesson reporting only observed counts and episode ids
           — no invented cause.
        2. Low-signal episodes (no reflection, outcome not a failure) older
           than ``prune_older_than_days`` are deleted.
        3. Duplicate lessons (same symbol + setup + what_failed) are
           merged, keeping the newest.
        4. If the episodes table still exceeds ``max_episodes``, the oldest
           low-signal rows are deleted until it fits.

        Returns a summary dict of what was done. Never deletes a failure
        episode or an episode with a reflection.
        """
        conn = self._conn()
        try:
            cutoff = (datetime.now(_TZ) - timedelta(days=older_than_days)
                      ).strftime("%Y-%m-%d %H:%M:%S")
            prune_cutoff = (datetime.now(_TZ)
                            - timedelta(days=prune_older_than_days)
                            ).strftime("%Y-%m-%d %H:%M:%S")

            # 1. Summarise old episodes into lessons.
            old = [dict(r) for r in conn.execute(
                "SELECT * FROM episodes WHERE ts < ? ORDER BY ts", (cutoff,))]
            groups = {}
            for ep in old:
                groups.setdefault((ep["symbol"], ep["goal"]), []).append(ep)
            lessons_created = 0
            for (symbol, goal), eps in sorted(groups.items()):
                if len(eps) < min_group_size:
                    continue
                fails = sum(1 for e in eps
                            if "fail" in (e["outcome"] or "").lower()
                            or "loss" in (e["outcome"] or "").lower())
                passes = sum(1 for e in eps
                             if "pass" in (e["outcome"] or "").lower()
                             or "win" in (e["outcome"] or "").lower()
                             or "profit" in (e["outcome"] or "").lower())
                ids = ", ".join(str(e["id"]) for e in eps)
                what_failed = (
                    f"Consolidated pattern over {len(eps)} episodes for "
                    f"{symbol} / {goal}: {fails} failed, {passes} passed, "
                    f"{len(eps) - fails - passes} other outcome(s)."
                )
                why = (f"Summary of episodes {ids} dated "
                       f"{eps[0]['ts']} to {eps[-1]['ts']}. Underlying cause "
                       f"not diagnosed here — read the episode reflections.")
                change = ("Before re-running this goal for this symbol, read "
                          "the listed episodes' reflections and do not repeat "
                          "a failing step unchanged.")
                existing = conn.execute(
                    "SELECT id FROM lessons WHERE symbol = ? AND setup = ?"
                    " AND what_failed = ?", (symbol, goal, what_failed)
                ).fetchone()
                if existing:
                    continue
                conn.execute(
                    "INSERT INTO lessons (created_ts, symbol, setup,"
                    " what_failed, why, change) VALUES (?, ?, ?, ?, ?, ?)",
                    (_now(), symbol, goal, what_failed, why, change),
                )
                lessons_created += 1

            # 2. Prune old low-signal episodes (never failures, never
            #    episodes carrying a reflection).
            cur = conn.execute(
                "DELETE FROM episodes WHERE ts < ?"
                " AND (reflection IS NULL OR reflection = '')"
                " AND LOWER(COALESCE(outcome, '')) NOT LIKE '%fail%'"
                " AND LOWER(COALESCE(outcome, '')) NOT LIKE '%loss%'",
                (prune_cutoff,),
            )
            pruned = cur.rowcount

            # 3. Merge duplicate lessons, keeping the newest of each set.
            dupes = conn.execute(
                "SELECT symbol, setup, what_failed, MAX(id) AS keep_id,"
                " COUNT(*) AS n FROM lessons"
                " GROUP BY symbol, setup, what_failed HAVING n > 1"
            ).fetchall()
            deduped = 0
            for d in dupes:
                cur = conn.execute(
                    "DELETE FROM lessons WHERE symbol = ? AND setup = ?"
                    " AND what_failed = ? AND id != ?",
                    (d["symbol"], d["setup"], d["what_failed"], d["keep_id"]),
                )
                deduped += cur.rowcount

            # 4. Enforce the hard cap on episodes, oldest low-signal first.
            count = conn.execute("SELECT COUNT(*) AS n FROM episodes"
                                 ).fetchone()["n"]
            if count > max_episodes:
                cur = conn.execute(
                    "DELETE FROM episodes WHERE id IN ("
                    "  SELECT id FROM episodes"
                    "  WHERE (reflection IS NULL OR reflection = '')"
                    "  AND LOWER(COALESCE(outcome, '')) NOT LIKE '%fail%'"
                    "  AND LOWER(COALESCE(outcome, '')) NOT LIKE '%loss%'"
                    "  ORDER BY ts ASC LIMIT ?)",
                    (count - max_episodes,),
                )
                pruned += cur.rowcount

            conn.commit()
            # 5. Drop embeddings whose lesson/episode no longer exists,
            #    so a pruned row can never be retrieved by vector search.
            conn.execute(
                "DELETE FROM embeddings WHERE row_kind = 'episodes'"
                " AND row_id NOT IN (SELECT id FROM episodes)")
            conn.execute(
                "DELETE FROM embeddings WHERE row_kind = 'lessons'"
                " AND row_id NOT IN (SELECT id FROM lessons)")
            conn.commit()
            remaining_eps = conn.execute(
                "SELECT COUNT(*) AS n FROM episodes").fetchone()["n"]
            remaining_lessons = conn.execute(
                "SELECT COUNT(*) AS n FROM lessons").fetchone()["n"]
            return {
                "episodes_summarised": len(old),
                "lessons_created": lessons_created,
                "episodes_pruned": pruned,
                "lessons_deduped": deduped,
                "episodes_remaining": remaining_eps,
                "lessons_remaining": remaining_lessons,
            }
        finally:
            conn.close()


# -- module-level convenience wrappers (default DB) --------------------
_default = None


def _mem(db_path=None):
    global _default
    if db_path is not None:
        return Memory(db_path)
    if _default is None:
        _default = Memory()
    return _default


def recall(query, kind="episodes", symbol=None, top_k=5, db_path=None,
           hybrid=True):
    """Module-level recall against the default (or given) database."""
    return _mem(db_path).recall(query, kind, symbol, top_k, hybrid=hybrid)


def remember_episode(run_id, symbol, goal, steps, outcome, reflection="",
                     ts=None, db_path=None):
    return _mem(db_path).remember_episode(run_id, symbol, goal, steps,
                                          outcome, reflection, ts)


def remember_lesson(symbol, setup, what_failed, why, change, db_path=None):
    return _mem(db_path).remember_lesson(symbol, setup, what_failed, why,
                                         change)


def consolidate(db_path=None, **kwargs):
    """Module-level consolidate against the default (or given) database."""
    return _mem(db_path).consolidate(**kwargs)


def reindex_embeddings(db_path=None, kind=None):
    """Module-level (re)build of embeddings; see
    :meth:`Memory.reindex_embeddings`."""
    return _mem(db_path).reindex_embeddings(kind=kind)


def backend_name():
    """Name of the embedding backend active in this environment
    ("sentence-transformers", "tfidf" or "none")."""
    return embedding_backend_name()
