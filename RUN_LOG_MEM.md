# RUN_LOG_MEM — hybrid memory retrieval (workstream 4)

Real terminal output from the verification runs for vector/hybrid
retrieval in `memory.py`. Paper trading only; no paid APIs, no keys.
(`RUN_LOG.md` is untouched.)

## 1. Active backend

`sentence-transformers` was **not** installed in this environment, so
the active backend is the stdlib **TF-IDF** backend
(`TfidfEmbeddingBackend`) — lexical vector retrieval, NOT neural
semantic embeddings. Evidence:

- First install attempt failed on PEP 668 (externally-managed
  environment); retry with `--break-system-packages` failed with
  `OSError: [Errno 28] No space left on device` because pip unpacks
  into `/tmp`, a 512 MB tmpfs, and the torch wheel is ~800 MB.
- Retry with `TMPDIR=~/tmp-pip` (149 GB free under `/home/hatch`)
  ran for the full 20-minute `timeout 1200` guard without finishing:
  pip had staged ~3.1 GB of downloads in its cache but completed no
  installs — afterwards even `import torch` fails, let alone `import
  sentence_transformers`. The install is too slow in this environment
  (large PyTorch wheel on a slow link), so per the task brief the
  honest fallback applies: the neural backend code path
  (`SentenceTransformerBackend` in `memory.py`) exists and is used
  automatically when the package is present, but it was not verified
  end-to-end here, so `requirements.txt` was left unchanged (only
  `requests`) and the README/ARCHITECTURE say TF-IDF is what actually
  runs. Installing `sentence-transformers` on a machine with room for
  ~1 GB of PyTorch plus the ~90 MB all-MiniLM-L6-v2 model download is
  the remaining step to switch backends — no code change needed. (The
  ~3.1 GB of staged pip downloads was left in pip's cache,
  `~/.cache/pip`, so a retry would not re-download everything.)

```
$ python3 -c "import memory; print(memory.embedding_backend_name())"
backend: tfidf
```

## 2. Demo — same failure, different words

Setup (temp DB `/tmp/hybrid_demo.db`, lessons inserted via the public
`remember_lesson` API, then `reindex_embeddings()`):

- Target lesson (id 1, TCS.NS / ORB breakout): "do not re-enter an ORB
  breakout on TCS.NS after one failed breakout"
- Query: "failed momentum entry after a volume spike"
- Four distractor lessons (ids 2–5, all TCS.NS) that share MORE of the
  query's exact words than the target does — e.g. id 2 "Chased a
  momentum entry after a volume spike with no VWAP reclaim; faded and
  stopped out" (5 shared words vs the target's 3).

Real output (`python3 /tmp/demo_hybrid.py`):

```
backend: tfidf
remember_lesson -> id 1
remember_lesson -> id 2
remember_lesson -> id 3
remember_lesson -> id 4
remember_lesson -> id 5
reindex: {'lessons': 5, 'episodes': 0, 'backend': 'tfidf', 'model': 'tfidf', 'dim': 73}

query: 'failed momentum entry after a volume spike' (kind=lessons, symbol=TCS.NS, top_k=3)

keyword-only top-3 (3):
  id 2 [VWAP pullback] score 18.0 hits 5
    Chased a momentum entry after a volume spike with no VWAP reclaim; faded and stopped out
  id 5 [Reversal] score 15.0 hits 4
    Shorted into a volume spike; momentum entry against the trend stopped out
  id 4 [Gap and go] score 15.0 hits 4
    Bought the gap up after a volume spike; momentum faded by mid-morning
hybrid top-3 (3):
  id 2 [VWAP pullback] score 0.814 hits 5 vector 0.329
    Chased a momentum entry after a volume spike with no VWAP reclaim; faded and stopped out
  id 1 [ORB breakout] score 0.73 hits 3 vector 0.36
    do not re-enter an ORB breakout on TCS.NS after one failed breakout
  id 5 [Reversal] score 0.717 hits 4 vector 0.234
    Shorted into a volume spike; momentum entry against the trend stopped out

target lesson id 1 in keyword-only top-3: False
target lesson id 1 in hybrid top-3: True
target rank in hybrid top-3: 2
```

Reading: keyword-only ranking buries the target (3 hits < 4–5 hits on
the distractors), so it misses the top 3. Hybrid retrieval puts the
target at rank 2: its TF-IDF cosine (0.36) beats the 4-hit distractors
because "failed" is the discriminative term — it appears only in the
target, so IDF weights it heavily, while "momentum"/"volume"/"spike"
appear in most distractors and count for little. This is lexical
retrieval doing its job; it is not proof of synonym understanding — a
query sharing no stemmed term with the lesson would still score 0.

## 3. Lazy indexing check

A lesson inserted after a reindex is picked up by the next hybrid
recall without an explicit reindex (row-count mismatch triggers a
rebuild):

```
hybrid after lazy insert: [(1, 0.724, 3, 0.347), (2, 0.619, 2, 0.239)]
embeddings rows: [('episodes', 1, 'tfidf', 25), ('lessons', 1, 'tfidf', 32), ('lessons', 2, 'tfidf', 32)]
```

(The shared TF-IDF vocabulary grew 25 → 32 terms when the new lesson
arrived, and the older row's vector was rebuilt at the new dimension.)

## 4. Consolidation does not leave orphan embeddings

Temp DB with 7 old (2026-09-20) episodes — 4 low-signal (pass, no
reflection) + 3 failures with reflections:

```
reindex: {'lessons': 0, 'episodes': 7, 'backend': 'tfidf', 'model': 'tfidf', 'dim': 8}
embeddings before consolidate: 7
episodes before: 7
consolidate: {'episodes_summarised': 7, 'lessons_created': 1, 'episodes_pruned': 4, 'lessons_deduped': 0, 'episodes_remaining': 3, 'lessons_remaining': 1}
embeddings after: 3
episodes after: 3
lessons: 1
orphan embeddings: 0
```

The 4 pruned episodes' embeddings were deleted with them; the
consolidated lesson is indexed lazily on the next hybrid recall.

## 5. CLI verification (real `agent.db`)

```
$ python3 agent.py reindex
embeddings backend: tfidf (model tfidf, dim 154)
indexed: 0 lesson(s), 41 episode(s)

$ python3 agent.py recall --symbol TCS.NS
recall for TCS.NS:

episodes (5):
  run 5 2026-12-29 23:08:13 — value run on TCS.NS [evaluated: HOLD — no Graham test could be evaluated — fundamentals missing] score 0.781
  run 2 2026-12-29 23:06:39 — value run on TCS.NS [evaluated: HOLD — no Graham test could be evaluated — fundamentals missing] score 0.781
  run 11 2026-12-29 23:24:35 — value run on RELIANCE.NS, TCS.NS, INFY.NS [evaluated: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -24% < required 25%] score 0.778
  run 10 2026-12-29 23:23:41 — value run on RELIANCE.NS, TCS.NS, INFY.NS [evaluated: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -24% < required 25%] score 0.778
  run 4 2026-12-29 23:08:08 — intraday run on RELIANCE.NS, TCS.NS, INFY.NS [evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)] score 0.773

lessons (0):
  none recorded
```

## 6. Intraday run (recall path exercised)

```
$ python3 agent.py run --mode intraday --symbols TCS.NS
run 12: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: rule-based
      reason: regime: trend (ADX14 34.378627253890706, trend downtrend)
      reason: setup: orb+vwap_pullback -> signal HOLD (orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50))
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
reflection: Run 12 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'intraday run on TCS.NS'.
```

Exit 0. The planner's lesson recall ran through the hybrid path
(`recall()` defaults to `hybrid=True`); no lessons exist for TCS.NS
yet, so the lesson check correctly reports 0.

## 7. Files changed

- `memory.py` — `TfidfEmbeddingBackend` (stdlib TF-IDF, labelled
  lexical everywhere), `SentenceTransformerBackend` (used only when
  installed), `get_embedding_backend()`, `reindex_embeddings()`, lazy
  indexing, hybrid scoring in `recall()` (`hybrid=True` default,
  `hybrid=False` = old keyword path), orphan-embedding cleanup in
  `consolidate()`. `Memory.recall(query, kind, symbol, top_k)`
  signature unchanged apart from the added optional `hybrid` param.
- `db.py` — `embeddings` table + index only (schema addition).
- `agent.py` — new `reindex` subcommand only.
- `requirements.txt` — unchanged (no `sentence-transformers`; see §1).
- `README.md`, `docs/ARCHITECTURE.md` — memory sections only,
  describing TF-IDF honestly.
- `RUN_LOG_MEM.md` — this file (new; `RUN_LOG.md` untouched).

## 8. Remaining limitations

- The vector part is TF-IDF, not neural semantic search: no shared
  stemmed term means zero similarity, however close the meaning.
- One shared TF-IDF vocabulary covers lessons + episodes; adding rows
  changes IDF, so stored vectors are rebuilt lazily on the next hybrid
  recall when the row count changes (cheap at this scale, but a
  rebuild is O(corpus)).
- `strategies` rows are not embedded; recall for `kind="strategies"`
  stays keyword-only.
- The neural backend is implemented but unverified in this environment
  (install did not complete — see §1). Verifying it needs a machine
  where `pip install sentence-transformers` can finish and the
  all-MiniLM-L6-v2 model (~90 MB) can download from Hugging Face.
