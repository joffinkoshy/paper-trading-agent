"""Paper-reading researcher — fetch quant/trading papers from arXiv,
extract the MECHANISM (why the effect should exist, under what
conditions), and turn each mechanism into a testable, falsifiable
hypothesis stored in the ``hypotheses`` table (db.py).

PAPER TRADING ONLY. Simulated trades, no broker, no real orders, no
credentials, no paid APIs. Stdlib only (urllib + xml.etree) for the
arXiv API, which is free and needs no key.

Two extraction paths
--------------------
1. Rule-based (always works, no key): the abstract's own sentences
   are scored for mechanism language (causal / explanatory cue words
   such as "because", "due to", "driven by", "underreaction",
   "overreaction", "slow diffusion", "inventory", "adverse selection")
   and for effect vocabulary (momentum, mean reversion, volume,
   order flow, microstructure, ...). The mechanism summary is built
   from the paper's own verbatim sentences — never paraphrased or
   invented — and classified into a ``mechanism_kind`` that the
   hypothesis loop (hypothesise.py) maps onto the indicator library
   (or records as not-encodable with the reason).
2. LLM (only when ``GROQ_API_KEY`` is set in the environment): a tiny
   stdlib-urllib helper POSTs to
   ``https://api.groq.com/openai/v1/chat/completions`` and asks for a
   2-3 sentence mechanism summary. The key is read at runtime from
   the environment only, is never written anywhere, and is never
   logged. Any failure (no key, network error, non-200, bad JSON)
   falls back to the rule-based summary and says so. This module does
   NOT touch ``llm_reasoner.py`` (another workstream owns it).

Sources
-------
* The two seed papers already in this project's context:
  TradingAgents (arXiv:2412.20138) and TradingTeam
  (arXiv:2612.23566v1).
* Fresh arXiv searches (``cat:q-fin.*``) for quant/trading
  mechanism papers: momentum, mean reversion, volume, market
  microstructure, order flow.

A hypothesis is falsifiable: it states a prediction ("if X, then
strategy Y should have positive out-of-sample expectancy on symbols
... under conditions ...") that the walk-forward loop can confirm or
refute. A paper whose mechanism has no price-level rule the
indicator library can encode (e.g. multi-agent orchestration, a
deep-learning architecture) is still stored — with
``mechanism_kind`` set and the prediction saying what WOULD falsify
it — and hypothesise.py records it as not-encodable instead of
forcing an encoding.

Public API:
    fetch_paper(arxiv_id) -> dict (arXiv Atom entry, parsed)
    search_papers(search_query, max_results=5) -> list[dict]
    extract_mechanism(paper) -> dict (rule-based; LLM summary when available)
    derive_hypothesis(paper, mechanism) -> dict (hypotheses-table row fields)
    ingest_paper(arxiv_id, db_path=None) -> dict (fetch + extract + store)
    ingest_search(search_query, max_results=5, db_path=None) -> list[dict]
    ingest_seeds(db_path=None) -> list[dict]

CLI:
    python papers.py --id 1702.07374
    python papers.py --search 'cat:q-fin.TR AND all:momentum' --max-results 4
    python papers.py --seeds
    python papers.py --list [--status proposed]
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from zoneinfo import ZoneInfo

import db as _db

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

_ARXIV_API = "http://export.arxiv.org/api/query"
_ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}
_UA = {"User-Agent": "paper-trading-agent/0.1 (student project; "
                     "contact: joffin2012@gmail.com)"}

# The two papers already in this project's context.
SEED_PAPERS = [
    "2412.20138",   # TradingAgents (Xiao et al., 2024)
    "2612.23566",   # TradingTeam (Zhang, Meng & Fan, 2026)
]

# Fresh-search queries for quant/trading mechanism papers.
DEFAULT_SEARCHES = [
    'cat:q-fin.TR AND all:momentum',
    'cat:q-fin.TR AND all:"mean reversion"',
    'cat:q-fin.MF AND all:"order flow"',
    'cat:q-fin.MF AND all:"market microstructure"',
    'cat:q-fin.TR AND all:volume',
]


def _now():
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# arXiv API (free, no key) — stdlib urllib only
# ---------------------------------------------------------------------------

def _arxiv_get(params):
    """GET the arXiv API and return the raw Atom XML text.

    Raises RuntimeError on any failure — the caller records the
    attempt and moves on; nothing is invented to fill a failed fetch.
    """
    url = _ARXIV_API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=_UA)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status != 200:
                raise RuntimeError(f"arXiv API returned HTTP {resp.status}")
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"arXiv API HTTP {exc.code}") from exc
    except Exception as exc:
        raise RuntimeError(f"arXiv API request failed: {exc}") from exc


def _parse_entry(entry):
    """One Atom <entry> -> dict. Fields the API did not return stay
    empty strings / empty lists — never guessed."""
    def _text(tag):
        el = entry.find(f"a:{tag}", _ATOM_NS)
        return " ".join((el.text or "").split()) if el is not None else ""

    arxiv_id = _text("id").replace("http://arxiv.org/abs/", "")
    authors = [" ".join((a.find("a:name", _ATOM_NS).text or "").split())
               for a in entry.findall("a:author", _ATOM_NS)
               if a.find("a:name", _ATOM_NS) is not None]
    links = {}
    for link in entry.findall("a:link", _ATOM_NS):
        rel = link.get("rel") or ""
        href = link.get("href") or ""
        if rel and href:
            links[rel] = href
    return {
        "arxiv_id": arxiv_id,
        "title": _text("title"),
        "abstract": _text("summary"),
        "authors": authors,
        "published": _text("published"),
        "updated": _text("updated"),
        "abs_url": links.get("alternate", ""),
        "pdf_url": links.get("related", ""),
    }


def fetch_paper(arxiv_id):
    """Fetch one paper by arXiv id (e.g. '2612.23566' or '2612.23566v1').

    Returns the parsed entry dict. Raises RuntimeError when the id
    returns no entry.
    """
    xml_text = _arxiv_get({"id_list": arxiv_id.strip(), "max_results": 1})
    root = ET.fromstring(xml_text)
    entry = root.find("a:entry", _ATOM_NS)
    if entry is None:
        raise RuntimeError(f"arXiv returned no entry for {arxiv_id!r}")
    return _parse_entry(entry)


def search_papers(search_query, max_results=5, sort_by="relevance"):
    """arXiv search. Returns a list of parsed entry dicts (possibly
    empty — an empty result is a result, not an error). Raises
    RuntimeError only on a failed request / unparseable response."""
    xml_text = _arxiv_get({
        "search_query": search_query,
        "start": 0, "max_results": max(1, int(max_results)),
        "sortBy": sort_by, "sortOrder": "descending",
    })
    root = ET.fromstring(xml_text)
    return [_parse_entry(e) for e in root.findall("a:entry", _ATOM_NS)]


# ---------------------------------------------------------------------------
# Rule-based mechanism extraction (works with no LLM key)
# ---------------------------------------------------------------------------

# Words that mark a sentence as explaining WHY an effect exists
# (the mechanism) rather than merely stating WHAT the paper does.
_MECHANISM_CUES = (
    "because", "due to", "driven by", "arises from", "arising from",
    "stems from", "results from", "caused by", "leads to", "gives rise",
    "underreaction", "overreaction", "slow diffusion", "slow incorporation",
    "information diffusion", "behavioural", "behavioral", "bias",
    "herding", "inventory", "adverse selection", "liquidity",
    "risk premium", "risk aversion", "limits to arbitrage",
    "transaction cost", "market friction", "price pressure",
    "mean-revert", "mean revert", "revert to", "reversion",
    "momentum", "trend continuation", "persistence", "autocorrelat",
    "regime", "volatility clustering", "order flow", "imbalance",
    "microstructure", "impact", "resilience",
    "inspired by", "collaborat", "emulate",
)

# Effect vocabulary -> mechanism kind. Order matters: the first kind
# whose phrases match wins, so the most specific kinds are listed
# first (a multi-agent orchestration paper also mentions "trading",
# but it is not a price mechanism).
_KIND_PHRASES = [
    ("orchestration", (
        "multi-agent", "orchestrat", "meta agent", "specialist",
        "intermediate representation", "programmatic", "team of",
        "agent pool", "reflection agent")),
    ("ml_architecture", (
        "transformer", "attention mechanism", "lstm", "deep-learning",
        "deep learning", "neural network", "attention-based")),
    ("order_flow_microstructure", (
        "order flow", "order-flow", "market microstructure",
        "microstructure", "order imbalance", "market impact",
        "adverse selection", "inventory")),
    ("time_series_momentum", (
        "time series momentum", "time-series momentum", "momentum effect",
        "momentum strateg", "trend continuation", "trend-following",
        "trend following")),
    ("mean_reversion", (
        "mean reversion", "mean-reversion", "mean-revert", "contrarian",
        "revert to the mean", "reversion")),
    ("volume", (
        "volume spike", "relative volume", "trading volume",
        "volume surge", "volume-based")),
    ("risk_premium", (
        "risk premium", "risk aversion", "limits to arbitrage")),
]

# Sentences that merely describe the paper's own procedure (not the
# market mechanism) are down-weighted, never used alone.
_PROCEDURE_CUES = (
    "we propose", "we introduce", "we evaluate", "we show", "we find",
    "in this paper", "our findings", "our architecture", "our approach",
    "experiments", "benchmark", "outperforms", "we test",
)


def _sentences(text):
    """Split an abstract into sentences (kept verbatim)."""
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text or "")
    return [p.strip() for p in parts if p.strip()]


def _classify_kind(abstract):
    """Rule-based mechanism kind from the abstract's vocabulary."""
    lowered = abstract.lower()
    for kind, phrases in _KIND_PHRASES:
        if any(p in lowered for p in phrases):
            return kind
    return "unclassified"


def _score_sentence(sentence):
    """How strongly a sentence explains a mechanism: cue-word hits,
    minus a penalty when it only describes the paper's procedure."""
    lowered = sentence.lower()
    score = sum(1 for cue in _MECHANISM_CUES if cue in lowered)
    if any(p in lowered for p in _PROCEDURE_CUES):
        score -= 1
    return score


def extract_mechanism(paper, use_llm=True):
    """Extract the MECHANISM from a paper dict (see fetch_paper).

    Returns {"mechanism": str, "mechanism_kind": str,
    "mechanism_source": "rule_based" | "llm" | "rule_based+llm",
    "llm_error": str | None, "evidence_sentences": [str, ...]}.

    The rule-based mechanism is 2-3 of the abstract's own sentences
    (the highest-scoring mechanism sentences, in abstract order) —
    verbatim, never paraphrased or invented. When an LLM is available
    (GROQ_API_KEY set) and ``use_llm`` is true, the LLM is asked to
    compress those sentences into 2-3 sentences; if it fails, the
    rule-based text stands and the failure is recorded in
    ``llm_error``. When no key is set, the LLM step is skipped
    silently and ``mechanism_source`` is "rule_based".
    """
    abstract = (paper.get("abstract") or "").strip()
    kind = _classify_kind(abstract)
    if not abstract:
        return {"mechanism": "", "mechanism_kind": kind,
                "mechanism_source": "rule_based",
                "llm_error": "no abstract returned by arXiv",
                "evidence_sentences": []}
    sents = _sentences(abstract)
    scored = sorted(
        (( _score_sentence(s), i, s) for i, s in enumerate(sents)),
        key=lambda t: (-t[0], t[1]))
    # Take the top-scoring sentences that actually carry a mechanism
    # cue (score > 0); fall back to the first two sentences so a
    # mechanism is always returned from real text, never invented.
    picked = [s for score, _, s in scored if score > 0][:3]
    if not picked:
        picked = sents[:2]
    picked.sort(key=lambda s: sents.index(s))  # abstract order
    mechanism = " ".join(picked)
    evidence = list(picked)
    result = {"mechanism": mechanism, "mechanism_kind": kind,
              "mechanism_source": "rule_based", "llm_error": None,
              "evidence_sentences": evidence}
    if not use_llm:
        return result
    llm_text, llm_error = _llm_summarise_mechanism(mechanism, paper)
    if llm_text:
        result["mechanism"] = llm_text
        result["mechanism_source"] = "rule_based+llm"
    if llm_error:
        result["llm_error"] = llm_error
    return result


# ---------------------------------------------------------------------------
# LLM path — Groq via stdlib urllib, ONLY when GROQ_API_KEY is set.
# The key is read at runtime from the environment, never written or
# logged anywhere. Verified with mocks/stubs only (no key is available
# in this environment); the rule-based path is the one that must work.
# ---------------------------------------------------------------------------

_GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
_GROQ_MODEL = "llama-3.1-8b-instant"


def _llm_summarise_mechanism(rule_mechanism, paper):
    """Ask Groq to compress the rule-based mechanism into 2-3
    sentences. Returns (text_or_None, error_or_None).

    No key set -> (None, "GROQ_API_KEY not set — rule-based summary
    kept"). Any transport / HTTP / JSON failure -> (None, <reason>).
    The key value never appears in any return value, log or exception.
    """
    import json as _json

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return None, ("GROQ_API_KEY not set — rule-based summary kept "
                      "(no LLM call made)")
    prompt = (
        "Summarise the trading mechanism below into exactly 2-3 "
        "sentences: WHY the effect should exist and UNDER WHAT "
        "CONDITIONS it holds. Use only what the text states; do not "
        "add rules, numbers or claims that are not in the text.\n\n"
        f"Paper: {paper.get('title', '')}\n"
        f"Mechanism text: {rule_mechanism}")
    payload = _json.dumps({
        "model": _GROQ_MODEL,
        "messages": [
            {"role": "system", "content": "You summarise quantitative "
             "trading mechanisms faithfully and briefly."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
        "max_tokens": 300,
    }).encode("utf-8")
    req = urllib.request.Request(
        _GROQ_URL, data=payload,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + api_key},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = _json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return None, f"Groq HTTP {exc.code} — rule-based summary kept"
    except Exception as exc:  # network / timeout / bad JSON
        return None, f"Groq call failed ({exc}) — rule-based summary kept"
    try:
        text = body["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        return None, ("Groq returned an unexpected response shape — "
                      "rule-based summary kept")
    if not text:
        return None, "Groq returned an empty summary — rule-based kept"
    return text, None


# ---------------------------------------------------------------------------
# Hypothesis derivation — falsifiable prediction + conditions
# ---------------------------------------------------------------------------

_DEFAULT_SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]

# mechanism_kind -> (prediction template, conditions, encodable?)
# ``{symbols}`` is filled with the default symbol list. The prediction
# is written so the walk-forward loop can confirm or refute it: a
# positive OOS expectancy over >= 10 OOS round trips confirms it, a
# non-positive OOS expectancy (or too few trips to judge) does not.
_PREDICTION_TEMPLATES = {
    "time_series_momentum": (
        "If short-run time-series momentum holds, then a rule that goes "
        "long when the past {lookback}-day return is positive and stands "
        "aside (or exits) when it is negative should have positive "
        "out-of-sample expectancy after Indian costs on {symbols} over a "
        "walk-forward test (>= 10 OOS round trips).",
        "Short-run horizon ({lookback}-day lookback); daily bars; "
        "trending regime — the effect is claimed for the short run, not "
        "the long run (where the same paper finds contrarian/reversal "
        "effects).",
        True),
    "mean_reversion": (
        "If mean reversion holds, then a rule that buys when the close "
        "falls below the lower Bollinger Band (20, 2) and exits above "
        "the upper band should have positive out-of-sample expectancy "
        "after Indian costs on {symbols} over a walk-forward test "
        "(>= 10 OOS round trips).",
        "Ranging / stretched-price regime; daily bars; the effect is "
        "claimed only while the price is stretched away from its mean, "
        "not in a sustained trend.",
        True),
    "volume": (
        "If volume confirms price moves, then a trend rule that only "
        "takes entries on >= 1.5x the 20-bar average volume should have "
        "higher out-of-sample expectancy after Indian costs than the "
        "same rule without the volume filter on {symbols} over a "
        "walk-forward test (>= 10 OOS round trips).",
        "Entries must show a genuine volume surge; daily bars.",
        True),
    "order_flow_microstructure": (
        "If order-flow imbalance moves prices, then a rule based on "
        "order-flow imbalance should have positive out-of-sample "
        "expectancy after Indian costs on {symbols} — NOT testable "
        "with the current indicator library (no order-book / tick "
        "data), so this prediction is recorded but not encoded.",
        "Requires order-book or tick-level order-flow data, which the "
        "current data source (daily Yahoo bars) does not provide.",
        False),
    "orchestration": (
        "If programmatic multi-agent orchestration improves decisions, "
        "then a team assembled per market state should beat a fixed "
        "workflow on the same symbols — an orchestration claim, NOT a "
        "price-level mechanism, so there is no price rule to encode "
        "and no walk-forward test of a single strategy can falsify it.",
        "Decision-orchestration claim; testable only at the team level "
        "(meta.py / graph.py), not as a price rule.",
        False),
    "ml_architecture": (
        "If the attention-based architecture learns longer-term "
        "momentum dependencies, then its momentum signals should beat "
        "benchmark time-series momentum rules net of costs — a model "
        "claim, NOT encodable with the current indicator library "
        "(no transformer/LSTM available), so this prediction is "
        "recorded but not encoded.",
        "Requires the paper's trained architecture; not a rule in the "
        "indicator library.",
        False),
    "risk_premium": (
        "If the effect is a risk premium, then the strategy should "
        "earn positive out-of-sample expectancy after Indian costs on "
        "{symbols} but with drawdowns that track the premium's risk — "
        "recorded for completeness; the specific premium named by the "
        "paper decides the encoding.",
        "Depends on the premium named by the paper.",
        False),
    "unclassified": (
        "No falsifiable price-level prediction can be derived from the "
        "abstract as classified — the mechanism kind is unclassified, "
        "so no encoding is attempted rather than one being forced.",
        "Unknown — read the full paper before deriving a prediction.",
        False),
}


def derive_hypothesis(paper, mechanism, symbols=None):
    """Turn an extracted mechanism into a hypotheses-table row dict.

    ``mechanism`` is an extract_mechanism() result. The prediction is
    the falsifiable claim; ``conditions`` states the symbols / regime /
    horizon it is claimed under. ``result_json`` records whether the
    kind is encodable with the current indicator library — a
    non-encodable kind is recorded as such, never forced into a rule.
    """
    symbols = list(symbols or _DEFAULT_SYMBOLS)
    kind = mechanism.get("mechanism_kind") or "unclassified"
    template, conditions, encodable = _PREDICTION_TEMPLATES.get(
        kind, _PREDICTION_TEMPLATES["unclassified"])
    prediction = template.format(
        symbols=", ".join(symbols), lookback=63)
    if kind == "time_series_momentum":
        conditions = conditions.format(lookback=63)
    return {
        "paper": paper.get("title") or "",
        "arxiv_id": paper.get("arxiv_id") or "",
        "mechanism": mechanism.get("mechanism") or "",
        "mechanism_kind": kind,
        "prediction": prediction,
        "conditions": conditions,
        "status": "proposed",
        "created_ts": _now(),
        "updated_ts": _now(),
        "result_json": {
            "encodable": encodable,
            "mechanism_source": mechanism.get("mechanism_source"),
            "llm_error": mechanism.get("llm_error"),
            "evidence_sentences": mechanism.get("evidence_sentences") or [],
            "abs_url": paper.get("abs_url") or "",
            "authors": paper.get("authors") or [],
            "published": paper.get("published") or "",
        },
    }


# ---------------------------------------------------------------------------
# Ingestion — fetch + extract + store (all persistence through db.py)
# ---------------------------------------------------------------------------

def _store_hypothesis(row, db_path=None):
    """Insert one hypothesis row, deduplicated on arxiv_id: a paper
    already stored is returned as-is (its id) rather than duplicated.
    Returns (hypothesis_id, was_new)."""
    conn = _db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        existing = _db.list_hypotheses(conn, arxiv_id=row["arxiv_id"])
        if existing:
            return existing[0]["id"], False
        return _db.add_hypothesis(conn, row), True
    finally:
        conn.close()


def ingest_paper(arxiv_id, db_path=None, use_llm=True):
    """Fetch one arXiv paper, extract its mechanism, derive and store
    its hypothesis. Returns {"paper", "hypothesis_id", "was_new",
    "mechanism", "error"} — ``error`` is set (and the rest empty)
    when the fetch failed; nothing is invented to fill a failed
    fetch."""
    try:
        paper = fetch_paper(arxiv_id)
    except Exception as exc:
        return {"paper": None, "hypothesis_id": None, "was_new": False,
                "mechanism": None, "error": str(exc)}
    mechanism = extract_mechanism(paper, use_llm=use_llm)
    row = derive_hypothesis(paper, mechanism)
    hyp_id, was_new = _store_hypothesis(row, db_path)
    return {"paper": paper, "hypothesis_id": hyp_id, "was_new": was_new,
            "mechanism": mechanism, "error": None}


def ingest_search(search_query, max_results=5, db_path=None, use_llm=True):
    """Search arXiv and ingest every returned paper. Returns a list of
    ingest_paper-style results (one per paper), plus a search-level
    entry when the search itself failed."""
    try:
        papers = search_papers(search_query, max_results=max_results)
    except Exception as exc:
        return [{"paper": None, "hypothesis_id": None, "was_new": False,
                 "mechanism": None, "error": f"search failed: {exc}"}]
    results = []
    for paper in papers:
        mechanism = extract_mechanism(paper, use_llm=use_llm)
        row = derive_hypothesis(paper, mechanism)
        hyp_id, was_new = _store_hypothesis(row, db_path)
        results.append({"paper": paper, "hypothesis_id": hyp_id,
                        "was_new": was_new, "mechanism": mechanism,
                        "error": None})
    return results


def ingest_seeds(db_path=None, use_llm=True):
    """Ingest the two seed papers (TradingAgents, TradingTeam)."""
    results = []
    for arxiv_id in SEED_PAPERS:
        results.append(ingest_paper(arxiv_id, db_path=db_path,
                                    use_llm=use_llm))
    return results


def list_stored(db_path=None, status=None):
    """Stored hypotheses, newest first (db.list_hypotheses)."""
    conn = _db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        return _db.list_hypotheses(conn, status=status)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_result(res):
    if res.get("error"):
        print(f"  ERROR: {res['error']}")
        return
    paper = res["paper"]
    mech = res["mechanism"]
    print(f"  [{paper['arxiv_id']}] {paper['title']}")
    print(f"      authors: {', '.join(paper['authors'][:4])}"
          + (" et al." if len(paper["authors"]) > 4 else ""))
    print(f"      published: {paper['published'][:10]} | {paper['abs_url']}")
    print(f"      mechanism_kind: {mech['mechanism_kind']} "
          f"(source: {mech['mechanism_source']})")
    print(f"      mechanism: {mech['mechanism'][:400]}")
    if mech.get("llm_error"):
        print(f"      llm: {mech['llm_error']}")
    print(f"      hypothesis id: {res['hypothesis_id']} "
          f"({'new' if res['was_new'] else 'already stored'})")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Paper-reading researcher: fetch arXiv papers, "
                    "extract the mechanism, store a falsifiable "
                    "hypothesis. Paper trading only.")
    ap.add_argument("--id", default=None,
                    help="one arXiv id, e.g. 1702.07374")
    ap.add_argument("--search", default=None,
                    help="arXiv search query, e.g. "
                         "'cat:q-fin.TR AND all:momentum'")
    ap.add_argument("--seeds", action="store_true",
                    help="ingest the TradingAgents + TradingTeam seeds")
    ap.add_argument("--search-all", action="store_true",
                    help="run the default quant-mechanism searches")
    ap.add_argument("--max-results", type=int, default=5)
    ap.add_argument("--list", action="store_true",
                    help="list stored hypotheses")
    ap.add_argument("--status", default=None,
                    help="filter --list by status")
    ap.add_argument("--no-llm", action="store_true",
                    help="skip the LLM summariser even if GROQ_API_KEY "
                         "is set (rule-based only)")
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)
    use_llm = not args.no_llm

    if args.list:
        rows = list_stored(args.db, status=args.status)
        print(f"stored hypotheses: {len(rows)}")
        for r in rows:
            print(f"  [{r['id']}] {r['arxiv_id']} ({r['status']}) "
                  f"{r['mechanism_kind']}: {r['paper'][:70]}")
            print(f"      prediction: {(r['prediction'] or '')[:200]}")
        return 0
    if args.id:
        res = ingest_paper(args.id, db_path=args.db, use_llm=use_llm)
        _print_result(res)
        return 0 if not res.get("error") else 1
    if args.search:
        results = ingest_search(args.search, max_results=args.max_results,
                                db_path=args.db, use_llm=use_llm)
        for res in results:
            _print_result(res)
        return 0 if all(not r.get("error") for r in results) else 1
    if args.seeds:
        results = ingest_seeds(db_path=args.db, use_llm=use_llm)
        for res in results:
            _print_result(res)
        return 0 if all(not r.get("error") for r in results) else 1
    if args.search_all:
        failed = 0
        for query in DEFAULT_SEARCHES:
            print(f"search: {query}")
            results = ingest_search(query, max_results=args.max_results,
                                    db_path=args.db, use_llm=use_llm)
            for res in results:
                _print_result(res)
                failed += 1 if res.get("error") else 0
        return 0 if not failed else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
