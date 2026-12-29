"""Verify TradingTeam IR replay determinism for a stored program.

Two replays of the same stored program id:

1. recorded-dispatch replay: agent steps return their STORED outputs
   (the same dispatch the orchestrator used), primitives re-run live.
   This is the determinism claim in docs/ARCHITECTURE.md s.10 — the
   same program + same inputs (+ same dispatch) gives the same
   result. Expected: identical=True, no diffs.
2. default-dispatch replay (``agent.py ir --replay``): agent steps
   re-run live modules. Expected: diffs ONLY on steps flagged
   network/time/ranking-dependent (news sentiment, risk clock,
   memory recall) — never on a deterministic primitive.

PAPER TRADING ONLY. Replay never places a trade (confirm is forced
False and the executor step is guarded inside ir.replay_program).
"""

import json
import sys

import db as _db
import ir as _ir


def _recorded_dispatch(stored_outputs):
    """Dispatch whose agent steps return their stored outputs."""
    def _make(key):
        def fn(inputs, context):
            return stored_outputs.get(key) or {
                "skipped": True, "agent": key,
                "reason": "no stored output for this step"}
        return fn
    names = ["researcher", "fundamentals_analyst", "technical_analyst",
             "market_structure_analyst", "news_sentiment_analyst",
             "debate", "trader", "risk_agent", "portfolio_manager",
             "executor", "critic", "innovator", "memory_agent",
             "meta_agent", "reflection_agent"]
    return {name: _make(name) for name in names}


def latest_program_id(db_path=None):
    conn = _db.init_db(db_path)
    try:
        row = conn.execute(
            "SELECT MAX(id) AS m FROM ir_programs").fetchone()
        return row["m"] if row else None
    finally:
        conn.close()


def main(argv=None):
    program_id = int(argv[0]) if argv else latest_program_id()
    if program_id is None:
        print("no stored IR program yet")
        return 1
    conn = _db.init_db()
    try:
        row = _db.get_ir_program(conn, program_id)
    finally:
        conn.close()
    if row is None:
        print(f"no stored IR program with id {program_id}")
        return 1
    stored_outputs = row.get("outputs_json") or {}
    if isinstance(stored_outputs, str):
        stored_outputs = json.loads(stored_outputs)
    print(f"program {program_id} (decision {row.get('decision_id')}, "
          f"status {row.get('status')}):")
    print("--- replay 1: recorded-output dispatch (determinism claim) ---")
    r1 = _ir.replay_program(
        program_id, dispatch=_recorded_dispatch(stored_outputs))
    print(f"identical={r1['identical']} "
          f"compared_steps={r1['compared_steps']}")
    for d in r1.get("diff") or []:
        print(f"  diff: {d['output_key']} ({d['step']}): {d['note']}")
    print("--- replay 2: default dispatch (live re-execution) ---")
    r2 = _ir.replay_program(program_id)
    print(f"identical={r2['identical']} "
          f"compared_steps={r2['compared_steps']}")
    for d in r2.get("diff") or []:
        print(f"  diff: {d['output_key']} ({d['step']}): {d['note']} "
              f"[network={d['network_dependent']} "
              f"time={d['time_dependent']} "
              f"ranking={d['ranking_dependent']}]")
    ok = bool(r1["identical"])
    print("RESULT:", "PASS — recorded-dispatch replay identical"
          if ok else "FAIL — recorded-dispatch replay differs")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
