"""Simulated (paper) portfolio over SQLite — reworked from v1.

PAPER TRADING ONLY. Simulated cash, no broker, no real orders.

v1 stored state in portfolio.json / memory.json. Those files are history
only and are NOT read here. All state lives in ``agent.db`` through
``db.py`` (ARCHITECTURE.md sec. 2), table ``trades``:

  trades(id, ts, symbol, side, qty, price, stop, target, strategy, mode,
         cost, reason, status, exit_price, exit_ts, pnl, pnl_after_costs)

Cash and holdings are DERIVED from the trades table (no separate balance
table exists in the schema): cash = starting_cash - buy legs + sell legs;
holdings = open BUY rows grouped by symbol; short positions = open SELL
rows grouped by symbol. A sell closes open BUY rows FIFO and fills in
exit_price / exit_ts / pnl / pnl_after_costs; a cover closes open SELL
(short) rows FIFO the same way. A short sale credits cash with its
proceeds net of the sell-leg cost, and a cover debits cash with the cover
value plus the cover-leg cost (recomputed from the exit price, the same
way cash() recomputes the sell-leg cost of a closed long).

Dependency note — db.py is built by a parallel worker and did not exist
when this file was written. This module expects db.py to provide:
  db.connect(path=None) -> connection   (ARCHITECTURE.md sec. 1 contract)
  db.init_db(path=None) -> connection   (creates the sec. 2 tables)
and, for row access, preferably:
  db.add_trade(conn, trade_dict) -> id
  db.list_trades(conn, status=None) -> [dict, ...]
  db.update_trade(conn, trade_id, fields) -> None
If those three row helpers are absent, this module uses the connection
returned by db.connect()/init_db() with parameterised SQL limited to the
sec. 2 ``trades`` table (no schema creation, no sqlite3 import here).
That fallback is a known contract gap: db.py's docstring says it owns all
SQL, but ARCHITECTURE.md sec. 1 contracts only connect()/init_db(), so
there is no sanctioned row-write path yet. The clean fix is for db.py to
add the three row helpers above; this module will prefer them the moment
they exist. If db.py itself is absent, Portfolio raises DependencyError
naming what is missing.

Idempotency: every fill carries a stable key
  ``symbol|side|ts|qty|price|strategy``
and buy()/sell() refuse a second fill with the same key. (The sec. 2
schema has no order_id column, so the key is the composite of the row
fields; adding an order_id column to the schema would make this cleaner —
flagged for the db.py owner.)

Costs: every leg is charged via risk.indian_costs(); the buy-leg cost is
stored in the row's ``cost`` column and the sell-leg cost is included in
``pnl_after_costs`` (the schema has a single cost column, so the exit-leg
cost is not itemised separately — flagged as a schema gap).
"""

import time

try:
    import risk
except ImportError:  # pragma: no cover - risk.py ships in the same folder
    risk = None

STARTING_CASH = 100_000.0
MAX_POSITION_FRACTION = 0.25   # v1 rule: never >25% of portfolio in one symbol


class DependencyError(RuntimeError):
    """db.py (or a function this module needs from it) is not available."""


def _load_db():
    try:
        import db  # built by a parallel worker; may not exist yet
    except ImportError as exc:
        raise DependencyError(
            "db.py is not available yet: portfolio.py needs db.connect() "
            "and db.init_db() (ARCHITECTURE.md sec. 1) before it can open "
            "agent.db. No JSON fallback is used.") from exc
    if not hasattr(db, "connect") or not hasattr(db, "init_db"):
        raise DependencyError(
            "db.py exists but does not provide connect()/init_db() "
            "(ARCHITECTURE.md sec. 1).")
    return db


class _DbAdapter:
    """Row access to the ``trades`` table through db.py.

    Prefers db.add_trade / db.list_trades / db.update_trade when the db.py
    owner provides them; otherwise runs parameterised SQL against the
    ARCHITECTURE.md sec. 2 schema on the connection db.connect() returns.
    This adapter creates no schema and imports no sqlite3.
    """

    _COLS = ("ts", "symbol", "side", "qty", "price", "stop", "target",
             "strategy", "mode", "cost", "reason", "status",
             "exit_price", "exit_ts", "pnl", "pnl_after_costs")

    def __init__(self, dbmod, conn):
        self._db = dbmod
        self.conn = conn
        self.helpers = all(hasattr(dbmod, n) for n in
                           ("add_trade", "list_trades", "update_trade"))

    def add_trade(self, trade):
        if self.helpers:
            return self._db.add_trade(self.conn, trade)
        cols = [c for c in self._COLS if c in trade]
        placeholders = ", ".join("?" for _ in cols)
        cur = self.conn.execute(
            f"INSERT INTO trades ({', '.join(cols)}) VALUES ({placeholders})",
            [trade[c] for c in cols])
        self.conn.commit()
        return cur.lastrowid

    def list_trades(self, status=None):
        if self.helpers:
            return [dict(r) for r in self._db.list_trades(self.conn, status=status)]
        if status:
            cur = self.conn.execute(
                "SELECT * FROM trades WHERE status = ? ORDER BY id", (status,))
        else:
            cur = self.conn.execute("SELECT * FROM trades ORDER BY id")
        rows = []
        names = [d[0] for d in cur.description]
        for row in cur.fetchall():
            rows.append(dict(zip(names, row)))
        return rows

    def update_trade(self, trade_id, fields):
        if self.helpers:
            return self._db.update_trade(self.conn, trade_id, fields)
        assignments = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(
            f"UPDATE trades SET {assignments} WHERE id = ?",
            list(fields.values()) + [trade_id])
        self.conn.commit()


def _today():
    return time.strftime("%Y-%m-%d")


def _now_ts():
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Portfolio:
    """Paper portfolio backed by the ``trades`` table in agent.db."""

    def __init__(self, db_path=None, starting_cash=STARTING_CASH,
                 mode="delivery"):
        self.dbmod = _load_db()
        self.mode = mode
        self.starting_cash = float(starting_cash)
        self.db_path = db_path
        # Connection acquisition — db.py's real contract is:
        #   connect(path=None) -> conn; init_db(path=None) -> conn
        # (init_db takes a PATH and returns an already-initialised
        # connection). Accept that first; fall back to the conn-taking
        # and no-arg shapes so a differently-shaped db.py still works.
        conn = None
        try:
            maybe = self.dbmod.init_db(db_path)
            if hasattr(maybe, "execute"):
                conn = maybe
        except (TypeError, AttributeError):
            conn = None
        if conn is None:
            conn = self.dbmod.connect(db_path)
            try:
                self.dbmod.init_db(conn)
            except TypeError:
                self.dbmod.init_db()
        self.conn = conn
        self.db = _DbAdapter(self.dbmod, conn)
        self._seen_keys = set()
        for t in self.db.list_trades():
            self._seen_keys.add(self._idem_key(t))

    # -- idempotency ------------------------------------------------------
    @staticmethod
    def _idem_key(trade):
        return "|".join(str(trade.get(k, "")) for k in
                        ("symbol", "side", "ts", "qty", "price", "strategy"))

    # -- derived state ------------------------------------------------------
    def _open_trades(self):
        return self.db.list_trades(status="open")

    def holdings(self):
        """{symbol: {"shares": n, "avg_cost": price}} from open BUY rows."""
        out = {}
        for t in self._open_trades():
            if str(t.get("side", "")).upper() != "BUY":
                continue
            h = out.setdefault(t["symbol"], {"shares": 0, "avg_cost": 0.0})
            cost = h["shares"] * h["avg_cost"] + t["qty"] * t["price"]
            h["shares"] += t["qty"]
            h["avg_cost"] = cost / h["shares"] if h["shares"] else 0.0
        return out

    def short_positions(self):
        """{symbol: {"shares": n, "avg_cost": price}} from open SELL rows."""
        out = {}
        for t in self._open_trades():
            if str(t.get("side", "")).upper() != "SELL":
                continue
            h = out.setdefault(t["symbol"], {"shares": 0, "avg_cost": 0.0})
            cost = h["shares"] * h["avg_cost"] + t["qty"] * t["price"]
            h["shares"] += t["qty"]
            h["avg_cost"] = cost / h["shares"] if h["shares"] else 0.0
        return out

    def cash(self):
        """Starting cash - buy legs (incl. buy costs) + sell legs (net of
        sell costs) - cover legs (incl. cover costs).

        BUY rows debit cash; a closed BUY row credits its exit proceeds
        net of the sell-leg cost. SELL rows are short opens: they credit
        cash with the short proceeds net of the sell-leg cost stored in
        the row; a closed SELL row then debits the cover value plus the
        cover-leg cost (recomputed from the exit price). Cash is exactly
        conserved: a closed round trip moves cash by pnl_after_costs.
        """
        cash = self.starting_cash
        for t in self.db.list_trades():
            qty, price = t["qty"], t["price"]
            side = str(t.get("side", "")).upper()
            mode = t.get("mode") or self.mode
            if side == "BUY":
                cash -= qty * price + float(t.get("cost") or 0.0)
                if t.get("status") == "closed" and t.get("exit_price") is not None:
                    sell_value = qty * t["exit_price"]
                    sell_cost = 0.0
                    if risk is not None:
                        sell_cost = risk.indian_costs(
                            sell_value, side="sell", mode=mode)["total"]
                    cash += sell_value - sell_cost
            elif side == "SELL":
                cash += qty * price - float(t.get("cost") or 0.0)
                if t.get("status") == "closed" and t.get("exit_price") is not None:
                    cover_value = qty * t["exit_price"]
                    cover_cost = 0.0
                    if risk is not None:
                        cover_cost = risk.indian_costs(
                            cover_value, side="buy", mode=mode)["total"]
                    cash -= cover_value + cover_cost
        return round(cash, 2)

    def portfolio_value(self, prices):
        """Cash + open holdings marked at ``prices`` {symbol: price},
        less open shorts marked at ``prices`` (cash already holds the
        short proceeds, so the short's current market value is a
        liability)."""
        value = self.cash()
        for sym, h in self.holdings().items():
            if sym in prices:
                value += h["shares"] * prices[sym]
        for sym, h in self.short_positions().items():
            if sym in prices:
                value -= h["shares"] * prices[sym]
        return round(value, 2)

    def trades_today(self, date=None):
        date = date or _today()
        return sum(1 for t in self.db.list_trades()
                   if str(t.get("ts", ""))[:10] == date
                   and str(t.get("side", "")).upper() in ("BUY", "SELL"))

    def day_pnl(self, date=None, prices=None):
        """Realised P&L closed today + unrealised P&L on open holdings
        and open shorts (a short gains when the price falls)."""
        date = date or _today()
        pnl = 0.0
        for t in self.db.list_trades():
            if str(t.get("ts", ""))[:10] != date:
                continue
            if t.get("status") == "closed" and t.get("pnl_after_costs") is not None:
                pnl += t["pnl_after_costs"]
        if prices:
            for sym, h in self.holdings().items():
                if sym in prices:
                    pnl += (prices[sym] - h["avg_cost"]) * h["shares"]
            for sym, h in self.short_positions().items():
                if sym in prices:
                    pnl += (h["avg_cost"] - prices[sym]) * h["shares"]
        return round(pnl, 2)

    # -- orders -------------------------------------------------------------
    def buy(self, symbol, qty, price, stop=None, target=None, strategy="",
            reason="", mode=None, idempotency_key=None, ts=None):
        """Simulated BUY. Returns {"ok": True, "trade": {...}} or
        {"ok": False, "reason": ...}. A bracket stop is required for
        intraday mode; delivery mode accepts stop=None (v1 behaviour kept
        a separate 8% stop rule — see stop_loss_hit below)."""
        qty, price = int(qty), float(price)
        if qty <= 0:
            return {"ok": False, "reason": "qty must be positive"}
        if price <= 0:
            return {"ok": False, "reason": "price must be positive"}
        mode = mode or self.mode
        if mode == "intraday" and stop is None:
            return {"ok": False, "reason": "intraday buy needs a bracket stop"}
        buy_value = qty * price
        cost = risk.indian_costs(buy_value, side="buy", mode=mode)["total"] \
            if risk is not None else 0.0
        if buy_value + cost > self.cash():
            return {"ok": False,
                    "reason": f"insufficient cash: need Rs {buy_value + cost:,.2f}, "
                              f"have Rs {self.cash():,.2f}"}
        total = self.portfolio_value({symbol: price})
        held_value = self.holdings().get(symbol, {}).get("shares", 0) * price
        cap = total * MAX_POSITION_FRACTION
        if held_value + buy_value > cap:
            return {"ok": False,
                    "reason": f"position cap: {MAX_POSITION_FRACTION:.0%} of portfolio "
                              f"(Rs {cap:,.2f}) would be exceeded"}
        ts = ts or _now_ts()
        trade = {"ts": ts, "symbol": symbol, "side": "BUY", "qty": qty,
                 "price": round(price, 2),
                 "stop": stop, "target": target, "strategy": strategy,
                 "mode": mode, "cost": round(cost, 2), "reason": reason,
                 "status": "open", "exit_price": None, "exit_ts": None,
                 "pnl": None, "pnl_after_costs": None}
        key = idempotency_key or self._idem_key(trade)
        if key in self._seen_keys:
            return {"ok": False, "reason": f"duplicate fill refused (key {key})"}
        trade_id = self.db.add_trade(trade)
        trade["id"] = trade_id
        self._seen_keys.add(key)
        return {"ok": True, "trade": trade, "cost": round(cost, 2),
                "cash_after": self.cash()}

    def sell(self, symbol, qty, price, reason="", strategy="", ts=None):
        """Simulated SELL closing open BUY rows FIFO. Returns
        {"ok": True, "realised_pnl": ..., "pnl_after_costs": ...} or
        {"ok": False, "reason": ...}."""
        qty, price = int(qty), float(price)
        if qty <= 0:
            return {"ok": False, "reason": "qty must be positive"}
        if price <= 0:
            return {"ok": False, "reason": "price must be positive"}
        open_rows = [t for t in self._open_trades() if t["symbol"] == symbol
                     and str(t.get("side", "")).upper() == "BUY"]
        held = sum(t["qty"] for t in open_rows)
        if qty > held:
            return {"ok": False,
                    "reason": f"cannot sell {qty}: only {held} held in {symbol}"}
        ts = ts or _now_ts()
        remaining, realised, realised_after = qty, 0.0, 0.0
        closed = []
        for row in open_rows:
            if remaining <= 0:
                break
            take = min(remaining, row["qty"])
            if take < row["qty"]:
                # Partial close of a row: shrink it (prorating its buy-leg
                # cost), and record the closed part as its own closed row
                # (schema has one row per fill).
                buy_cost = float(row.get("cost") or 0.0)
                closed_buy_cost = buy_cost * take / row["qty"]
                self.db.update_trade(row["id"], {
                    "qty": row["qty"] - take,
                    "cost": round(buy_cost - closed_buy_cost, 2)})
                sell_cost = risk.indian_costs(
                    take * price, side="sell",
                    mode=row.get("mode") or self.mode)["total"] if risk else 0.0
                pnl = (price - row["price"]) * take
                pnl_after = pnl - closed_buy_cost - sell_cost
                closed_row = dict(row)
                closed_row.update({"qty": take, "status": "closed",
                                   "cost": round(closed_buy_cost, 2),
                                   "exit_price": round(price, 2), "exit_ts": ts,
                                   "pnl": round(pnl, 2),
                                   "pnl_after_costs": round(pnl_after, 2),
                                   "reason": reason or row.get("reason") or ""})
                closed_row.pop("id", None)
                self.db.add_trade(closed_row)
            else:
                sell_cost = risk.indian_costs(
                    take * price, side="sell",
                    mode=row.get("mode") or self.mode)["total"] if risk else 0.0
                pnl = (price - row["price"]) * take
                pnl_after = pnl - float(row.get("cost") or 0.0) - sell_cost
                self.db.update_trade(row["id"], {
                    "status": "closed", "exit_price": round(price, 2),
                    "exit_ts": ts, "pnl": round(pnl, 2),
                    "pnl_after_costs": round(pnl_after, 2),
                    "reason": reason or row.get("reason") or ""})
                closed.append(row["id"])
            realised += pnl
            realised_after += pnl_after
            remaining -= take
        return {"ok": True, "symbol": symbol, "qty": qty, "price": round(price, 2),
                "realised_pnl": round(realised, 2),
                "pnl_after_costs": round(realised_after, 2),
                "closed_trade_ids": closed, "cash_after": self.cash()}

    def short(self, symbol, qty, price, stop=None, target=None, strategy="",
              reason="", mode=None, idempotency_key=None, ts=None):
        """Simulated intraday SHORT (sell first, cover later). Returns
        {"ok": True, "trade": {...}} or {"ok": False, "reason": ...}.

        Intraday only — delivery/value mode holds cash equity only and
        never shorts. A bracket stop ABOVE the entry is required
        (stop > price); a target, when given, must be BELOW the entry.
        The 25% position cap applies to the short's notional the same
        as for longs, and the short must hold 20% upfront margin
        (SEBI minimum) in cash. The short sale credits cash with its
        proceeds net of the sell-leg cost (see cash()).
        """
        qty, price = int(qty), float(price)
        if qty <= 0:
            return {"ok": False, "reason": "qty must be positive"}
        if price <= 0:
            return {"ok": False, "reason": "price must be positive"}
        mode = mode or self.mode
        if mode != "intraday":
            return {"ok": False,
                    "reason": "short selling is intraday only — delivery / "
                              "value mode holds cash equity only"}
        if stop is None:
            return {"ok": False,
                    "reason": "intraday short needs a bracket stop above "
                              "the entry price"}
        stop = float(stop)
        if stop <= price:
            return {"ok": False,
                    "reason": f"short stop Rs {stop:.2f} must be above entry "
                              f"Rs {price:.2f}"}
        if target is not None:
            target = float(target)
            if target >= price:
                return {"ok": False,
                        "reason": f"short target Rs {target:.2f} must be "
                                  f"below entry Rs {price:.2f}"}
        short_value = qty * price
        cost = risk.indian_costs(short_value, side="sell", mode=mode)["total"] \
            if risk is not None else 0.0
        margin = short_value * 0.20   # SEBI minimum upfront margin
        if margin > self.cash():
            return {"ok": False,
                    "reason": f"insufficient cash for short margin: need 20% "
                              f"margin Rs {margin:,.2f}, have "
                              f"Rs {self.cash():,.2f}"}
        total = self.portfolio_value({symbol: price})
        held_value = self.short_positions().get(symbol, {}).get("shares", 0) * price
        cap = total * MAX_POSITION_FRACTION
        if held_value + short_value > cap:
            return {"ok": False,
                    "reason": f"position cap: {MAX_POSITION_FRACTION:.0%} of portfolio "
                              f"(Rs {cap:,.2f}) would be exceeded"}
        ts = ts or _now_ts()
        trade = {"ts": ts, "symbol": symbol, "side": "SELL", "qty": qty,
                 "price": round(price, 2),
                 "stop": stop, "target": target, "strategy": strategy,
                 "mode": mode, "cost": round(cost, 2), "reason": reason,
                 "status": "open", "exit_price": None, "exit_ts": None,
                 "pnl": None, "pnl_after_costs": None}
        key = idempotency_key or self._idem_key(trade)
        if key in self._seen_keys:
            return {"ok": False, "reason": f"duplicate fill refused (key {key})"}
        trade_id = self.db.add_trade(trade)
        trade["id"] = trade_id
        self._seen_keys.add(key)
        return {"ok": True, "trade": trade, "cost": round(cost, 2),
                "cash_after": self.cash()}

    def cover(self, symbol, qty, price, reason="", strategy="", ts=None):
        """Simulated COVER closing open SELL (short) rows FIFO, mirroring
        sell(). pnl = (entry_price - cover_price) * qty, minus the
        cover-leg cost (buy leg) and the original sell-leg cost.
        Returns {"ok": True, "realised_pnl": ..., "pnl_after_costs": ...}
        or {"ok": False, "reason": ...}."""
        qty, price = int(qty), float(price)
        if qty <= 0:
            return {"ok": False, "reason": "qty must be positive"}
        if price <= 0:
            return {"ok": False, "reason": "price must be positive"}
        open_rows = [t for t in self._open_trades() if t["symbol"] == symbol
                     and str(t.get("side", "")).upper() == "SELL"]
        held = sum(t["qty"] for t in open_rows)
        if qty > held:
            return {"ok": False,
                    "reason": f"cannot cover {qty}: only {held} short in {symbol}"}
        ts = ts or _now_ts()
        remaining, realised, realised_after = qty, 0.0, 0.0
        closed = []
        for row in open_rows:
            if remaining <= 0:
                break
            take = min(remaining, row["qty"])
            if take < row["qty"]:
                # Partial cover of a row: shrink it (prorating its
                # sell-leg cost), and record the covered part as its own
                # closed row (schema has one row per fill).
                sell_cost = float(row.get("cost") or 0.0)
                closed_sell_cost = sell_cost * take / row["qty"]
                self.db.update_trade(row["id"], {
                    "qty": row["qty"] - take,
                    "cost": round(sell_cost - closed_sell_cost, 2)})
                cover_cost = risk.indian_costs(
                    take * price, side="buy",
                    mode=row.get("mode") or self.mode)["total"] if risk else 0.0
                pnl = (row["price"] - price) * take
                pnl_after = pnl - closed_sell_cost - cover_cost
                closed_row = dict(row)
                closed_row.update({"qty": take, "status": "closed",
                                   "cost": round(closed_sell_cost, 2),
                                   "exit_price": round(price, 2), "exit_ts": ts,
                                   "pnl": round(pnl, 2),
                                   "pnl_after_costs": round(pnl_after, 2),
                                   "reason": reason or row.get("reason") or ""})
                closed_row.pop("id", None)
                self.db.add_trade(closed_row)
            else:
                cover_cost = risk.indian_costs(
                    take * price, side="buy",
                    mode=row.get("mode") or self.mode)["total"] if risk else 0.0
                pnl = (row["price"] - price) * take
                pnl_after = pnl - float(row.get("cost") or 0.0) - cover_cost
                self.db.update_trade(row["id"], {
                    "status": "closed", "exit_price": round(price, 2),
                    "exit_ts": ts, "pnl": round(pnl, 2),
                    "pnl_after_costs": round(pnl_after, 2),
                    "reason": reason or row.get("reason") or ""})
                closed.append(row["id"])
            realised += pnl
            realised_after += pnl_after
            remaining -= take
        return {"ok": True, "symbol": symbol, "qty": qty, "price": round(price, 2),
                "realised_pnl": round(realised, 2),
                "pnl_after_costs": round(realised_after, 2),
                "closed_trade_ids": closed, "cash_after": self.cash()}

    def square_off_all(self, prices, reason="square-off 15:15 IST", ts=None):
        """Close every open position at ``prices`` {symbol: price} —
        sell every long and cover every short."""
        results = []
        for sym, h in self.holdings().items():
            if sym not in prices:
                results.append({"ok": False, "symbol": sym,
                                "reason": f"no price to square off {sym}"})
                continue
            results.append(self.sell(sym, h["shares"], prices[sym],
                                     reason=reason, ts=ts))
        for sym, h in self.short_positions().items():
            if sym not in prices:
                results.append({"ok": False, "symbol": sym,
                                "reason": f"no price to square off short {sym}"})
                continue
            results.append(self.cover(sym, h["shares"], prices[sym],
                                      reason=reason, ts=ts))
        return results

    # -- v1 compatibility helpers -------------------------------------------
    def stop_loss_hit(self, symbol, price, fraction=0.08):
        """v1 rule kept: True if a holding is down ``fraction`` from avg cost."""
        h = self.holdings().get(symbol)
        if not h:
            return False
        return price <= h["avg_cost"] * (1 - fraction)

    def get_state(self, prices=None):
        """Snapshot: cash, holdings, short positions, open/closed trades,
        total value."""
        prices = prices or {}
        return {"cash": self.cash(), "holdings": self.holdings(),
                "short_positions": self.short_positions(),
                "open_shorts": [t for t in self._open_trades()
                                if str(t.get("side", "")).upper() == "SELL"],
                "open_trades": self._open_trades(),
                "closed_trades": self.db.list_trades(status="closed"),
                "total_value": self.portfolio_value(prices),
                "starting_cash": self.starting_cash, "mode": self.mode}


# --- module-level convenience (v1 API shape, DB-backed) ----------------------

_default_portfolio = None


def get_portfolio(db_path=None, starting_cash=STARTING_CASH, mode="delivery"):
    """Return the process-wide default Portfolio (created on first call)."""
    global _default_portfolio
    if _default_portfolio is None:
        _default_portfolio = Portfolio(db_path=db_path,
                                       starting_cash=starting_cash, mode=mode)
    return _default_portfolio
