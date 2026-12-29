# Agent Features Checklist — What a Basic Autonomous Agent Should Have

> Purpose: a concrete, tick-off-able checklist for building a basic autonomous
> agent in Python (here: a paper-trading agent). Each item has a one-line
> description, an implementable acceptance test, and the source(s) it came from.
> Researched 29 Dec 2026. Only features the sources below actually describe
> are listed; nothing here is invented.
>
> Scope note: the sources agree on a single-agent core (perceive → plan →
> act → observe, looped). Multi-agent orchestration is listed at the end as
> optional — several sources explicitly warn to start single-agent and split
> only when there is a clear reason.

## How to use this file

- Tick `- [x]` only when the acceptance test in the item passes in code.
- "Basic" = the items in sections 1–9. Section 10 is optional / later.

---

## 1. The core loop

- [ ] **1.1 Perceive → Plan → Act → Observe loop** — One function runs a
  repeating cycle (observe state, reason/plan, execute one action, feed the
  result back as the next observation) until the goal is met or a stop
  condition fires. *Acceptance: a run executes ≥2 cycles and each tool result
  is visible to the next planning step.* — Sources: Anthropic; Mishra
- [ ] **1.2 LLM as reasoning engine, harness as controller** — The LLM
  decides what to do next; plain code (not the model) owns state, tool
  dispatch, and loop control. *Acceptance: swapping the LLM call leaves loop,
  state, and tools working.* — Sources: Anthropic; EmergentMind (single-agent)
- [ ] **1.3 ReAct-style interleaving** — Reasoning traces and actions
  alternate (`Thought → Action → Observation`), so the plan is revised after
  each observation rather than fixed up front. *Acceptance: a failed/changed
  observation changes the next planned action.* — Sources: Mishra; Anthropic;
  EmergentMind (single-agent)
- [ ] **1.4 Explicit stopping conditions** — The loop ends on goal
  completion, a max-iteration/step cap, a timeout, or a cost/token budget —
  never by running forever. *Acceptance: a run that cannot finish halts at
  the cap and reports why.* — Sources: Anthropic; Rajpoot (error recovery);
  Aigrants (retry/escalation)

## 2. Perception / observation

- [ ] **2.1 Structured observation intake** — The agent reads its
  environment as structured data (user goal, tool/API outputs, file contents,
  DB rows, market ticks) and normalises it into a common observation format
  before reasoning. *Acceptance: every input type the agent supports parses
  into the same observation schema.* — Sources: Mishra; AI Brunch; Crashtech
- [ ] **2.2 Grounding in live environment state** — Each step re-reads
  ground truth from the environment (e.g. tool results, portfolio/market
  state) instead of reasoning from stale or assumed state. *Acceptance: after
  an action changes state, the next observation reflects the new state.* —
  Sources: Anthropic; Futuremake
- [ ] **2.3 Observation truncation / summarisation** — Long tool outputs
  are summarised or truncated before being put in context, so the context
  window is not flooded. *Acceptance: a run with a very large tool output
  still fits the context limit.* — Sources: Mishra; Toiyeu

## 3. Planning / reasoning

- [ ] **3.1 Goal decomposition** — A high-level goal is broken into
  concrete sub-tasks/steps before execution. *Acceptance: a goal produces a
  written sub-task list the loop works through.* — Sources: Mishra; NashTech;
  Geekscoder
- [ ] **3.2 Short-horizon re-planning** — The agent plans only the next
  chunk, acts, observes, then re-plans, rather than committing to a full
  plan up front. *Acceptance: a mid-run change in the environment causes a
  revised plan, not blind continuation.* — Sources: Futuremake; Geekscoder
- [ ] **3.3 Chain-of-Thought reasoning** — The agent produces an explicit
  step-by-step reasoning trace before acting, improving accuracy on
  multi-step decisions. *Acceptance: each action is preceded by a logged
  reasoning trace.* — Sources: Mishra; EmergentMind (single-agent)
- [ ] **3.4 Hierarchical planning (optional for basic builds)** —
  Maintain a high-level goal tree plus a queue of immediate actions.
  *Acceptance: sub-goals can be checked off independently of the top goal.* —
  Sources: Mishra; Crashtech

## 4. Goal management

- [ ] **4.1 Checkable goal-state contract** — Every goal states success
  criteria, constraints/budgets, prohibited outcomes, and a delivery
  condition that can be checked, not just a vibe. *Acceptance: for any goal,
  the agent can answer "done / not done" by a test, not by opinion.* —
  Sources: Futuremake; Anthropic (Appendix 1: clear success criteria)
- [ ] **4.2 Goal progress tracking** — The agent tracks which sub-tasks
  are done, in progress, or blocked, and reports progress against the goal.
  *Acceptance: a run log shows sub-task status at any point.* — Sources:
  Mishra; NashTech
- [ ] **4.3 Ambiguity handling** — When the goal or an observation is
  ambiguous, the agent either asks for clarification or records a stated
  assumption and proceeds. *Acceptance: an ambiguous instruction yields a
  clarification question or a logged assumption, never a silent guess.* —
  Sources: Mishra; NashTech

## 5. Tool use

- [ ] **5.1 Typed tool schemas + function calling** — Each tool is
  declared with a name, description, and typed arguments; the LLM outputs a
  structured call, code executes it, and the result returns as context.
  *Acceptance: a malformed tool call is rejected by schema validation before
  execution.* — Sources: Mishra; AI Brunch; EmergentMind (single-agent)
- [ ] **5.2 Documented, minimal toolset** — Tools have clear
  documentation and the agent gets only the tools it needs (permission
  scoping). *Acceptance: every tool has a docstring/description the model
  can read; no unused high-privilege tool is exposed.* — Sources: Anthropic;
  Mishra
- [ ] **5.3 Tool-result feedback** — Every tool result (including errors)
  is fed back into the next reasoning step as an observation. *Acceptance:
  a tool error changes the agent's next decision.* — Sources: Anthropic;
  AI Brunch
- [ ] **5.4 Sandboxed / safe tool execution** — Side-effecting tools run
  in a sandbox or with explicit limits so a bad call cannot do unbounded
  damage. *Acceptance: a tool cannot write outside its allowed scope.* —
  Sources: Mishra; Anthropic

## 6. Memory

- [ ] **6.1 Short-term / working memory** — The current session's context
  (goal, plan, recent turns, recent tool outputs) is held in the active
  context window / a message buffer and is lost when the run ends.
  *Acceptance: the agent recalls the last few steps without re-reading disk.* —
  Sources: Toiyeu; Amirtahan; Mishra; Gotburnout
- [ ] **6.2 Episodic memory** — A persistent, timestamped log of past
  episodes — `(goal, steps taken, outcome, feedback)` — retrievable by
  similarity/time, so the agent can ask "what did I do last time?".
  *Acceptance: after a restart, the agent can retrieve a past run's steps
  and outcome.* — Sources: Toiyeu; Amirtahan; Mishra; Gotburnout
- [ ] **6.3 Semantic memory** — A persistent store of distilled facts
  and generalisations detached from any single event (e.g. rules, user
  preferences, domain facts), retrieved by similarity, with duplicates
  merged. *Acceptance: a fact learned in one session is recallable in a
  later session without re-deriving it.* — Sources: Toiyeu; Amirtahan;
  Gotburnout
- [ ] **6.4 Procedural memory (skill library)** — Reusable know-how
  (tested code/recipes/strategies) saved after a success and retrieved when
  a similar task arises, instead of solving from scratch. *Acceptance: a
  repeated task reuses a saved skill rather than re-deriving it.* — Sources:
  Toiyeu; Mishra; Gotburnout
- [ ] **6.5 Memory retrieval (RAG / hybrid search)** — Retrieval combines
  vector similarity with keyword search (and re-ranking), not similarity
  alone. *Acceptance: retrieval returns the relevant memory for a query
  about a past event, not just the most similar document.* — Sources:
  Toiyeu; Mishra
- [ ] **6.6 Memory consolidation & forgetting** — Old episodic records
  are periodically summarised into semantic facts, low-signal memories are
  pruned/decayed, and contradictions are detected on write. *Acceptance:
  the memory store does not grow unboundedly and stale facts are removed
  or superseded.* — Sources: Toiyeu; Gotburnout; Amirtahan

## 7. Learning from experience (without retraining)

- [ ] **7.1 Learning lives in the harness, not the weights** — The base
  model stays frozen; improvement comes from memory, prompting, and stored
  reflections/skills. *Acceptance: the agent improves on a repeated task
  with no fine-tuning step.* — Sources: Toiyeu; Reflexion (Shinn et al.)
- [ ] **7.2 Experience replay** — Successful execution traces (task,
  reasoning, outcome) are stored and the most similar past successes are
  injected as few-shot context for new tasks. *Acceptance: a new task
  similar to a past success starts with that trace in context.* — Sources:
  Toiyeu
- [ ] **7.3 Skill extraction after success** — After solving a task, the
  agent saves the reusable part as a named skill (code + description +
  embedding for when to use it). *Acceptance: a solved sub-problem is saved
  and later retrieved for a similar problem.* — Sources: Toiyeu

## 8. Self-evaluation / reflection

- [ ] **8.1 Evaluator: score the outcome** — A separate check (exact
  match, heuristic, rule, or LLM-as-judge) scores each trajectory/output
  against the goal's success criteria. *Acceptance: every run ends with a
  pass/fail score and the criterion it was judged against.* — Sources:
  Reflexion (Shinn et al.); Anthropic (evaluator-optimizer workflow)
- [ ] **8.2 Reflection after failure (Reflexion)** — On failure, the
  agent generates a verbal critique (what failed, why, what to do
  differently), stores it in episodic memory, and uses it on the next
  attempt. *Acceptance: a repeated task fails the same way at most once —
  the second attempt's context contains the reflection.* — Sources:
  Reflexion (Shinn et al.); Toiyeu; EmergentMind (reflection agent)
- [ ] **8.3 Pre-execution (prospective) critique** — Before a risky or
  irreversible action, a critic checks the plan against known error
  patterns and forces revision until it passes. *Acceptance: a plan matching
  a known past error is flagged before execution.* — Sources: EmergentMind
  (reflection agent)
- [ ] **8.4 Evaluator–optimizer loop** — One pass generates, another
  evaluates against clear criteria and feeds back, looping until the
  critique passes or a try limit is hit. *Acceptance: output quality
  improves across iterations on a task with clear criteria, and the loop
  terminates.* — Sources: Anthropic
- [ ] **8.5 Regression / success metrics over time** — Track success
  rate, latency, cost, and (where relevant) human satisfaction per task,
  timestamped, with a fixed suite of hard tasks re-run on schedule to
  detect regression. *Acceptance: a dashboard/log shows success rate over a
  sliding window and a re-run of the hard-task suite.* — Sources: Toiyeu

## 9. Error recovery, guardrails & safety

- [ ] **9.1 Failure classification before retry** — Failures are classed
  (transient / permanent / model / permission-state / policy) and the
  recovery follows the class — e.g. never blind-retry a permanent (4xx /
  validation) failure. *Acceptance: a permanent error is surfaced, not
  retried; a transient error is retried.* — Sources: Aigrants; Midpoint;
  Rajpoot
- [ ] **9.2 Bounded retries with backoff** — Per-tool retries are capped
  (e.g. 2–3) with exponential backoff and jitter; whole-run retries are
  capped separately. *Acceptance: no tool is retried beyond its cap.* —
  Sources: Rajpoot; Aigrants
- [ ] **9.3 Loop / no-progress detection** — Repeated identical
  `(tool, args)` calls and runs with no progress signal are detected; the
  agent reflects and re-plans once, then escalates or exits gracefully.
  *Acceptance: the same failing call 3 times triggers a strategy change or
  a stop, not a 4th identical call.* — Sources: Vidyal; Amirtahan
  (same-failing-action >3 times → abort/escalate); Rajpoot
- [ ] **9.4 Fallback paths** — Critical operations have a weaker-but-
  available fallback (e.g. a second data source) when the primary fails.
  *Acceptance: a primary-tool outage still yields a degraded result, not a
  crash.* — Sources: Rajpoot
- [ ] **9.5 State checkpointing & resume** — State is persisted at each
  step so a crashed/interrupted run can resume from the last checkpoint
  instead of restarting. *Acceptance: killing a run mid-way and restarting
  resumes from the last checkpoint.* — Sources: Rajpoot; Aigrants; Midpoint
- [ ] **9.6 Idempotency** — Side-effecting actions use stable idempotency
  keys so a retry cannot double-apply an effect. *Acceptance: retrying a
  completed side effect does not duplicate it.* — Sources: Aigrants; Midpoint
- [ ] **9.7 Escalation / human-in-the-loop** — When the agent cannot
  proceed, it pauses and hands off to a human (or a stronger model / a
  ticket) with the evidence, attempts, and next steps — never failing
  silently. *Acceptance: a terminal failure produces a handoff packet with
  history and a reason.* — Sources: Anthropic; Mishra; Rajpoot; Aigrants
- [ ] **9.8 Budgets & circuit breakers** — Hard caps on steps, tokens,
  wall-clock time, and cost per run; hitting a cap ends the run gracefully
  with a partial result. *Acceptance: a run exceeding its cost/step budget
  stops and reports a partial result.* — Sources: Rajpoot; Aigrants; Vidyal
- [ ] **9.9 Guardrails & approval gates** — High-risk / irreversible
  actions require a human approval checkpoint; a separate check screens
  for policy violations that retries cannot override. *Acceptance: an
  irreversible action cannot execute without approval.* — Sources:
  Anthropic; Mishra; Midpoint
- [ ] **9.10 Observability: logging & audit trail** — Every step, tool
  call, error, and recovery action is logged with its class, so failures
  are diagnosable after the fact. *Acceptance: any past run can be
  reconstructed from logs alone.* — Sources: Rajpoot; Aigrants; Midpoint

## 10. Optional / later (sources say: not the default)

- [ ] **10.1 Orchestrator–workers / multi-agent** — A central agent
  decomposes a goal and delegates sub-tasks to specialist workers, then
  synthesises results. Only add when a single agent demonstrably cannot
  cope (context overflow, parallelisable work). *Acceptance: a task that
  overflows one agent's context completes via delegation.* — Sources:
  Anthropic; Mishra
- [ ] **10.2 Debate / critique between agents** — Multiple agents solve
  independently and critique each other; useful for some reasoning tasks
  at the cost of many more model calls. — Sources: Mishra
- [ ] **10.3 Prompt optimisation from accumulated runs (e.g. GEPA)** —
  Periodically sample trajectories, diagnose failures, propose prompt
  updates, A/B-test them, and deploy only if they measurably beat the old
  prompt. — Sources: Toiyeu

---

## Sources

Primary / peer-reviewed:

1. Anthropic — "Building effective agents" (Dec 2024, updated note 2026).
   https://www.anthropic.com/engineering/building-effective-agents
2. Shinn, N. et al. — "Reflexion: Language Agents with Verbal Reinforcement
   Learning", NeurIPS 2023. https://arxiv.org/html/2303.11366

Surveys / syntheses (secondary — useful for the consensus view, not
peer-reviewed primary evidence):

3. Mishra, S. — "AI Agents: The Next Frontier" (self-published whitepaper,
   May 2026, updated Oct 2026). https://sudhirmishra.in/whitepapers/ai-agents/
4. EmergentMind — "Single-Agent Architectures Overview".
   https://www.emergentmind.com/topics/single-agent-architectures
5. EmergentMind — "Reflection Agent: Self-Correcting AI".
   https://www.emergentmind.com/topics/reflection-agent
6. Arunkumar et al. (2026) — "Agentic AI Architectures, Taxonomies, and
   Evaluation", arXiv:2601.12560, summarised at
   https://www.june.kim/reading/cognitive-architecture/arunkumar-2026/
7. Crashtech — "The Anatomy of an AI Agent: Dissecting the Six Core
   Structural Layers".
   https://crashtech.in/articles/anatomy-of-an-ai-agent-perception-planning-memory-tools/
8. AI Brunch — "AI Agent Architecture: Components & How Modern Agents Work".
   https://aibrunch.ai/learn/ai-agents/anatomy-of-modern-ai-agent
9. Futuremake — "The Architecture of Autonomy: From Prompting Agents to
   Designing Autonomy". https://futuremake.io/articles/designing-autonomy.html
10. NashTech — "What Is an AI Agent? Components, Loop, and Types".
    https://blog.nashtechglobal.com/what-is-an-ai-agent-components-loop-and-types/
11. Geekscoder — "What Is an Agent in AI? How Autonomous Systems Work".
    https://www.geekscoder.com/what-is-an-agent-in-ai-how-autonomous-systems-work-965d43b496439f08f88d

Memory / learning:

12. Toiyeu — "Memory and Self-Improvement in AI Agents" (Jun 2026).
    https://toiyeu.ai/en/agi/memory-and-self-improvement/
13. Tahan, A. — "Designing stateful memory architectures for autonomous AI
    agents" (Nov 2026).
    https://www.amirtahan.ir/blog/2026-11-17-designing-stateful-memory-architectures-for-autonomous-ai-agents
14. Gotburnout — "Agent Memory".
    https://gotburnout.io/en/glossary/agents/agent-memory

Error recovery / guardrails:

15. Rajpoot — "LLM Agent Error Recovery in 2026 — Patterns That Don't Loop
    Forever". https://blog.rajpoot.dev/posts/ai/llm-agent-error-recovery-2026/
16. Midpoint — "AI Agent Failure Recovery Playbook: Retry & Rollback".
    https://midpoint.ai/post/ai-agent-failure-recovery-playbook
17. Aigrants — "Agent Retry and Escalation Frameworks".
    https://aigrants.in/topics/agent-retry-and-escalation-frameworks
18. Vidyal — "Detecting and Recovering from Agent Loops".
    https://vidyal.ai/blog/agent-loop-detection-recovery/

## Honesty notes

- The consensus core across nearly all sources is small: a perceive–plan–
  act–observe loop, an LLM reasoning engine, typed tool use, memory, and
  bounded error recovery. The longer lists (four memory tiers, reflection
  variants, skill libraries) come from the memory/learning sources, not from
  every source.
- Items 10.1–10.3 are included only as "later" — Anthropic and Mishra both
  advise starting with the simplest single-agent design and adding
  complexity only when measurement shows it is needed.
- Where sources disagree on a number (e.g. max steps: 12 in one guide,
  30–50 for coding agents in another), the checklist states the mechanism
  and a typical value rather than a single canonical number.
