"""Verification harness for ir.py (workstream 3).

Paper trading only. No trades are placed in any check: every
execute_program call here runs WITHOUT confirm, and replay forces
confirm=False with a guarded executor.

What it verifies:
  1. Primitive unit checks (weighted_vote, veto_if, require_evidence,
     cap_position) — real DB reads only, no writes to agent.db.
  2. REAL program for TCS.NS in the current market state (live
     market.get_daily + live planner.propose_plan decision, real
     default dispatch) executed WITHOUT confirm.
  3. DETERMINISTIC program A (stub analysts/debate/trader/risk):
     vwap_pullback proposal, evidence gate fails CLOSED, PM rejects,
     cap step skipped, executor gated. Stored in a TEMP DB + replayed.
  4. DETERMINISTIC program B (same stubs, temp DB seeded with a
     SYNTHETIC PASS record for fixture_pass — test data only, never in
     the real agent.db): PM approves, cap_position runs and caps,
     executor gated. Stored in temp DB + replayed.
  5. Veto halt: stub risk veto -> trade steps skipped, status
     halted_veto, critic/memory still run, executor never runs.

Temp-DB storage shim: workstream 1 has not landed db.add_ir_program /
db.get_ir_program yet, so this script creates the ir_programs table in
a TEMP DB with the DDL from the task and attaches shim functions with
the EXACT contracted signatures to the db module. Nothing here writes
to the real agent.db's schema.
"""

import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ir

HERE = os.path.dirname(os.path.abspath(__file__))
REAL_DB = os.path.join(HERE, "agent.db")
TEMP_DB = "/tmp/ir_programs_test.db"

IR_DDL = """CREATE TABLE IF NOT EXISTS ir_programs (id INTEGER PRIMARY KEY AUTOINCREMENT, created_ts TEXT, decision_id TEXT, symbol TEXT, mode TEXT, market_state_json TEXT, program_json TEXT, inputs_json TEXT, outputs_json TEXT, status TEXT);"""

TEAM = {
    "analysts": ["fundamentals", "technical", "market_structure",
                 "news_sentiment"],
    "debaters": ["bull", "bear"],
    "debate": True,
    "trading": True,
    "weights": {"fundamentals": 1.0, "technical": 1.5,
                "market_structure": 1.0, "news_sentiment": 0.5},
    "source": ("REPRESENTATIVE team constructed by workstream 3 — no "
               "workstream-2 team assembly (meta_agent) exists in the "
               "repo at build time"),
}

PASS = "PASS"
FAIL = "FAIL"


def check(label, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}"
          + (f" — {detail}" if detail else ""))
    return bool(cond)


def install_temp_db_shim():
    """Create the temp DB + ir_programs table, seed a synthetic PASS
    record for fixture_pass, and attach add/get_ir_program shims with
    the exact contracted signatures to the db module."""
    if os.path.exists(TEMP_DB):
        os.remove(TEMP_DB)
    import db
    conn = db.init_db(TEMP_DB)
    conn.execute(IR_DDL)
    conn.execute(
        "INSERT INTO strategies (name, mode, source_url, source_desc,"
        " rules_json, status, backtest_json, created_ts)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("fixture_pass", "intraday", "", "SYNTHETIC test fixture record "
         "for ir.py verification ONLY — temp DB, never the real agent.db",
         "[]", "active", json.dumps({
             "plain": {"verdict": "PROVISIONAL"},
             "walkforward": {
                 "verdict": "PASS",
                 "aggregate_oos": {"oos_expectancy_rs": 12.5,
                                   "oos_round_trips": 42},
                 "walkforward_efficiency": 0.6},
             "verdict": "PASS"}),
         "2026-12-30 00:00:00"))
    conn.commit()
    conn.close()

    def add_ir_program(conn, record):
        cols = ["created_ts", "decision_id", "symbol", "mode",
                "market_state_json", "program_json", "inputs_json",
                "outputs_json", "status"]
        cur = conn.execute(
            f"INSERT INTO ir_programs ({', '.join(cols)})"
            f" VALUES ({', '.join('?' for _ in cols)})",
            [record.get(c) for c in cols])
        conn.commit()
        return cur.lastrowid

    def get_ir_program(conn, program_id):
        row = conn.execute(
            "SELECT * FROM ir_programs WHERE id = ?",
            (program_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        for c in ("market_state_json", "program_json", "inputs_json",
                  "outputs_json"):
            if isinstance(out.get(c), str):
                try:
                    out[c] = json.loads(out[c])
                except ValueError:
                    pass
        return out

    db.add_ir_program = add_ir_program
    db.get_ir_program = get_ir_program
    print(f"  temp DB ready: {TEMP_DB} (ir_programs table + synthetic "
          "PASS record for fixture_pass)")


def stub_analyst(kind, score, confidence):
    def fn(inputs, context):
        return {"analyst": kind, "symbol": inputs.get("symbol"),
                "summary": f"stub {kind} report (deterministic)",
                "score": score, "confidence": confidence}
    return fn


def stub_dispatch(trader_proposals, risk_approved=True):
    """Default dispatch with deterministic stubs for the network-dependent
    steps (analysts, debate, trader, risk). PM / primitives / critic /
    memory stay real."""
    d = ir._default_dispatch()
    d["fundamentals_analyst"] = stub_analyst("fundamentals", 0.6, 0.8)
    d["technical_analyst"] = stub_analyst("technical", 0.4, 0.7)
    d["market_structure_analyst"] = stub_analyst("market_structure",
                                                 -0.2, 0.6)
    d["news_sentiment_analyst"] = stub_analyst("news_sentiment", 0.1, 0.5)

    def debate(inputs, context):
        return {"symbol": inputs.get("symbol"), "winner": "bull",
                "verdict": "stub debate: bull wins on cited facts "
                           "(5 vs 3)", "bull_score": 5, "bear_score": 3,
                "rounds": [{"round": 1, "bull": "stub bull case",
                            "bear": "stub bear case"}]}

    def trader(inputs, context):
        return {"goal": {"mode": inputs.get("mode"),
                         "symbols": inputs.get("symbols")},
                "proposals": list(trader_proposals),
                "evaluated": [{"symbol": "TCS.NS", "strategy": "stub",
                               "signal": "BUY"}],
                "capital": 100000.0, "reasoner": "stub"}

    def risk_agent(inputs, context):
        props = inputs.get("proposals") or []
        return {"ok": True, "reason": "ok", "checks": [],
                "vetoed": False, "risk_vetoes": [],
                "risk_approvals": [
                    {"symbol": p.get("symbol"), "side": p.get("side"),
                     "approved": risk_approved,
                     "reasons": ["sized, bracket >= 1.5R, within "
                                 "position cap"]}
                    for p in props],
                "capital": inputs.get("capital"), "day_pnl": 0.0,
                "trades_today": 0}

    d["debate"] = debate
    d["trader"] = trader
    d["risk_agent"] = risk_agent
    return d


def main():
    ok_all = True
    print("=== 1. Primitive unit checks (real agent.db, reads only) ===")
    r = ir.weighted_vote([])
    ok_all &= check("weighted_vote([]) -> neutral 0.0, total 0.0",
                    r == {"weighted_score": 0.0, "side": "neutral",
                          "total_weight": 0.0, "votes": []}, str(r))
    r = ir.weighted_vote([{"specialist": "technical", "score": 0.8,
                           "weight": 2.0},
                          {"specialist": "fundamentals", "score": -0.4,
                           "weight": 1.0}])
    ok_all &= check("weighted_vote bull case -> 0.4 bull, total 3.0",
                    r["weighted_score"] == 0.4 and r["side"] == "bull"
                    and r["total_weight"] == 3.0, str(r))
    r = ir.weighted_vote([{"specialist": "a", "score": -0.9, "weight": 1.0},
                          {"specialist": "b", "score": "junk",
                           "weight": 1.0}])
    ok_all &= check("weighted_vote bear + malformed excluded -> -0.9 bear",
                    r["weighted_score"] == -0.9 and r["side"] == "bear"
                    and len(r.get("excluded", [])) == 1, str(r))
    ok_all &= check("veto_if(True) -> vetoed True",
                    ir.veto_if(True, "capital breach") ==
                    {"vetoed": True, "reason": "capital breach"})
    ok_all &= check("veto_if(False) -> vetoed False, empty reason",
                    ir.veto_if(False) == {"vetoed": False, "reason": ""})
    r = ir.require_evidence("vwap_pullback", db_path=REAL_DB)
    ok_all &= check("require_evidence(vwap_pullback) fails CLOSED "
                    "(no strategies row)",
                    r["passed"] is False and r["has_oos"] is False
                    and "no recorded backtest" in r["reason"], str(r))
    r = ir.require_evidence("no_such_strategy", db_path=REAL_DB)
    ok_all &= check("require_evidence(missing strategy) fails CLOSED",
                    r["passed"] is False
                    and "no recorded backtest" in r["reason"], str(r))
    r = ir.require_evidence("researched_macd_crossover", db_path=REAL_DB)
    ok_all &= check("require_evidence(researched_macd_crossover) fails "
                    "CLOSED (plain FAIL, no OOS leg)",
                    r["passed"] is False and r["has_oos"] is False
                    and r["plain_verdict"] == "FAIL", str(r))
    r = ir.cap_position(100000, 100, 3400, 3366)
    ok_all &= check("cap_position(100k, 100, 3400, 3366) -> qty 7, "
                    "uncapped 100, capped, fixed_fractional",
                    r["qty"] == 7 and r["uncapped_qty"] == 100
                    and r["capped"] is True
                    and r["method"] == "fixed_fractional", str(r))
    r = ir.cap_position(100000, 5, 3400, 3366)
    ok_all &= check("cap_position small qty -> 5, uncapped, not capped",
                    r["qty"] == 5 and r["capped"] is False, str(r))
    r = ir.cap_position(100000, 10, 2492.40, 2392.40,
                        strategy="vwap_pullback", db_path=REAL_DB)
    ok_all &= check("cap_position risk-size bound -> 5 (risk_qty 5, "
                    "cap 10), fixed_fractional (no triplet recorded)",
                    r["qty"] == 5 and r["risk_qty"] == 5
                    and r["cap_qty"] == 10 and r["capped"] is True
                    and r["method"] == "fixed_fractional", str(r))

    print("\n=== 2. REAL program: TCS.NS, current market state, "
          "real dispatch, NO confirm ===")
    import market
    import planner
    bars = market.get_daily("TCS.NS", "3mo")
    last = bars[-1]
    plan = planner.propose_plan(
        {"mode": "intraday", "symbols": ["TCS.NS"]},
        reasoner_name="rule")
    market_state = {"symbol": "TCS.NS", "mode": "intraday",
                    "as_of": ir._now(),
                    "last_close": last["close"],
                    "last_bar_time": last["time"],
                    "evaluated_price": (plan.get("evaluated") or [{}])[0].get("price"),
                    "source": "market.get_daily('TCS.NS', '3mo') + "
                              "planner.propose_plan (rule reasoner)"}
    decision = {"symbol": "TCS.NS", "mode": "intraday",
                "capital": float(plan.get("capital") or 100000.0),
                "decision_id": "tcs-20261230-real",
                "proposals": list(plan.get("proposals") or []),
                "evaluated": plan.get("evaluated") or []}
    print("  market_state:", json.dumps(market_state))
    print("  trader decision: proposals =",
          json.dumps(decision["proposals"]), "| evaluated =",
          json.dumps(decision["evaluated"]))
    n_trades_before = sqlite3.connect(REAL_DB).execute(
        "SELECT COUNT(*) FROM trades").fetchone()[0]
    program_c = ir.generate_program(decision, market_state, TEAM)
    print(f"  generated program: {len(program_c)} steps — "
          + ", ".join(f"{s['step']}:{s['name']}" for s in program_c))
    result_c = ir.execute_program(
        program_c,
        {"symbol": "TCS.NS", "mode": "intraday",
         "decision_id": decision["decision_id"],
         "market_state": market_state, "team": TEAM},
        db_path=None)  # real DB path; workstream 1's helpers have landed
    n_trades_after = sqlite3.connect(REAL_DB).execute(
        "SELECT COUNT(*) FROM trades").fetchone()[0]
    print("  status:", result_c["status"],
          "| stopped_before:", result_c["stopped_before"],
          "| vetoed:", result_c["vetoed"],
          "| program_id:", result_c["program_id"],
          "| storage:", result_c["storage"])
    print("  weighted_vote output:",
          json.dumps(result_c["outputs"].get("weighted_vote")))
    print("  risk_agent vetoed:",
          result_c["outputs"].get("risk_agent", {}).get("vetoed"),
          "| veto output:", json.dumps(result_c["outputs"].get("veto")))
    print("  pm_decisions:",
          json.dumps(result_c["outputs"].get("portfolio_manager")))
    print("  executor output present:",
          "executor" in result_c["outputs"])
    print(f"  trades rows in real agent.db before/after: "
          f"{n_trades_before} / {n_trades_after}")
    ok_all &= check("real program stops before executor "
                    "(awaiting_confirmation, nothing placed)",
                    result_c["status"] == "awaiting_confirmation"
                    and result_c["stopped_before"] == "executor"
                    and "executor" not in result_c["outputs"]
                    and n_trades_before == n_trades_after,
                    f"status={result_c['status']}")

    print("\n=== 2b. REAL program with the WORKSTREAM-2 team "
          "(meta.assemble_team), NO confirm ===")
    import meta
    ms = meta.get_market_state(["TCS.NS"])
    assembly = meta.assemble_team(ms, ["TCS.NS"], mode="intraday")
    print("  overall_regime:", assembly.get("overall_regime"),
          "| trading:", assembly.get("trading"),
          "| as_of:", assembly.get("as_of"))
    print("  team members:",
          [(m["name"], m["kind"], m["weight"])
           for m in assembly.get("team") or []])
    print("  excluded:", len(assembly.get("excluded") or []),
          "— e.g.:",
          (assembly.get("excluded") or [{}])[0].get("reason", "")[:160]
          if assembly.get("excluded") else "none")
    decision_w2 = {"symbol": "TCS.NS", "mode": "intraday",
                   "capital": float(plan.get("capital") or 100000.0),
                   "decision_id": "tcs-20261230-w2-team",
                   "proposals": list(plan.get("proposals") or []),
                   "evaluated": plan.get("evaluated") or []}
    program_w2 = ir.generate_program(
        decision_w2, assembly.get("market_state") or market_state,
        assembly)
    print(f"  generated program: {len(program_w2)} steps — "
          + ", ".join(f"{s['step']}:{s['name']}" for s in program_w2))
    result_w2 = ir.execute_program(
        program_w2,
        {"symbol": "TCS.NS", "mode": "intraday",
         "decision_id": decision_w2["decision_id"],
         "market_state": assembly.get("market_state") or market_state,
         "team": assembly},
        db_path=None)  # real DB; workstream 1's helpers have landed
    print("  status:", result_w2["status"],
          "| stopped_before:", result_w2["stopped_before"],
          "| vetoed:", result_w2["vetoed"],
          "| program_id:", result_w2["program_id"],
          "| storage:", result_w2["storage"])
    print("  executor step present in program:",
          any(s["name"] == "executor" for s in program_w2),
          "| executor output present:",
          "executor" in result_w2["outputs"])
    ok_all &= check("W2-team program: analysts-only, no executor step, "
                    "status done, stored in real agent.db, nothing placed",
                    result_w2["status"] == "done"
                    and not any(s["name"] == "executor"
                                for s in program_w2)
                    and result_w2["program_id"] is not None
                    and "executor" not in result_w2["outputs"]
                    and sqlite3.connect(REAL_DB).execute(
                        "SELECT COUNT(*) FROM trades").fetchone()[0]
                    == n_trades_before)
    if result_w2["program_id"] is not None:
        rep_w2 = ir.replay_program(result_w2["program_id"], db_path=None)
        print("  replay W2:", json.dumps(
            {k: rep_w2[k] for k in ("identical", "compared_steps",
                                   "stored_status", "replay_status")}))
        for d in rep_w2["diff"]:
            print("   diff:", d["output_key"], "| step:", d["step"],
                  "| network:", d["network_dependent"],
                  "| time:", d["time_dependent"],
                  "| ranking:", d["ranking_dependent"],
                  "| note:", d["note"])
        # The real-dispatch replay is NOT guaranteed bit-identical:
        # risk_agent embeds the wall-clock minute and memory recall can
        # swap near-tied lessons. It passes when identical, or when
        # every diff is flagged time-/ranking-/network-dependent (none
        # deterministic).
        ok_all &= check("replay W2: identical, or only flagged "
                        "time/ranking/network variation",
                        rep_w2["identical"] is True or all(
                            d.get("time_dependent")
                            or d.get("ranking_dependent")
                            or d.get("network_dependent")
                            for d in rep_w2["diff"]))

    print("\n=== 3. Temp-DB shim + deterministic program A "
          "(evidence gate fails CLOSED) ===")
    install_temp_db_shim()
    r = ir.require_evidence("fixture_pass", db_path=TEMP_DB)
    ok_all &= check("require_evidence(fixture_pass) on temp DB -> PASSED "
                    "(synthetic fixture)",
                    r["passed"] is True and r["has_oos"] is True
                    and r["oos_expectancy_rs"] == 12.5
                    and r["oos_round_trips"] == 42, str(r))
    proposal_a = {"symbol": "TCS.NS", "side": "BUY", "qty": 10,
                  "entry": 2492.40, "stop": 2467.48, "target": 2542.24,
                  "strategy": "vwap_pullback", "kind": "entry",
                  "confidence": 0.65, "sizing": "fixed-fractional",
                  "reason": "deterministic test-fixture proposal (entry "
                            "= real TCS.NS last close 2492.40; stop 1% "
                            "below, graph.py risk-agent reference "
                            "distance); NOT a live signal"}
    decision_a = {"symbol": "TCS.NS", "mode": "intraday",
                  "capital": 100000.0, "decision_id": "tcs-det-A",
                  "proposals": [proposal_a]}
    market_a = {"symbol": "TCS.NS", "mode": "intraday",
                "last_close": 2492.40,
                "source": "deterministic fixture (entry = real last close)"}
    program_a = ir.generate_program(decision_a, market_a, TEAM,
                                    db_path=REAL_DB)
    print(f"  program A: {len(program_a)} steps — "
          + ", ".join(f"{s['step']}:{s['name']}" for s in program_a))
    result_a = ir.execute_program(
        program_a,
        {"symbol": "TCS.NS", "mode": "intraday",
         "decision_id": "tcs-det-A", "market_state": market_a,
         "team": TEAM},
        db_path=TEMP_DB, dispatch=stub_dispatch([proposal_a]))
    print("  status:", result_a["status"],
          "| program_id:", result_a["program_id"],
          "| storage:", result_a["storage"])
    print("  weighted_vote:",
          json.dumps(result_a["outputs"].get("weighted_vote")))
    print("  evidence_vwap_pullback:",
          json.dumps(result_a["outputs"].get("evidence_vwap_pullback")))
    print("  pm_decisions:",
          json.dumps(result_a["outputs"].get("portfolio_manager")))
    print("  cap step:",
          json.dumps(result_a["outputs"].get(
              "cap_TCS_NS_vwap_pullback")))
    ok_all &= check("program A: evidence FAILs, PM rejects, cap skipped, "
                    "executor gated, stored",
                    result_a["status"] == "awaiting_confirmation"
                    and result_a["program_id"] is not None
                    and result_a["outputs"]["evidence_vwap_pullback"]["passed"] is False
                    and result_a["outputs"]["portfolio_manager"]["pm_decisions"][0]["decision"] == "rejected"
                    and result_a["outputs"]["cap_TCS_NS_vwap_pullback"].get("skipped") is True
                    and "executor" not in result_a["outputs"])
    rep_a = ir.replay_program(result_a["program_id"], db_path=TEMP_DB,
                              dispatch=stub_dispatch([proposal_a]))
    print("  replay A:", json.dumps(
        {k: rep_a[k] for k in ("identical", "compared_steps",
                               "stored_status", "replay_status")}),
        "| diffs:", json.dumps(rep_a["diff"]))
    ok_all &= check("replay A identical outputs",
                    rep_a["identical"] is True and rep_a["diff"] == [])

    print("\n=== 4. Deterministic program B (synthetic PASS -> PM "
          "approves -> cap_position caps) ===")
    proposal_b = {"symbol": "TCS.NS", "side": "BUY", "qty": 10,
                  "entry": 2492.40, "stop": 2392.40, "target": 2692.40,
                  "strategy": "fixture_pass", "kind": "entry",
                  "confidence": 0.65, "sizing": "fixed-fractional",
                  "reason": "deterministic test-fixture proposal for the "
                            "cap demo (temp-DB PASS fixture, NOT a live "
                            "signal)"}
    decision_b = {"symbol": "TCS.NS", "mode": "intraday",
                  "capital": 100000.0, "decision_id": "tcs-det-B",
                  "proposals": [proposal_b]}
    program_b = ir.generate_program(decision_b, market_a, TEAM,
                                    db_path=TEMP_DB)
    result_b = ir.execute_program(
        program_b,
        {"symbol": "TCS.NS", "mode": "intraday",
         "decision_id": "tcs-det-B", "market_state": market_a,
         "team": TEAM},
        db_path=TEMP_DB, dispatch=stub_dispatch([proposal_b]))
    print("  status:", result_b["status"],
          "| program_id:", result_b["program_id"])
    print("  evidence_fixture_pass:",
          json.dumps(result_b["outputs"].get("evidence_fixture_pass")))
    print("  pm_decisions:",
          json.dumps(result_b["outputs"].get("portfolio_manager")))
    print("  cap step:",
          json.dumps(result_b["outputs"].get("cap_TCS_NS_fixture_pass")))
    ok_all &= check("program B: evidence PASS, PM approves, cap 10 -> 5, "
                    "executor gated, stored",
                    result_b["status"] == "awaiting_confirmation"
                    and result_b["program_id"] is not None
                    and result_b["outputs"]["evidence_fixture_pass"]["passed"] is True
                    and result_b["outputs"]["portfolio_manager"]["pm_decisions"][0]["decision"] == "approved"
                    and result_b["outputs"]["cap_TCS_NS_fixture_pass"]["qty"] == 5
                    and result_b["outputs"]["cap_TCS_NS_fixture_pass"]["capped"] is True
                    and "executor" not in result_b["outputs"])
    rep_b = ir.replay_program(result_b["program_id"], db_path=TEMP_DB,
                              dispatch=stub_dispatch([proposal_b]))
    print("  replay B:", json.dumps(
        {k: rep_b[k] for k in ("identical", "compared_steps",
                               "stored_status", "replay_status")}),
        "| diffs:", json.dumps(rep_b["diff"]))
    ok_all &= check("replay B identical outputs",
                    rep_b["identical"] is True and rep_b["diff"] == [])

    print("\n=== 5. Veto halt ===")
    veto_program = [
        {"step": 1, "op": "agent", "name": "risk_agent",
         "inputs": {"capital": 100000.0, "mode": "intraday"},
         "output_key": "risk_agent"},
        {"step": 2, "op": "primitive", "name": "veto_if",
         "inputs": {"condition": {"$ref": "risk_agent.vetoed"},
                    "reason": "run-level risk veto recorded by risk_agent"},
         "output_key": "veto"},
        {"step": 3, "op": "agent", "name": "portfolio_manager",
         "inputs": {"proposals": [], "capital": 100000.0},
         "output_key": "portfolio_manager"},
        {"step": 4, "op": "agent", "name": "executor",
         "inputs": {"approved_proposals": []},
         "output_key": "executor", "condition": "not_vetoed"},
        {"step": 5, "op": "agent", "name": "critic",
         "inputs": {}, "output_key": "critic"},
        {"step": 6, "op": "agent", "name": "memory_agent",
         "inputs": {}, "output_key": "memory_agent"},
    ]

    def veto_risk(inputs, context):
        return {"ok": False, "reason": "blocked: daily loss limit breached",
                "checks": [], "vetoed": True,
                "risk_vetoes": [{"reason": "blocked: daily loss limit "
                                           "breached",
                                 "failed_checks": ["daily_loss"]}],
                "risk_approvals": []}

    d_veto = {"risk_agent": veto_risk,
              "critic": lambda i, c: {"diagnoses": [],
                                      "pending_innovation": None},
              "memory_agent": lambda i, c: {"lessons": []}}
    result_v = ir.execute_program(
        veto_program, {"symbol": "TCS.NS", "mode": "intraday",
                       "decision_id": "veto-test"},
        db_path=TEMP_DB, dispatch=d_veto, store=False)
    print("  status:", result_v["status"], "| vetoed:",
          result_v["vetoed"])
    print("  outputs:", json.dumps(result_v["outputs"], indent=1))
    ok_all &= check("veto halts trade steps, critic/memory run, "
                    "executor never runs",
                    result_v["status"] == "halted_veto"
                    and result_v["outputs"]["veto"]["vetoed"] is True
                    and result_v["outputs"]["portfolio_manager"].get("skipped") is True
                    and result_v["outputs"]["executor"].get("skipped") is True
                    and "diagnoses" in result_v["outputs"]["critic"]
                    and "lessons" in result_v["outputs"]["memory_agent"])

    print("\nOVERALL:", "ALL CHECKS PASSED" if ok_all else "FAILURES ABOVE")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
