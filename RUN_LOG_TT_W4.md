# Reflection agent (workstream 4) — run log

Paper trading only. Real terminal outputs. Workstream 4 of 4, TradingTeam-style
orchestration. Nothing pushed to GitHub (no .git dir in this checkout).

## What was built

`reflection.py` — the Reflection agent (new module, one file):

- `reflect(decision_id=None, db_path=None)` — hunts recorded decisions in
  priority order and scores the first kind with anything scorable:
  (a) closed paper trades (`trades`, status closed, recorded
  `pnl_after_costs` — right iff > 0); (b) kept-then-retested strategy
  variants (a variant marked `active` later re-tested under the same
  `variant_name` — right iff the re-test's OOS expectancy after costs
  is > 0); (c) journal-recorded debate verdicts, scored by the symbol's
  next-session daily close from `market.get_daily` (real Yahoo data).
  Re-running is idempotent: decisions already in `reflections` are skipped.
- `reflect_trade(trade_id, db_path=None)` — score one closed trade.
- `main()` — `python reflection.py --reflect` prints the pass as JSON.
- Weight rule (in the module docstring): `weight = 0.5 + 0.5 * (correct /
  max(decisions, 1))`, clamped to [0.1, 1.5]. 3+ consecutive wrong outcomes
  → status `demoted` (streak derived from the trailing run of `wrong`
  outcomes in the `reflections` table — the specialists table has no
  streak column). Demotion never deletes a specialist and never touches
  one not involved in the scored decision.
- IR-primitive parameter changes are PROPOSALS stored in the reflection
  row's `changes_json` only — `ir.py` / `config.py` are never rewritten
  by reflection; the coordinator's integration step applies them.
- Every recorded reflection writes a `reflections` row (via
  `db.add_reflection`) and a journal `review` entry.
- Re-test evidence bar (added after the first run caught a real bug — see
  below): among later same-name rows the re-test is the one with the MOST
  OOS round trips, and it must clear the keep rule's own bar (>= 10 OOS
  RT) to score the decision; a thinner re-test leaves it pending.
- Next session = the first session that OPENS after the decision timestamp
  (a pre-open debate is scored on that same day's session; a trade exited
  mid-session is scored on the following session).

`graph.py`, `agent.py`, `db.py` untouched. `RUN_LOG.md` untouched.

## Workstream 1 had already landed when this run started

When this workstream began (2026-12-30 ~00:48 IST) the real `agent.db` had
no `specialists` / `reflections` tables. By the first reflection run
(~00:53 IST) workstream 1 had landed them: `specialists`, `reflections`
and `ir_programs` are in `db.py`'s SCHEMA_SQL, the pool is seeded with 36
specialists, and `db.add_specialist` / `db.get_specialist` /
`db.update_specialist` / `db.add_reflection` / `db.list_reflections`
exist. The live path therefore uses `db_helpers` (`storage:
"db_helpers"` in every run below). The compute-only fallback (score but
record nothing when the pool tables are absent) is retained as a
defensive path; since the tables are now in SCHEMA_SQL, `init_db`
recreates them on any database, so it no longer triggers on a
normally-initialised DB.

## Two bugs found by the first runs, and the withdrawals

### Bug 1 — `db.update_specialist` takes an ID, not a name

The task quoted `db.update_specialist(conn, name, {...})`. As landed it
is `db.update_specialist(conn, specialist_id, fields)`. A name passed as
the id silently updates zero rows. The first run (00:53:00) therefore
recorded three reflections whose pool "changes" were no-ops
(before == after). `reflection.py` now tries the quoted name call first
and, on zero rows updated, resolves the id via `db.get_specialist` and
retries; zero rows after both attempts raises instead of reporting a
phantom pool change. This deviation is documented in the module
docstring.

### Bug 2 — the re-test was "latest later row", not "most evidence"

The first run scored `variant:6` (vwap_pullback_relvol_adx_gate) and
`variant:9` (vwap_pullback_relvol_target_2r) as RIGHT on 7-round-trip
re-tests (variants 18/21, 2026-12-30 00:28). A 7-RT re-test is below the
keep rule's own 10-RT bar and must not confirm a keep — scoring on it
repeats exactly the weak-evidence mistake this module exists to catch.
Fixed: most-evidence re-test wins, >= 10 OOS RT required, else pending.

### Withdrawals (all recorded in the journal)

- Journal 225: reflections 1–3 (variant:2/6/9, run 1) withdrawn — pool
  no-ops (bug 1) and 7-RT scorings (bug 2). Rows deleted; the specialists
  table was NOT changed by run 1.
- Journal 230: reflections 5–6 (variant:6/9, run 2, scored right on 7 RT)
  withdrawn; their pool rows restored to the workstream-1 seed values
  (weight 0.5, decisions 2, correct 1, wrong 1, last_outcome FAIL).
  Reflection 4 (variant:2, wrong on the 118-RT re-test) stands — its pool
  change applied correctly via the fixed id resolution.

## The real reflection (recorded in the real agent.db)

```
$ python3 reflection.py --reflect --db agent.db
# (run 2, after the fixes; reflection row id 4, journal entry 226)

reflection 4 — decision variant:2, kind variant, subject vwap_pullback_relvol,
outcome wrong, created 2026-12-30 00:55:46, journal_id 226

outcome_detail:
  variant_name: vwap_pullback_relvol (parent vwap_pullback)
  keep:   variant 2, 2026-12-30 00:21:27 — OOS expectancy +Rs 1.80/trade
          over 32 round trips (3 symbols), hold-out return -0.2%,
          diagnosis 9
  retest: variant 47, 2026-12-30 00:41:42 — OOS expectancy -Rs 17.54/trade
          over 118 round trips (11 symbols), hold-out return -0.23%,
          diagnosis 57
  swing: -Rs 19.34/trade
  hold-out expectancy in Rs (-Rs 75.60 over 34 RT) is NOT in the
  strategy_variants table — it is recorded in RUN_LOG_RELVAL_W2.md
  (validate_relvol.py captured walk-forward report); the reflection row
  carries the hold-out return % (-0.23%) that the table does store.
  See Limitations below.

what_learned:
  "Keeping vwap_pullback_relvol ACTIVE on 32 OOS round trips at Rs 1.8/trade
  was wrong: the wider re-test (variant 47, 2026-12-30 00:41:42) came back at
  Rs -17.54/trade over 118 round trips, hold-out return -0.23% — a swing of
  Rs -19.34/trade. A +Rs 1.8 edge on 32 round trips over 3 symbols did not
  survive a wider universe. The keep was made while the variant's own
  hold-out was already negative (-0.2% return) — the hold-out was not
  treated as a gate."

pool change (specialist vwap_pullback_relvol) — BEFORE -> AFTER:
  weight:       0.5    -> 0.6667
  decisions:    5      -> 6
  correct:      2      -> 2
  wrong:        3      -> 4
  status:       active -> active
  last_outcome: FAIL   -> wrong
  consecutive_wrong: 1
  NOTE: the weight ROSE after a wrong outcome. The workstream-1 seed weight
  (0.5) does not follow the documented rule — the rule value for the seed
  record (2 correct / 5 decisions) is 0.5 + 0.5*(2/5) = 0.7. Applying the
  rule with the new wrong outcome gives 0.5 + 0.5*(2/6) = 0.6667, which is
  below the rule-consistent seed value (0.7) but above the seeded 0.5.
  The seed weights need reconciling with the rule (see Limitations).

primitive_proposals (PROPOSALS ONLY — not applied; ir.py/config.py untouched):
  1. {"primitive": "require_evidence", "param": "min_oos_round_trips",
      "old": 10, "new": 20,
      "reason": "kept variants with 32 RT failed on wider validation —
                  demand more evidence"}
  2. {"primitive": "require_evidence", "param": "require_holdout_pass",
      "old": null, "new": true,
      "reason": "vwap_pullback_relvol was kept ACTIVE while its own hold-out
                  was already negative (-0.2% return) — a failing hold-out
                  must block a keep"}
```

Final real-DB state (verified by direct query after the run):

```
reflections: 1
reflection 4: variant:2 variant vwap_pullback_relvol wrong | journal_id 226
vwap_pullback_relvol: weight 0.6667, decisions 6, correct 2, wrong 4,
                      status active, last_outcome 'wrong'
journal 226 exists: True
```

## Final pass — idempotent, three pending (real output)

```
$ python3 reflection.py --reflect
exit=2
{"reflected": [], "pending": [
  {"decision_id": "variant:6", "subject": "vwap_pullback_relvol_adx_gate",
   "note": "vwap_pullback_relvol_adx_gate was kept ACTIVE (variant 6, OOS
    +Rs 1.8/trade over 32 RT) and its only later same-name re-test
    (variant 18) has just 7 OOS round trips at Rs 34.6/trade — below the
    10-RT evidence bar, so the keep decision is NOT scored on it"},
  {"decision_id": "variant:9", "subject": "vwap_pullback_relvol_target_2r",
   "note": "vwap_pullback_relvol_target_2r was kept ACTIVE (variant 9, OOS
    +Rs 1.8/trade over 32 RT) and its only later same-name re-test
    (variant 21) has just 7 OOS round trips at Rs 34.6/trade — below the
    10-RT evidence bar, so the keep decision is NOT scored on it"},
  {"decision_id": "debate:136", "subject": "TCS.NS",
   "note": "debate TCS.NS 2026-12-30 (bear win): no session has opened after
    2026-12-30 00:17:43 for TCS.NS yet — the next session has not closed
    (latest bar 2026-12-28 close 2492.4)"}],
 "note": "scorable decisions exist but none could be scored yet — see 'pending'",
 "recorded": true, "storage": "db_helpers"}
```

Notes on the pending items (all verified against real data):

- No closed paper trades exist at all (`trades` table is empty), so path
  (a) has nothing to score.
- The two sibling active variants (relvol_adx_gate, relvol_target_2r) have
  no same-name re-test with >= 10 OOS RT. Their 11-symbol equivalents were
  tested under different names (vwap_pullback_relvol_adx, variant 45,
  -Rs 17.54/118 RT; vwap_pullback_target_2r is the plain target variant,
  not the stacked one), so they are NOT scored by name matching. They
  stay active but unvalidated on the wider universe — a follow-up, not a
  silent pass.
- All 10 journal debate entries are TCS.NS bear wins from 2026-12-30
  00:17–00:32 IST (earliest journal 136). The next session is 2026-12-30
  itself, which has not closed yet (Yahoo's latest TCS.NS daily bar is
  2026-12-28 close Rs 2,492.40; no 2026-12-29 bar had arrived either at
  fetch time). They become scorable after the 2026-12-30 close.
  `market.get_daily('TCS.NS', period='6mo')` last bars, fetched live:
  2026-12-22 2533.00, 2026-12-23 2500.00, 2026-12-24 2474.90,
  2026-12-28 2492.40.

## Temp-DB mechanics tests (all in /tmp/reflection_test.db, a throwaway copy)

Script: `/tmp/test_reflection.py` (temp file, not part of the repo).
Full output: `/tmp/test_reflection_out.txt`.

```
fixture trade inserted in temp DB only, id 1
Test A PASSED: wrong outcome, real next-session close 2026-12-28 Rs 2492.40
  (+0.7071% vs 2026-12-24 close 2474.90), vwap_pullback weight 0.5 -> 0.5
  (0/6 correct), decisions 5 -> 6
Test B PASSED: debate correctly pending, nothing recorded
  fixture wrong #1: weight 0.5, decisions 1, status active, streak 1
  fixture wrong #2: weight 0.5, decisions 2, status active, streak 2
  fixture wrong #3: weight 0.5, decisions 3, status demoted, streak 3
  fixture right after demotion: status active, weight 0.625
Test C PASSED: demoted after 3 consecutive wrong; a right outcome
  rehabilitates to active
Test F PASSED: idempotent — nothing re-reflected; pending variant:6,
  variant:9, debate:136
Test D PASSED: reflection computed from real rows, NOTHING written in
  compute-only mode — journal unchanged, no new reflection row
Test E PASSED: weight rule 0.5 + 0.5*acc, clamped [0.1, 1.5]
ALL MECHANICS TESTS PASSED (temp DB only)
```

What each test exercised:

- Test A (`reflect_trade`): a MECHANICS FIXTURE closed trade inserted ONLY
  in the temp copy — TCS.NS BUY 2026-12-23 15:15 @ Rs 2,500.00, exit
  2026-12-24 15:15 @ Rs 2,474.90, qty 10, pnl Rs -251.00,
  pnl_after_costs Rs -276.00 (Rs 25.00 costs assumed for the fixture).
  Entry/exit prices are the real Yahoo closes for those dates. Scored
  wrong on the recorded P&L; subsequent price fetched live: next session
  after the exit is 2026-12-28, close Rs 2,492.40 vs 2026-12-24 close
  Rs 2,474.90 (+0.7071%) — recorded as exit-timing context, not as the
  outcome. Specialist vwap_pullback: weight 0.5 -> 0.5, decisions 5 -> 6,
  wrong 5 -> 6. This trade never happened and is NOT a real reflection.
- Test B (`reflect(decision_id="debate:136")`): debate pending, nothing
  recorded — the path that will score it once the 2026-12-30 close exists.
- Test C (demotion): synthetic specialist `fixture_specialist`, 3 wrong
  outcomes in a row (each followed by its reflection row, as the real
  `_record` flow does) → status `demoted` at streak 3; a right outcome
  rehabilitates to `active`, weight 0.625.
- Test D (compute-only): `_pool_tables_present` patched to False to
  simulate a pre-workstream-1 DB (see note above — `init_db` now
  recreates the tables, so the patch is the only way to reach the
  branch). Reflection computed from the real rows (variant:2, wrong),
  NOTHING written: journal unchanged, no new reflection row.
- Test E: weight-rule spot checks (0/1 -> 0.5, 1/1 -> 1.0, 2/6 -> 0.6667,
  0/100 -> 0.5, 100/100 -> 1.0).
- Test F: a second full `reflect()` on the same temp DB reflects nothing
  new — idempotent.

## Remaining limitations

1. Seed weights vs the weight rule. Workstream 1 seeded every specialist
   with a wrong decision at weight 0.5, including ones with correct
   decisions (vwap_pullback_relvol 2/5 -> seeded 0.5, rule value 0.7;
   vwap_pullback_relvol_adx_gate 1/2 -> seeded 0.5, rule value 0.75).
   The first reflection after seeding therefore renormalises the weight
   (here 0.5 -> 0.6667 after a WRONG outcome, which reads backwards).
   Recommend the coordinator ask workstream 1 to re-seed weights with
   the documented rule, or to record which rule the seed used.
2. Seed `last_outcome` vocabulary is verdict strings (`FAIL`/`PASS`);
   reflection writes outcome strings (`right`/`wrong`/`inconclusive`).
   Both are recorded as-is; the streak logic reads the reflections
   table, not `last_outcome`, so it is unaffected — but the mixed
   vocabulary should be settled by the coordinator.
3. `strategy_variants` has no hold-out expectancy (Rs) column — only
   `holdout_return_pct`. The -Rs 75.60 / 34 RT hold-out figure for the
   relvol re-test lives only in RUN_LOG_RELVAL_W2.md, so the reflection
   row carries the hold-out return % (-0.23%) and the Rs figure is
   cited here with its source. Recommend adding a
   `holdout_expectancy_rs` column (workstream 1 / coordinator).
4. Variant matching is by exact `variant_name`. The stacked variants
   kept active (relvol_adx_gate, relvol_target_2r) were re-tested on 11
   symbols under different names, so they stay pending. Matching by
   rule-set equality would score them but needs a canonical rule
   comparison — not attempted here.
5. No debate verdict is scorable yet (next session 2026-12-30 unclosed)
   and no closed paper trade exists, so the trade and debate code paths
   are verified only by the temp-DB mechanics tests above, not by a real
   recorded decision. Re-run `python reflection.py --reflect` after the
   2026-12-30 close (and after any paper trade closes) to score them.
6. Compute-only mode is now unreachable on a normally-initialised DB
   (tables are in SCHEMA_SQL). It is kept as a defensive fallback.
7. `reflect()` scores the first available kind per pass (trades, then
   variants, then debates) — it does not score a lower-priority kind in
   the same pass when a higher-priority kind has scorable decisions.
   Targeted scoring via `--decision-id trade:<id> | variant:<id> |
   debate:<journal_id>` covers the other kinds individually.

## Reproduce

```
cd ~/workspace/lexsi-agent-demo
python3 reflection.py --reflect                       # full pass, JSON out
python3 reflection.py --reflect --decision-id variant:2
python3 reflection.py --reflect --decision-id debate:136
python3 -c "import reflection; print(reflection.reflect_trade(1))"  # needs a closed trade
python3 /tmp/test_reflection.py                      # temp-DB mechanics tests
sqlite3 agent.db "SELECT decision_id, subject, outcome, journal_id FROM reflections;"
sqlite3 agent.db "SELECT name, weight, decisions, correct, wrong, status, last_outcome FROM specialists WHERE name='vwap_pullback_relvol';"
```
