"""Hierarchical SoC I/O-budget, RTL, CDC, STA, and governance check catalog.

Defines all 35 numbered IOB engine rules and 21 named IOB diagnostic codes
(56 total IOB checks) emitted across ``rta/engine/budget/*.py``. Kept distinct
from the 118 block/diff rules in ``RULES`` while providing one unified
source of truth for ``total_checks`` (174), CLI summaries, generated reference
documentation, and business-site data assets.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from rta.engine.rules.rule_model import Rule

IOB_ENGINE_RULES: Dict[str, Rule] = {}
IOB_DIAGNOSTIC_CODES: Dict[str, Rule] = {}


def _e(
    code: str,
    severity: str,
    name: str,
    desc: str,
    why: str,
    fix: str,
    module: str,
    ver: str = "2.0.0",
) -> None:
    IOB_ENGINE_RULES[code] = Rule(code, severity, name, desc, why, fix, "", module, ver)


def _d(
    code: str,
    severity: str,
    name: str,
    desc: str,
    why: str,
    fix: str,
    module: str,
    ver: str = "2.0.0",
) -> None:
    IOB_DIAGNOSTIC_CODES[code] = Rule(code, severity, name, desc, why, fix, "", module, ver)


# ── Core Budget Closure & Scenario Matrix (IOB-001..007) ─────────────────────

_e(
    "IOB-001",
    "error",
    "Missing Driver Output Delay",
    "Driver block SDC is missing a matching set_output_delay on the interface port and clock for this scenario.",
    "Without an output delay constraint on the driving block, synthesis and STA cannot enforce the block boundary budget.",
    "Add matching set_output_delay in the driver block SDC or run 'rta budget --generate-sdcs'.",
    "io_budget",
)
_e(
    "IOB-002",
    "error",
    "Missing Receiver Input Delay",
    "Receiver block SDC is missing a matching set_input_delay on the interface port and clock for this scenario.",
    "Without an input delay constraint on the receiving block, downstream logic escapes boundary timing checks.",
    "Add matching set_input_delay in the receiver block SDC or run 'rta budget --generate-sdcs'.",
    "io_budget",
)
_e(
    "IOB-003",
    "error",
    "Driver SDC Delay Drift",
    "Driver block SDC set_output_delay value differs from the approved I/O-budget contract.",
    "Silent drift between the SoC budget contract and block SDC causes over- or under-constrained synthesis.",
    "Align the driver block SDC set_output_delay value with the manifest contract (or propose a governed revision).",
    "io_budget",
)
_e(
    "IOB-004",
    "error",
    "Receiver SDC Delay Drift",
    "Receiver block SDC set_input_delay value differs from the approved I/O-budget contract.",
    "Block-level input delay drift invalidates the top-level interface timing partition.",
    "Align the receiver block SDC set_input_delay value with the manifest contract (or propose a governed revision).",
    "io_budget",
)
_e(
    "IOB-005",
    "error",
    "Setup Budget Overrun",
    "Driver output delay + interconnect + receiver input delay + setup margin exceeds the clock period.",
    "Negative setup margin guarantees the combined interface path cannot close timing at the target frequency.",
    "Rebalance driver/receiver budgets, reduce interconnect assumption, or revise the scenario contract with STA feedback.",
    "io_budget",
)
_e(
    "IOB-006",
    "error",
    "Hold Budget Violation",
    "Driver delay + interconnect + receiver delay is below the configured minimum hold margin.",
    "Insufficient minimum path delay across the boundary risks hold failures in fast-corner MMMC analysis.",
    "Increase minimum boundary delay values or adjust hold margin requirements in fast-corner scenarios.",
    "io_budget",
)
_e(
    "IOB-007",
    "error",
    "Missing Required MMMC Scenario",
    "An interface is missing one or more required mode/corner scenarios (e.g. standard 4-corner MMMC matrix).",
    "Incomplete scenario coverage leaves setup or hold corners unchecked at block boundaries.",
    "Define all required scenarios (functional_ss_slow, functional_ff_fast, scan_ss_slow, scan_ff_fast) on each interface.",
    "io_budget",
)

# ── Netlist & Cross-Block Connectivity (IOB-NET-001..006) ────────────────────

_e(
    "IOB-NET-001",
    "error",
    "Unresolved Budget Block",
    "Driver or receiver block in the budget manifest does not resolve to the top module or an instance path in the netlist/RTL.",
    "Constraints targeting non-existent instances or blocks silently fail to guard real design boundaries.",
    "Correct the driver_block / receiver_block name or instance_map entry to match the elaborated RTL hierarchy.",
    "netlist_validation",
)
_e(
    "IOB-NET-002",
    "error",
    "Unresolved Top-Level Port",
    "Top-level port or wildcard/bus pattern on a block-to-pad interface does not match any port on the top module.",
    "Missing top-level ports leave pad I/O constraints disconnected from actual chip pins.",
    "Verify the top-level port name and bit slice against the top module declaration.",
    "netlist_validation",
)
_e(
    "IOB-NET-003",
    "error",
    "Unresolved Sub-Block Port or Bus Slice",
    "Driver or receiver sub-block port, pin, wildcard, or bit slice does not exist or exceeds the declared bus range.",
    "Out-of-range indices or renamed sub-block pins cause SDC constraints to apply to zero timing objects.",
    "Update the manifest port name or bus range to match the sub-block module ports in the netlist/RTL.",
    "netlist_validation",
)
_e(
    "IOB-NET-004",
    "error",
    "Incompatible Port Direction",
    "Driver endpoint resolves to an input-only port/pin or receiver endpoint resolves to an output-only port/pin.",
    "Inverted signal directions indicate misconfigured endpoints or swapped driver/receiver assignments.",
    "Verify driver endpoints are output/inout and receiver endpoints are input/inout (or swap driver/receiver blocks).",
    "netlist_validation",
)
_e(
    "IOB-NET-005",
    "error",
    "Cross-Block Connectivity Mismatch",
    "Resolved driver and receiver pins share no structural net connection in the elaborated RTL or netlist.",
    "Budgeting two disconnected pins hides wiring errors and creates misleading I/O closure status.",
    "Verify RTL port wiring or update driver/receiver interface signal mappings to connected pins.",
    "netlist_validation",
)
_e(
    "IOB-NET-006",
    "error",
    "Floating or Unconnected Endpoint Pin",
    "Driver or receiver endpoint resolves on the hierarchy, but its pin/port is floating or unconnected to any net.",
    "Floating boundary pins indicate stubbed or dead signals that cannot propagate real timing paths.",
    "Connect the endpoint pin in the netlist/RTL or remove/waive the unused boundary interface.",
    "netlist_validation",
)

# ── Modeled Manifest vs Real RTL Comparison (IOB-CMP-001..007) ───────────────

_e(
    "IOB-CMP-001",
    "error",
    "Top Module Mismatch",
    "Modeled netlist manifest top_module disagrees with the real elaborated RTL top module.",
    "Validating budgets against the wrong top module invalidates all structural connectivity checks.",
    "Update top_module in the modeled manifest (or regenerate it from real RTL).",
    "netlist_validation",
)
_e(
    "IOB-CMP-002",
    "error",
    "Module Name Mismatch",
    "Instance or module definition name in the modeled manifest disagrees with real elaborated RTL.",
    "Module renames or swapped submodules cause port checks to validate stale interfaces.",
    "Sync the modeled manifest module names with the current RTL hierarchy.",
    "netlist_validation",
)
_e(
    "IOB-CMP-003",
    "error",
    "Missing Instance Path in Real RTL",
    "An instance path declared in the modeled manifest does not exist in real elaborated RTL.",
    "Stale hierarchy paths mask missing or refactored blocks.",
    "Regenerate or update instance_map and instances in the modeled manifest from real RTL.",
    "netlist_validation",
)
_e(
    "IOB-CMP-004",
    "error",
    "Missing Port or Pin in Real RTL",
    "A port or pin listed in the modeled manifest is absent from the corresponding real RTL module.",
    "Budget checks against deleted or renamed RTL ports give false confidence.",
    "Remove stale ports/pins from the modeled manifest or update to the current RTL port names.",
    "netlist_validation",
)
_e(
    "IOB-CMP-005",
    "error",
    "Port Direction Disagreement",
    "A port direction in the modeled manifest disagrees with the real RTL declaration.",
    "Wrong port directions invert driver/receiver assumptions during structural checking.",
    "Correct the port direction in the modeled manifest to match real RTL.",
    "netlist_validation",
)
_e(
    "IOB-CMP-006",
    "warning",
    "Bus Width or Range Mismatch",
    "A port MSB/LSB bus range in the modeled manifest disagrees with the real RTL declaration.",
    "Bus range drift causes partial bus constraints or out-of-bounds bit slice checks.",
    "Align the modeled port bus range [msb:lsb] with real RTL.",
    "netlist_validation",
)
_e(
    "IOB-CMP-007",
    "error",
    "Connectivity Verdict Disagreement",
    "Interface connectivity or endpoint mapping differs between the modeled manifest and real RTL.",
    "Modeled connectivity that disagrees with RTL hides real integration breaks.",
    "Prefer real-RTL validation (--rtl-fileset) and refresh the modeled manifest.",
    "netlist_validation",
)

# ── Type-Aware Clock-Domain & CDC Validation (IOB-CDC-001..006) ──────────────

_e(
    "IOB-CDC-001",
    "error",
    "Clock Relationship Conflict or Undefined Clock",
    "Cross-clock interface references an undefined clock or declares a clock relationship conflicting with SDC clock definitions.",
    "Misclassified synchronous vs asynchronous clocks break CDC hygiene and timing assumptions.",
    "Define all referenced clocks cleanly and align clock_relationship with actual clock sources.",
    "cdc_validation",
)
_e(
    "IOB-CDC-002",
    "error",
    "Missing Clock Group Exclusion",
    "Asynchronous or exclusive clock domains lack required set_clock_groups exclusions across block SDCs.",
    "Without clock-group exclusions, STA attempts false deterministic setup/hold checks across async domains.",
    "Declare clock_groups in the budget manifest and corresponding set_clock_groups exclusions in block SDCs.",
    "cdc_validation",
)
_e(
    "IOB-CDC-003",
    "error",
    "Type-Aware CDC Crossing Protection Gap",
    "Asynchronous cross-clock interface lacks explicit crossing_type or fails its type-specific protocol/metadata requirements.",
    "Unprotected control/data crossings risk metastability and multi-bit skew corruption; missing quasi_static/custom rationale hides assumptions.",
    "Specify crossing_type and satisfy its contract (e.g. 2FF/handshake for control, FIFO/Gray/valid-ready for data, stability_assumption for quasi_static, owner+rationale for custom).",
    "cdc_validation",
)
_e(
    "IOB-CDC-004",
    "error",
    "Reset Synchronization or Exception Gap",
    "Async reset crossing lacks a reset synchronizer declaration, deassertion sequencing, or matching SDC reset exception.",
    "Unsynchronized async reset deassertion causes recovery/removal metastability.",
    "Declare reset synchronizer stages, deassertion sequencing, and matching SDC exceptions.",
    "cdc_validation",
)
_e(
    "IOB-CDC-005",
    "error",
    "Scan-Mode Clocking or Isolation Gap",
    "Scan scenario/interface lacks scan isolation, set_case_analysis, or scan-clock exclusions.",
    "Blended functional/scan clocks distort both functional and shift/capture timing checks.",
    "Specify scan isolation, scan clocks, and scan-mode case_analysis constraints.",
    "cdc_validation",
)
_e(
    "IOB-CDC-006",
    "error",
    "Cross-Domain Budget Consistency Error",
    "Driver/receiver clock period or boundary delay assumption is inconsistent across a synchronous/related clock crossing.",
    "Mismatched cross-domain periods corrupt budget closure math.",
    "Align cross-domain period_ns and launch/capture clock parameters across driver and receiver contracts.",
    "cdc_validation",
)

# ── Real-RTL Elaboration (IOB-RTL-001..002) ──────────────────────────────────

_e(
    "IOB-RTL-001",
    "error",
    "Missing RTL Source File",
    "A SystemVerilog/Verilog source file listed in the RTL fileset manifest could not be found.",
    "Incomplete RTL sources prevent structural elaboration of the SoC boundary.",
    "Verify the paths in rtl_files / fileset manifest relative to rtl_root or repo root.",
    "rtl_netlist",
)
_e(
    "IOB-RTL-002",
    "error",
    "Unknown RTL Top Module",
    "The configured top_module was not found in the elaborated SystemVerilog RTL fileset.",
    "Cannot resolve hierarchy or cross-block wiring without the top module definition.",
    "Set top_module to an existing module defined in the RTL fileset.",
    "rtl_netlist",
)

# ── Tamper-Evident Budget Governance & Signing (IOB-GOV-001..007) ────────────

_e(
    "IOB-GOV-001",
    "error",
    "Content Hash Mismatch or Missing Hash",
    "Recorded SHA-256 content_hash is missing or does not match the recomputed canonical budget hash.",
    "Indicates an unauthorized or unrecorded manual edit to a governed budget manifest.",
    "Do not hand-edit governed budgets; submit changes via 'rta budget update-from-sta' and 'rta budget approve'.",
    "governance",
)
_e(
    "IOB-GOV-002",
    "error",
    "Revision History Chain Tampered or Broken",
    "Revision numbers are non-monotonic, entry_hash fails verification, or previous_content_hash chain link is broken.",
    "Broken hash chaining breaks the immutable audit trail of budget revisions.",
    "Restore the unmodified revision_history from Git and generate new revisions via governed approval commands.",
    "governance",
)
_e(
    "IOB-GOV-003",
    "error",
    "Approval Record Mismatch or Missing",
    "An approvals[] entry is malformed, missing hashes, or does not match the current budget content_hash or revision_history.",
    "Mismatched approvals fail to prove that the current budget state was actually reviewed.",
    "Re-run STA proposal and explicitly approve the current revision with '--confirm'.",
    "governance",
)
_e(
    "IOB-GOV-004",
    "error",
    "Required Approvers Not Satisfied",
    "Approval on the current revision was not granted by an authorized identity in required_approvers[].",
    "Enforces dual-control / STA owner signoff boundaries on governed interfaces.",
    "Obtain approval from one of the manifest's listed required_approvers.",
    "governance",
)
_e(
    "IOB-GOV-005",
    "error",
    "Approval Status Inconsistent or Unapproved",
    "Manifest approval_status is not 'approved' under --require-approvals or approved_by disagrees with approvals[].",
    "Prevents unapproved draft/proposed/rejected manifests from passing CI governance checks.",
    "Complete the approval workflow via 'rta budget approve --confirm' before merging.",
    "governance",
)
_e(
    "IOB-GOV-006",
    "error",
    "Unapproved Git Diff vs Base Ref",
    "Governed budget fields changed relative to --base-ref without advancing revision, history, content_hash, and matching approval.",
    "Blocks sneaky PR edits to governed budget values that bypass review.",
    "Approve the budget revision with an updated revision_history and approvals[] entry before opening/merging the PR.",
    "governance",
)
_e(
    "IOB-GOV-007",
    "error",
    "Missing Governed Budget Owner",
    "Manifest lacks an assigned 'owner' identifier when --fail-on-missing-owner is enforced.",
    "Every governed SoC interface budget requires an accountable owner.",
    "Assign ownership via 'rta budget owner set --manifest <file> --owner <user>'.",
    "governance",
)

# ── Named IOB Diagnostic / CLI / Adapter Codes (21 codes) ────────────────────

_d(
    "IOB-BASELINE",
    "error",
    "Invalid or Missing Budget Baseline",
    "Budget baseline JSON could not be read, parsed, or validated against expected schema.",
    "Baseline comparisons for CI regression gates require a valid saved snapshot.",
    "Regenerate the baseline JSON using 'rta budget --save-baseline <file>'.",
    "io_budget",
)
_d(
    "IOB-FILE-MISSING",
    "error",
    "Budget Input File Missing",
    "Referenced budget manifest, proposal, or governance artifact file could not be read from disk.",
    "Missing inputs halt deterministic verification cleanly with exit code 2.",
    "Verify the file path passed via --manifest, --proposal, or positional argument.",
    "io_budget",
)
_d(
    "IOB-SCHEMA",
    "error",
    "Budget Manifest Schema Error",
    "Budget manifest JSON/YAML failed UTF-8 decoding or structural schema validation.",
    "Malformed or incomplete manifest fields cannot be safely checked.",
    "Fix the reported JSON/YAML key or type in the budget manifest.",
    "io_budget",
)
_d(
    "IOB-SDC-MISSING",
    "error",
    "Referenced Block SDC Missing",
    "A block or per-scenario .sdc file declared in the manifest's blocks mapping does not exist.",
    "Missing block SDCs prevent budget-vs-SDC drift checks from running on that block.",
    "Verify the block SDC path or synthesize templates via 'rta budget --generate-sdcs'.",
    "io_budget",
)
_d(
    "IOB-GOV-APPROVER",
    "error",
    "Unauthorized or Missing Approver",
    "Approval action lacked a required --approver identity or specified an approver not in required_approvers.",
    "Prevents unauthorized identities from stamping budget revisions.",
    "Specify --approver matching an authorized entry in required_approvers.",
    "sta_feedback",
)
_d(
    "IOB-GOV-DOUBLE-APPROVAL",
    "error",
    "Duplicate Proposal Approval Blocked",
    "Attempted to approve a budget revision proposal whose approval_status is already 'approved'.",
    "Re-applying an already-consumed proposal could silently clobber newer budget state.",
    "Generate a fresh proposal if further changes are needed.",
    "sta_feedback",
)
_d(
    "IOB-GOV-KEY",
    "error",
    "Governance Signing Key Error",
    "Ed25519 private/public key or governance_keys.json configuration is invalid, untrusted, or missing.",
    "Invalid key material prevents cryptographic approval signing or verification.",
    "Verify the key format/file or regenerate a keypair via 'rta budget keygen'.",
    "governance",
)
_d(
    "IOB-GOV-SCHEMA",
    "error",
    "Governance Metadata Schema Error",
    "Governance fields (owner, required_approvers, approvals, revision_history) have invalid types or structure.",
    "Corrupt governance metadata makes audit trail verification ambiguous.",
    "Repair the flagged governance metadata field types in the manifest.",
    "governance",
)
_d(
    "IOB-GOV-SIG",
    "error",
    "Invalid or Missing Ed25519 Signature",
    "Approval Ed25519 signature verification failed, payload was tampered, or signature is missing under --require-signatures.",
    "Cryptographic signature failure proves either payload tampering or an unauthenticated approval.",
    "Re-approve with a valid authorized Ed25519 signing key registered in .rta/governance_keys.json.",
    "governance",
)
_d(
    "IOB-GOV-STALE",
    "error",
    "Stale STA Proposal Rejected",
    "Target budget manifest content_hash changed after the STA proposal was generated.",
    "Applying a stale proposal would overwrite intervening budget revisions.",
    "Regenerate the proposal against the current manifest with 'rta budget update-from-sta'.",
    "sta_feedback",
)
_d(
    "IOB-GOV-TAMPER",
    "error",
    "Tampered STA Proposal Rejected",
    "Proposal JSON is missing proposal_hash or failed recomputed hash verification.",
    "Indicates manual editing or corruption of a pending proposal artifact.",
    "Discard the tampered file and generate a fresh proposal.",
    "sta_feedback",
)
_d(
    "IOB-STA-FILE",
    "error",
    "STA Report File Error",
    "Specified PrimeTime, Tempus, or OpenSTA report file could not be read or matched no path data.",
    "Missing or unreadable STA reports prevent accurate feedback import.",
    "Check the --sta-report / --feedback path and file permissions.",
    "sta_adapters",
)
_d(
    "IOB-STA-FORMAT",
    "error",
    "Unrecognized STA Report Format",
    "STA report format could not be auto-detected or lacked expected report_timing path structure.",
    "Unsupported or truncated report formats cannot be reliably mapped to I/O budgets.",
    "Pass --sta-tool explicitly or regenerate the full timing report using standard report_timing.",
    "sta_adapters",
)
_d(
    "IOB-STA-MAP",
    "warning",
    "Unmapped STA Timing Path",
    "A parsed STA timing path could not be uniquely mapped to any budget interface, scenario, or port.",
    "Silently ignoring unmapped paths can mask boundary violations.",
    "Verify port/block/scenario naming or supply --interface / --mode / --corner disambiguation.",
    "sta_adapters",
)
_d(
    "IOB-STA-PARSE",
    "error",
    "STA Timing Report Parse Error",
    "Expected arrival, required time, slack, clock, or endpoint fields could not be parsed cleanly from the STA report.",
    "Partial or ambiguous parses risk feeding wrong slack numbers into budget revisions.",
    "Inspect the flagged report file and line number for truncated or customized report_timing formatting.",
    "sta_adapters",
)
_d(
    "IOB-STA-SCHEMA",
    "error",
    "STA Feedback JSON Schema Error",
    "Structured sta_feedback JSON file failed schema validation (missing required fields or invalid values).",
    "Invalid feedback JSON prevents safe closed-loop budget updates.",
    "Fix the invalid field or regenerate sta_feedback.json using 'rta budget import-sta'.",
    "sta_feedback",
)
_d(
    "IOB-STA-STRICT",
    "error",
    "Strict STA Import Failure",
    "One or more unmapped STA paths or parse warnings occurred while running 'rta budget import-sta --strict'.",
    "Strict mode ensures CI never silently drops ambiguous STA paths during closed-loop updates.",
    "Resolve every unmapped path/warning shown with file/line/tool/port context before re-running --strict.",
    "sta_adapters",
)
_d(
    "IOB-STA-TOOL",
    "error",
    "STA Tool Mismatch or Unsupported Selector",
    "Requested --sta-tool conflicts with detected report content or is unsupported.",
    "Parsing a report with the wrong vendor adapter produces inaccurate field extraction.",
    "Select matching --sta-tool {auto,primetime,tempus,opensta,json}.",
    "sta_adapters",
)
_d(
    "IOB-XCHK-TOOL",
    "error",
    "Unsupported External RTL Cross-Check Tool",
    "Requested external cross-check tool is not one of auto, surelog, or verilator.",
    "Only Surelog and Verilator frontends are supported for optional external RTL elaboration comparison.",
    "Pass --tool auto, --tool surelog, or --tool verilator.",
    "rtl_crosscheck",
)
_d(
    "IOB-XCHK-UNAVAIL",
    "warning",
    "External RTL Tool Unavailable",
    "Optional external SystemVerilog frontend (surelog or verilator) was not found on PATH or --tool-bin.",
    "Cross-checking degrades cleanly while internal RTL elaboration continues normally.",
    "Install Surelog or Verilator (or pass --tool-bin) to run external AST cross-checking.",
    "rtl_crosscheck",
)
_d(
    "IOB-XCHK-UNSUP-VER",
    "error",
    "Unsupported External RTL Tool Version",
    "Installed Verilator version could not be parsed or predates structured XML/JSON AST flags.",
    "Both legacy --xml-only (< 5.046) and modern --json-only (>= 5.046) require supported AST output.",
    "Upgrade Verilator or use Surelog for external cross-checking.",
    "rtl_crosscheck",
)


def get_iob_engine_rules() -> List[Rule]:
    """Return all 35 numbered IOB engine rules sorted by code."""
    return sorted(IOB_ENGINE_RULES.values(), key=lambda r: r.code)


def get_iob_diagnostic_codes() -> List[Rule]:
    """Return all 21 named IOB diagnostic codes sorted by code."""
    return sorted(IOB_DIAGNOSTIC_CODES.values(), key=lambda r: r.code)


def get_all_iob_rules() -> List[Rule]:
    """Return all 56 IOB engine rules and diagnostic codes sorted by code."""
    combined = {**IOB_ENGINE_RULES, **IOB_DIAGNOSTIC_CODES}
    return sorted(combined.values(), key=lambda r: r.code)


def get_iob_rule(code: str) -> Optional[Rule]:
    """Look up an IOB engine rule or diagnostic code."""
    key = str(code or "").upper()
    return IOB_ENGINE_RULES.get(key) or IOB_DIAGNOSTIC_CODES.get(key)


def get_iob_family(code: str) -> Optional[str]:
    """Return 'iob_engine' or 'iob_diagnostic' for an IOB code, else None."""
    key = str(code or "").upper()
    if key in IOB_ENGINE_RULES:
        return "iob_engine"
    if key in IOB_DIAGNOSTIC_CODES:
        return "iob_diagnostic"
    return None
