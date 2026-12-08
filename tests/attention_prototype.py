"""
Engineering Attention Prioritization — MINIMAL PROTOTYPE (test-only).

NOT product code. Proves or disproves whether a deterministic join of
EXISTING artifacts yields explainable per-finding attention reasons that
materially improve triage over severity alone.

Derivation rules (each tag emitted only when its underlying evidence exists):

  blocker_tier            code ∈ BLOCKER_RULES               (readiness maps)
  gate_blocking           verdict BLOCKED AND blocker tier    (gate evidence)
  new_since_baseline      diff classification NEW             (baseline diff)
  changed_since_baseline  diff classification CHANGED         (baseline diff)
  provable_conflict       interaction DEFINITE_CONFLICT        (interactions)
  broad_scope             context affected_scope == ALL_ARCS   (context)
  requires_design_context context state NOT_SUPPORTED          (context)
  context_ambiguous       context state AMBIGUOUS              (context)

Axis separation is preserved by construction:
  - severity is never read
  - missing context produces NO tag (never a demotion)
  - duplicate findings each carry identical tags; count never escalates

If this prototype ships later, it moves to rta/engine and gains an additive
schema field. Until then it stays internal/test-only by design.
"""

from constraint_readiness import BLOCKER_RULES

_DEFINITE_CONFLICT = "DEFINITE_CONFLICT"


def _ctx_state(context, key):
    """True when the finding's context carries an explicit state value."""
    if not context:
        return False
    return any(v == key for v in context.values())


def attention_reasons(result, interactions=None, baseline_diff=None,
                      gate_blocked=None):
    """Derive {(code, line): [reason tags]} for a CheckResult.

    result          : checker.CheckResult
    interactions    : InteractionAnalysis (optional) — its .findings list
    baseline_diff   : dict from readiness_diff.diff_snapshots() (optional);
                      uses its findings 'new'/'changed' classification
    gate_blocked    : bool|None — True only when an actual gate evaluation
                      reported BLOCKED (never inferred from severity)
    """
    # Interaction evidence: DEFINITE_CONFLICT lines (provable without STA).
    conflict_lines = set()
    if interactions is not None:
        for f in getattr(interactions, "findings", []):
            if f.get("category") == _DEFINITE_CONFLICT:
                conflict_lines.add(f.get("line", 0))

    # Baseline evidence: NEW / CHANGED classifications keyed by (code, line).
    new_keys, changed_keys = set(), set()
    if baseline_diff:
        fd = baseline_diff.get("findings", {}) or {}
        for f in fd.get("new", []) or []:
            new_keys.add((f.get("code", ""), f.get("line", 0)))
        for ch in fd.get("changed", []) or []:
            after = ch.get("after", ch)  # entries are {"before":…,"after":…}
            changed_keys.add((after.get("code", ""), after.get("line", 0)))

    out = {}
    for it in result.issues:
        tags = []
        # Rule-tier membership (independent of severity BY DESIGN).
        if it.code in BLOCKER_RULES:
            tags.append("blocker_tier")
            # Gate evidence attaches only to blocker-tier findings and only
            # when an actual gate evaluation reported BLOCKED.
            if gate_blocked:
                tags.append("gate_blocking")
        if (it.code, it.line) in new_keys:
            tags.append("new_since_baseline")
        if (it.code, it.line) in changed_keys:
            tags.append("changed_since_baseline")
        if it.line in conflict_lines:
            tags.append("provable_conflict")
        ctx = getattr(it, "context", None) or {}
        if ctx.get("affected_scope") == "ALL_ARCS":
            tags.append("broad_scope")
        if _ctx_state(ctx, "NOT_SUPPORTED"):
            tags.append("requires_design_context")
        if _ctx_state(ctx, "AMBIGUOUS"):
            tags.append("context_ambiguous")
        out[(it.code, it.line)] = tags
    return out


def attention_first_ordering(result, reasons):
    """Deterministic demo ordering: attention-tagged findings first.

    Returns [(code, line, tagged)] — used ONLY in tests to demonstrate
    where severity-only ordering would be misleading. Deliberately never
    reads finding severity: the reason layer must stand on its own.
    Not a proposed product ordering.
    """
    items = [(it.code, it.line, bool(reasons.get((it.code, it.line))))
             for it in result.issues]
    return sorted(items, key=lambda t: (not t[2],))
