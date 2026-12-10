"""
Prototype acceptance tests — Engineering Attention Prioritization.

Proves (or disproves) that a deterministic join of EXISTING artifacts yields
explainable attention reasons that materially improve triage over severity
alone. The prototype lives in tests/attention_prototype.py and touches no
product code: no schema changes, no CLI/UI/report changes, no new rules.

Acceptance bar (from the investigation): demonstrate at least ONE realistic
case where severity-only ordering is misleading, where the reason tags
provide a materially better explanation.
"""

import inspect
from pathlib import Path

from checker import check_sdc
from constraint_interactions import analyze_interactions
from readiness_diff import build_snapshot, diff_snapshots

from tests import attention_prototype
from tests.attention_prototype import attention_reasons


def _reasons(result_or_text, **kw):
    result = (result_or_text if hasattr(result_or_text, "issues")
              else check_sdc(result_or_text))
    return attention_reasons(result, **kw)


def _one(result, code):
    hits = [i for i in result.issues if i.code == code]
    assert len(hits) == 1
    return hits[0]


# ── Tag derivation from real artifacts ───────────────────────────────────────

class TestTagDerivation:

    def test_blocker_tier_independent_of_severity(self):
        """A warning-severity provable contradiction IS blocker-tier."""
        text = ("create_clock -name A -period 5 [get_ports a]\n"
                "set_max_delay 1.0 -from [get_cells x] -to [get_cells y]\n"
                "set_min_delay 9.0 -from [get_cells x] -to [get_cells y]\n")
        r = check_sdc(text)
        i = _one(r, "SDC-069")
        assert i.sev == "warning"                      # low severity...
        tags = _reasons(r, interactions=analyze_interactions(text))[
            ("SDC-069", i.line)]
        assert "blocker_tier" in tags                  # ...blocker tier anyway
        assert "provable_conflict" in tags             # ...provable without STA

    def test_gate_blocking_only_with_gate_evidence(self):
        # No create_clock -> SDC-001 (missing clock) fires, blocker-tier.
        r = check_sdc("set_input_delay 1.0 [get_ports d]\n")
        line = _one(r, "SDC-001").line
        # No gate evidence passed -> no tag, even though blocker-tier.
        assert "gate_blocking" not in _reasons(r)[("SDC-001", line)]
        # Actual gate evaluation reporting BLOCKED -> tag appears.
        tags = _reasons(r, gate_blocked=True)[("SDC-001", line)]
        assert tags == ["blocker_tier", "gate_blocking"]

    def test_broad_scope_tag_from_context(self):
        text = ("create_clock -name A -period 5 [get_ports a]\n"
                "set_disable_timing [get_cells u_core]\n")
        i = _one(check_sdc(text), "SDC-036")
        assert _reasons(check_sdc(text))[("SDC-036", i.line)] == ["broad_scope"]

    def test_routine_hygiene_gets_no_tags(self):
        """SDC-150 stays routine — correctly NOT elevated by the prototype."""
        text = ("create_clock -name A -period 5 [get_ports a]\n"
                "set_case_analysis 0 [get_ports tm]\n")
        i = _one(check_sdc(text), "SDC-150")
        assert _reasons(check_sdc(text))[("SDC-150", i.line)] == []

    def test_no_invented_tags(self):
        """Only readiness-map evidence appears; nothing invented.
        (SDC-002 duplicate-clock IS blocker-tier per BLOCKER_RULES.)"""
        text = "create_clock -name dupe -period 5 [get_ports a]\n" \
               "create_clock -name dupe -period 10 [get_ports b]\n"
        i = _one(check_sdc(text), "SDC-002")
        assert _reasons(check_sdc(text))[("SDC-002", i.line)] == ["blocker_tier"]


# ── Baseline-joined tags ──────────────────────────────────────────────────────

class TestBaselineJoinedTags:

    def test_new_since_baseline_recognized(self):
        base_text = "create_clock -name A -period 5 [get_ports a]\n"
        cur_text = base_text + \
            "set_input_delay 20.0 -clock A [get_ports DATA_IN]\n"
        base_snap = build_snapshot(check_sdc(base_text))
        cur_result = check_sdc(cur_text)
        diff = diff_snapshots(base_snap, build_snapshot(cur_result))
        i = _one(cur_result, "SDC-008")
        tags = _reasons(cur_result, baseline_diff=diff)[("SDC-008", i.line)]
        assert "new_since_baseline" in tags
        assert "blocker_tier" in tags

    def test_unchanged_findings_get_no_baseline_tag(self):
        text = "create_clock -name A -period 5 [get_ports a]\n"
        snap = build_snapshot(check_sdc(text))
        r = check_sdc(text)
        diff = diff_snapshots(snap, build_snapshot(r))
        reasons = _reasons(r, baseline_diff=diff)
        assert all("new_since_baseline" not in t for t in reasons.values())
        assert all("changed_since_baseline" not in t for t in reasons.values())


# ── Axis separation ───────────────────────────────────────────────────────────

class TestAxisSeparation:

    def test_missing_context_is_never_a_demotion(self):
        """NOT_AVAILABLE context produces NO tag — silence, not low priority.
        Missing context is never converted into a negative signal."""
        text = ("create_clock -name A -period 5 [get_ports a]\n"
                "set_disable_timing [get_cells u_core]\n")
        i = _one(check_sdc(text), "SDC-036")
        assert i.context["object_resolved"] == "NOT_AVAILABLE"
        tags = _reasons(check_sdc(text))[("SDC-036", i.line)]
        assert "requires_design_context" not in tags
        assert "context_ambiguous" not in tags

    def test_fallback_delay_discloses_but_does_not_punish(self):
        """Unresolvable -clock reference falls back to the tightest clock;
        the context discloses it, and the prototype adds NO speculative tag
        (requires_design_context currently has no producer for this shape)."""
        text = ("create_clock -name A -period 5 [get_ports a]\n"
                "set_input_delay 20.0 -clock [get_clocks *] "
                "[get_ports din]\n")
        i = _one(check_sdc(text), "SDC-008")
        assert i.context["clock_resolved"] == "NOT_AVAILABLE"
        assert i.context["compared_against_clock"] == "A"
        tags = _reasons(check_sdc(text))[("SDC-008", i.line)]
        assert "requires_design_context" not in tags   # no invented signal

    def test_ambiguous_endpoints_tagged(self):
        text = ("create_clock -name A -period 10 [get_ports a]\n"
                "create_clock -name B -period 12 [get_ports b]\n"
                "set_multicycle_path 2 -setup "
                "-from [get_clocks *] -to [get_clocks B]\n")
        i = _one(check_sdc(text), "SDC-021")
        assert i.context["endpoint_state"] == "AMBIGUOUS"
        tags = _reasons(check_sdc(text))[("SDC-021", i.line)]
        assert "context_ambiguous" in tags

    def test_duplicates_do_not_escalate(self):
        """Identical duplicate findings carry identical tags; count never
        escalates priority."""
        line_cmd = "set_input_delay 20.0 -clock PLL0 [get_ports DATA_IN]\n"
        text = ("create_clock -name PLL0 -period 0.8333 [get_ports p]\n"
                + line_cmd + line_cmd)
        r = check_sdc(text)
        dupes = [i for i in r.errors if i.code == "SDC-008"]
        assert len(dupes) >= 1
        reasons = _reasons(r)
        per = [tuple(reasons.get((i.code, i.line), [])) for i in dupes]
        assert len(set(per)) == 1
        assert all(t == ("blocker_tier",) for t in per)


# ── ACCEPTANCE: severity-only ordering is misleading somewhere ────────────────

class TestAcceptanceSeverityAloneInsufficient:

    def test_warning_blocker_vs_warning_hygiene(self):
        """THE acceptance case.

        Severity-only ordering treats SDC-069 (a PROVABLE max<min
        contradiction, blocker-tier) identically to SDC-150 (routine
        documentation hygiene). Both are warnings. The deterministic reason
        layer separates them with explainable evidence.
        """
        text = ("create_clock -name A -period 5 [get_ports a]\n"
                # provable contradiction: max < min on identical endpoints
                "set_max_delay 1.0 -from [get_cells x] -to [get_cells y]\n"
                "set_min_delay 9.0 -from [get_cells x] -to [get_cells y]\n"
                # routine hygiene: undocumented case analysis
                "set_case_analysis 0 [get_ports tm]\n")
        r = check_sdc(text)

        s069 = _one(r, "SDC-069")
        s150 = _one(r, "SDC-150")

        # Severity alone: identical → ordering is arbitrary/misleading.
        assert s069.sev == s150.sev == "warning"

        reasons = _reasons(
            r, interactions=analyze_interactions(text))
        assert "blocker_tier" in reasons[("SDC-069", s069.line)]
        assert "provable_conflict" in reasons[("SDC-069", s069.line)]
        assert reasons[("SDC-150", s150.line)] == []      # routine hygiene

        # Attention-first demo ordering separates them with evidence;
        # severity-only cannot.
        ordered = attention_prototype.attention_first_ordering(r, reasons)
        tagged = [t for t in ordered if t[2]]
        untagged = [t for t in ordered if not t[2]]
        assert tagged, "at least one finding must carry reasons"
        # The provable contradiction carries its explainable evidence...
        assert any(t[0] == "SDC-069" for t in tagged)
        assert reasons[("SDC-069", s069.line)].count("provable_conflict") == 1
        # ...every attention-tagged finding (incl. the provable contradiction)
        # outranks ALL untagged findings — including routine-hygiene SDC-150
        # and review-tier warnings — which severity-only presentation had
        # interleaved on equal footing.
        codes_tagged = {t[0] for t in tagged}
        assert "SDC-150" not in codes_tagged
        assert ordered[:len(tagged)] == tagged


# ── Compatibility & determinism ──────────────────────────────────────────────

class TestCompatibilityAndDeterminism:

    def test_existing_messages_and_fields_unchanged(self):
        from api_server import serialize_issues
        fixture = Path(__file__).resolve().parent.parent / \
            "samples" / "external_feedback_regression.sdc"
        r = check_sdc(fixture.read_text(encoding="utf-8"))
        s = serialize_issues(r.issues)
        # No schema change: keys are exactly the released v1.5.11 set.
        expected = {"sev", "code", "msg", "line", "line2", "identity",
                    "context"}
        assert all(set(x.keys()) == expected for x in s)

    def test_deterministic_reasons(self):
        text = ("create_clock -name A -period 5 [get_ports a]\n"
                "set_input_delay 20.0 -clock A [get_ports d]\n"
                "set_disable_timing [get_cells u_core]\n")
        fp1 = repr(sorted(_reasons(check_sdc(text)).items()))
        fp2 = repr(sorted(_reasons(check_sdc(text)).items()))
        assert fp1 == fp2

    def test_severity_is_never_read_by_the_prototype(self):
        """The derivation must not consult finding severity — axis separation
        by construction."""
        src = inspect.getsource(attention_prototype.attention_reasons)
        assert ".sev" not in src
