# Ṛta Engineering Principles

## Purpose

This document records **durable engineering principles adopted by Ṛta**.
They guide future product architecture, implementation decisions, and agent
behavior. They are not individual feature requirements, and they do not
change any frozen product behavior by themselves.

These principles were **inspired by external engineering material**
(a discussion of context-aware software development). The external source
is **inspiration, not authority**: every idea drawn from it was reviewed for
applicability to Ṛta before adoption, and only the project-specific
interpretation below was retained.

The Ṛta interpretation in one sentence:

> A constraint should be evaluated using the relevant timing, object,
> hierarchy, design, and relationship context that is actually available,
> while explicitly identifying missing or unsupported context.

---

## Principle 1: Context Before Analysis

Understand relevant constraint context before making an engineering
judgment. Relevant context may include:

- clocks and clock relationships
- endpoints (`-from` / `-to`) and their canonical forms
- hierarchy and referenced objects
- related constraints (setup/hold pairs, min/max, exceptions)
- design/netlist context when available
- baseline/diff information
- the support boundary itself

Do not invent missing context. If required context is unavailable, say so
explicitly.

## Principle 2: Relevant Context, Not Everything

More data is not automatically better. Resolve the **smallest relevant
context necessary** for a particular analysis. Avoid indiscriminate
repository-wide or design-wide processing when the analysis does not
require it. (Implemented example: findings carry a targeted `context`
block, not a dump of the whole SDC or netlist.)

## Principle 3: Respect the Existing Engineering Model

New analysis must fit the existing Ṛta architecture. Reuse existing:

- parsers (`sdc_preprocess`, `tcl_resolver`)
- object models and canonicalization (`_endpoint_key`,
  `constraint_interactions` records)
- evidence structures (`Issue.identity`, `Issue.context`)
- rule/checker infrastructure (`rules_registry`)
- design context (`design_context`, `design_coverage`)
- serialization, reporting, CLI/API paths

Do not duplicate logic merely because it is convenient. A second
implementation of the same analysis is a defect even when it passes tests.

## Principle 4: Analyze Before Recommending

Establish, and keep visually separate:

```
FACT → EVIDENCE → INTERPRETATION → NEXT ACTION
```

A recommendation must not be presented as a fact. A missing-context
condition must never be silently converted into a positive conclusion.
Example: `hold_fix_search_scope=IDENTICAL_ENDPOINTS_ONLY` states what the
rule searched — it does not claim the multicycle hold relationship is
"correct".

## Principle 5: Evidence First

Findings should expose the evidence that supports them: command, source
location, referenced object, clock, scope, related constraint, resolved
state, design context, relevant values. The UI, CLI text, JSON, API, and
reports must consume the **same underlying evidence** — presentation layers
render; they never re-derive or reinterpret.

## Principle 6: Verify System Fit

Where supported, evaluate a finding against available system context:

SDC ↔ clock model · SDC ↔ object model · SDC ↔ hierarchy ·
SDC ↔ netlist · SDC ↔ related constraints · SDC ↔ baseline

Passing a parser or rule test is not sufficient evidence that a constraint
is correct. Equally, lack of available context must not be treated as proof
of incorrectness.

## Principle 7: Explicit Context States

Use explicit states where appropriate:

`RESOLVED` · `NOT_AVAILABLE` · `NOT_SUPPORTED` · `AMBIGUOUS` ·
`NOT_VALIDATED`

Never replace unavailable evidence with guessed values. Do not introduce
arbitrary confidence scores as a substitute for engineering evidence —
"we don't know because the required context isn't available" is the
trustworthy answer.

## Principle 8: Deterministic Engineering

Ṛta remains deterministic: the same input and available context must
produce the same output, byte-for-byte where serialized. No LLM or
probabilistic reasoning may be introduced merely to implement these
principles.

## Principle 9: External Engineering Feedback Becomes Knowledge

When an external engineer reports a real issue:

```
observation → reproduce → root cause → fix
→ regression test → realistic fixture
→ independent validation → release
```

The resulting knowledge must be preserved as regression coverage or as
documented principles here — so the same class of issue cannot silently
recur. (Reference implementation: the external-feedback regression fixture
and its unit/semantic tests.)

## Principle 10: Respect Boundaries

Ṛta must clearly distinguish:

- what it knows
- what it resolved
- what it supports
- what it cannot validate
- what requires additional design context

Never overclaim:

- Coverage ≠ correctness
- Coverage ≠ completeness
- READY ≠ signoff

Do not claim STA equivalence or signoff correctness unless explicitly
supported by a separate validated capability.

## Principle 11: Read → Understand → Analyze → Act → Verify → Review

Future engineering work should generally follow this order:

| Step | Meaning |
|------|---------|
| READ | Understand the existing architecture and relevant implementation |
| UNDERSTAND | Identify existing patterns, utilities, tests, contracts, constraints |
| ANALYZE | Determine what actually needs to change |
| ACT | Make the smallest justified change |
| VERIFY | Run focused tests, then the broader regression suite |
| REVIEW | Check architecture fit, determinism, documentation, trust boundary, unintended changes |

---

## Source vs Ṛta Policy

These principles were **inspired by external engineering material**. The
source is inspiration, not authority. Future agents must evaluate whether a
new idea actually applies to Ṛta before implementing anything. Do **not**
automatically implement every future video, article, tool, or engineering
opinion.

Workflow for future external findings:

```
external material → applicability analysis
→ project-specific interpretation → decision
→ implementation only if justified
```

## Instruction to Future Agents

Before implementing a significant Ṛta change:

1. Read this document.
2. Inspect the relevant existing architecture.
3. Identify reusable components.
4. State the intended change and affected surfaces.
5. Avoid duplicate logic.
6. Preserve deterministic behavior.
7. Add regression coverage.
8. Verify the trust boundary.
9. Review for unintended files/changes.

Use proportional engineering judgment — none of this turns trivial changes
into bureaucracy.

---

*This document records engineering principles only. It changes no
implementation, no analyzer behavior, no SDC semantics, and no frozen
product behavior. Authority remains with the Functional Baseline and the
trust disclosures shipped in the product; standing boundaries are:
coverage ≠ correctness, coverage ≠ completeness, READY ≠ signoff.*
