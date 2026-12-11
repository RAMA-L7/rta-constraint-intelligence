# Ṛta — Product Risk Decision Framework

> **Document kind:** decision discipline (process) · **Status:** permanent reference.
> **Scope:** product-development decisions only. This document changes no
> engine, API, CLI, UI, tests, feature, or product behavior, and does not
> touch the frozen validation product (`v1.5.8-validation`).
>
> **Inspiration:** a short video presenting a three-outcome risk heuristic —
> *best possible outcome / most likely outcome / worst possible outcome*, with
> the decision resting on whether the likely outcome moves toward the goal and
> whether the worst case is survivable. This document **adapts** that heuristic
> into Ṛta's decision discipline. The video's author does not endorse Ṛta, and
> nothing here is quoted from it.
>
> **Hierarchy:** this is decision *discipline*, not strategy. It overrides
> nothing. The authority order is unchanged —
> `rta/docs/company/PRODUCT_CHARTER.md` → `docs/product/FUNCTIONAL_BASELINE.md`
> → `STRATEGIC_PRODUCT_PLAN.md` → `STRATEGIC_DECISION_TREE.md` (canonical
> numbers) → PLAN A/B/C → `12_MONTH_ROADMAP.md`. If this document disagrees
> with any of those, this document is wrong.

---

## 1. Purpose

Ṛta is engineering-complete but adoption-unproven (see
`STRATEGIC_PRODUCT_PLAN.md` §2): 19 verified capabilities, a frozen
deterministic engine, and no validated external users yet. In that state the
scarcest resource is **engineering time and trust — not ideas**. Ideas are
cheap; the repo has repeatedly proven it can build things. What it has not
proven is which things engineers come back to.

This framework exists so that every significant proposal — feature, expansion,
direction — is examined for risk *before* implementation:

- **What is the best case, honestly stated?**
- **What is most likely, on evidence rather than hope?**
- **What is the worst case, including damage to trust?**
- **Can we survive the worst case?**
- **What is the cheapest experiment that answers the real question?**

It complements the Charter's Product Decision Rule (`PRODUCT_CHARTER.md` §11):
the Charter asks whether a proposal is in scope, deterministic, trustworthy,
and creep-free; this framework asks whether it is *worth the risk* and how to
test that with the least spend. Both are applied before investment.

## 2. Core principle

> **Do not ask only whether we can build something. Ask whether it is worth the
> risk to build it.**

"Can we build it" is a technical question the repository can almost always
answer yes to. "Worth the risk" is a product question that requires evidence,
worst-case thinking, and an explicit cheap experiment. Plan A exists because
the product is ahead of its evidence; this principle keeps it that way.

## 3. The Ṛta Risk Decision Framework

For every significant proposal, work through A–F in order. Write the answers
down — a one-page memo is enough.

### A. BEST CASE

- What is the maximum useful outcome if everything goes right?
- How, specifically, would this move Ṛta toward its strategic goal: the
  repeatable **validate → diff → CI gate → report** loop (Plan A) and the
  evidence collected from real engineers?

### B. MOST LIKELY CASE

- Based on current evidence, what is most likely to actually happen?
- Label every supporting claim **EVIDENCE** (observed/measured/verified) or
  **ASSUMPTION** (believed but unverified). If the case rests mostly on
  ASSUMPTION, say so — that is the signal that matters.

### C. WORST CASE

- What if the central assumption is completely wrong?
- Check damage in every dimension that matters to Ṛta: **trust** (the
  Charter's first-class asset, §9.3), **technical debt**, **engineering
  time**, **positioning confusion**, and **adoption harm**.
- For Ṛta specifically, worst cases often involve trust: a claim misread as
  timing correctness, an "AI" impression, or a scope overclaim. Those are
  worse than wasted code.

### D. COST OF BEING WRONG

Estimate, roughly and honestly:

- engineering time (build + maintain)
- complexity added to a deliberately frozen, minimal engine
- maintenance burden (tests, docs, parity, support)
- user trust (can this mislead or weaken a disclosure?)
- product positioning (does it blur the block-level constraint-quality story?)
- opportunity cost (what validated work does it displace?)
- IP / security / reputation risk where relevant

### E. CAN WE SURVIVE THE WORST CASE?

- If yes, state *why*: reversible decision? bounded scope? protected by a
  freeze? isolated from the engine? removable without breaking parity?
- If no — or if survival depends on assumptions — **stop or reduce the
  experiment**. Never proceed on "it probably won't be that bad."

### F. CHEAPEST VALID EXPERIMENT

- What is the smallest experiment that answers the important question?
- **Prefer evidence over implementation.** If a guide, a sample, an interview,
  or a rerunnable artifact answers it, that beats building the feature.
- A valid experiment must have a measurable success/failure signal tied to the
  canonical metrics (`STRATEGIC_DECISION_TREE.md` §2), not a feeling.

## 4. Decision rule

| Decision | Conditions |
|---|---|
| **TAKE THE EXPERIMENT** | The likely outcome moves Ṛta toward its goal **and** the downside is survivable **and** the experiment is cheap **and** success/failure is measurable |
| **WAIT FOR EVIDENCE** | Value is mostly assumption **or** the downside is significant **or** a cheaper validation experiment exists |
| **DON'T BUILD** | Likely value is weak **or** it does not strengthen the product strategy **or** the downside is high **or** evidence contradicts the proposal |
| **REDUCE SCOPE** | The idea has real potential but the full implementation is too risky — build the smallest credible slice and test it |

Every decision records the specific evidence that would change it.

## 5. Ṛta-specific examples

Each example: **Best case → Most likely → Worst case → Cheapest experiment →
Decision.** These are illustrative applications of the framework, not new
strategy; each is consistent with the Plan documents and the Charter.

### 5.1 GitHub CI Gate (shipped — `f9151da`)

- **Best case:** every SDC change in a team repo is gated; the gate becomes
  the retention loop and the differentiator.
- **Most likely:** individual engineers adopt it in a few repos; one pilot
  team sustains it. (ASSUMPTION until measured.)
- **Worst case:** unused, or seen as redundant with incumbent flows; no team
  sustains it.
- **Cheapest experiment:** in-repo Action + self-test + one-place contract doc
  + 5-minute guide, then one real repository. (Done; the remaining experiment
  is real-team adoption.)
- **Decision:** TAKE — shipped; now measured against the canonical **sustained
  CI team** metric (≥1 team running the gate ≥1 continuous month).

### 5.2 5-minute Test Drive (shipped — `35c72a5`)

- **Best case:** converts a site visitor into a CLI user in under 10 minutes.
- **Most likely:** a few engineers complete the flow; a subset proceeds to the
  gate. (ASSUMPTION until the cohort runs.)
- **Worst case:** guide gaps or confusion; no one finishes unassisted — which
  is still valuable evidence.
- **Cheapest experiment:** the guide itself + clean-environment verification +
  the realistic DMA sample, then the 3–5 engineer validation cohort on
  `v1.5.8-validation`.
- **Decision:** TAKE — shipped and frozen; the cohort is the measurement.

### 5.3 100% coverage fixture (committed internally — `c62856c`)

- **Best case:** a credible, rerunnable benchmark that skeptics can verify.
- **Most likely:** an internal evidence and regression asset.
- **Worst case:** misread as "100% correctness" — a trust failure the moment
  it is promoted without the "Coverage is NOT correctness" disclosure.
- **Cheapest experiment:** the fixture + removal tests proving the score is a
  deterministic function of content. (Done.)
- **Decision:** TAKE as internal evidence; **promotion is gated** on engineer
  evidence, and any external use must carry the exact trust wording
  (see `HIGH_COVERAGE_SDC_FIXTURE_REPORT.md`).

### 5.4 AI SDC assistant

- **Best case:** lowers the barrier to acting on findings.
- **Most likely:** convenience users have not asked for, with a real risk of
  reading as probabilistic analysis.
- **Worst case:** leaks into analysis or reads as AI results — destroying the
  deterministic identity that is the product's core (`PRODUCT_CHARTER.md`
  §6.3, §7.2; Plan C C5).
- **Cheapest experiment:** none needed — the Charter already answers this for
  V1 (no AI, non-negotiable).
- **Decision:** DON'T BUILD now; re-evaluate only on G7-level evidence and
  explicit user demand, strictly inside Charter §7 boundaries.

### 5.5 New SDC analysis feature

- **Best case:** catches another class of constraint problem early.
- **Most likely:** another capability in an unproven adoption loop, small
  usage, added maintenance on a frozen engine.
- **Worst case:** scope creep that dilutes the validate → diff → gate → report
  focus and adds parity burden.
- **Cheapest experiment:** run a real SDC corpus through the existing engine
  and measure the actionable-finding rate (canonical metric) before proposing
  any new rule or dimension.
- **Decision:** WAIT FOR EVIDENCE / REDUCE SCOPE — the engine is frozen; new
  engine behavior enters only via the documented correctness-regression path
  (`FUNCTIONAL_BASELINE.md` §2).

### 5.6 SaaS / cloud direction

- **Best case:** recurring revenue at scale.
- **Most likely:** years of infrastructure work while directly conflicting
  with the offline / no-upload trust story (Plan B B5).
- **Worst case:** destroys the trust position that makes the offline CLI
  valuable, plus security and ops burden.
- **Cheapest experiment:** none — the Charter (§2.5) and Plan A §7 already
  reject this; Plan C C6 lists it as highest-cost, last, evidence-gated.
- **Decision:** DON'T BUILD (see `PLAN_C_EXPANSION.md` C6).

## 6. Relationship to Plan A / B / C

This framework **does not replace** the existing strategy:

- **Plan A / B / C remain the strategic decision system**, with activation
  and success defined by the canonical thresholds in
  `STRATEGIC_DECISION_TREE.md` §2 (Plan A continuation: ≥10 external
  users/quarter, ≥20% repeat, engine green; Plan B activation: two consecutive
  quarters below those or <1 sustained CI team; Plan B success: ≥20 external
  users/quarter, ≥2 sustained CI teams, ≥1 public reference; Plan C: G5/G7).
- This framework is the **discipline applied before individual investments**
  within whatever plan is active. It feeds decisions; it never redefines the
  strategy or invents thresholds.
- A proposal that passes the risk framework is still checked against the
  Charter and the active plan. A proposal that fails the risk framework is
  deferred or rejected regardless of how impressive it is technically.

**No new adoption metrics or thresholds are introduced by this document.** If
a number is needed, it comes from `STRATEGIC_DECISION_TREE.md` §2.

## 7. Relationship to rta-product-review

The `rta-product-review` skill (`.claude/skills/rta-product-review/SKILL.md`)
is the execution vehicle for this framework at proposal time. The intended
relationship — to be reflected in the skill when it is next updated (not
changed by this task):

1. What problem does this solve, and for whom?
2. What evidence do we have? (EVIDENCE vs ASSUMPTION)
3. What is the **best case**?
4. What is the **most likely case**?
5. What is the **worst case**, including trust damage?
6. What is the **cost of being wrong**?
7. **Can we survive the worst case?**
8. What is the **cheapest valid experiment**?
9. Verdict: **BUILD / WAIT FOR EVIDENCE / DON'T BUILD** (add REDUCE SCOPE when
   the idea is promising but the full implementation is too risky).

The skill's verdicts map directly to §4 of this framework. This document is
the reference; the skill is the per-proposal application.

## 8. Evidence discipline

- **EVIDENCE** = observed, measured, or verified: test output, a rerunnable
  artifact, a recorded user session, a documented real-SDC result.
- **ASSUMPTION** = believed but unverified: expectations about users, markets,
  or behavior that no measurement supports yet.
- Never treat the following as evidence of customer value:
  - agent confidence ("I believe users want this")
  - feature completeness ("it works, therefore it matters")
  - test count (a green full-suite proves engineering rigor, not adoption)
  - technical difficulty ("hard to build, so it must be valuable")

This matches the strategy package's premise (`STRATEGIC_PRODUCT_PLAN.md` §2):
the product is engineering-complete and **adoption-unproven**. Engineering
evidence and product evidence are different currencies; this framework keeps
them separate.

## 9. Freeze discipline

This framework must **never** be used as an excuse to break a
product-validation freeze.

During the `v1.5.8-validation` cohort:

- **no product changes** — no code, UI, wording, or "quick fixes"
- **no feature additions**
- **collect evidence first** — record engineer sessions, do not react to
  individual findings mid-cohort

The framework applies to *proposals*; the freeze protects the *experiment*.
If an engineer hits a problem during validation, it is recorded, not fixed,
until the cohort evidence is classified (continue Plan A / fix one issue and
rerun / investigate Plan B — per `STRATEGIC_DECISION_TREE.md` §4).

## 10. Permanent principles

- Evidence before expansion.
- Small experiments before large implementations.
- Technical capability does not equal product value.
- Worst-case thinking protects the project.
- Do not confuse possibility with probability.
- Preserve trust as a first-class product asset.
- Prefer reversible decisions when uncertainty is high.
- Never move the goalposts to justify a feature.
- If evidence says stop, stop.
- If evidence says continue, invest deliberately.

---

*This document is decision discipline only. It changes no implementation, no
strategy threshold, and no frozen product behavior. Authority remains with the
Product Charter and Functional Baseline; canonical metrics remain in
`STRATEGIC_DECISION_TREE.md`.*
