#!/usr/bin/env python3 
import os
import sys
import argparse
import csv
import json
import math
import subprocess
import re
from pathlib import Path
from typing import TypedDict, Annotated, Sequence
import operator
from functools import lru_cache

# Configure environment
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "<insert Openrouter API key>")
MODEL = "moonshotai/kimi-k2.5"


from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, BaseMessage
from langgraph.graph import StateGraph, START, END
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

# Electrical analyzer remains available, but is not used in the loop for now.

TOP_PROJ_DIR = Path("/root/MLCAD26-Contest-Scripts-Benchmarks")
FILES_DIR = TOP_PROJ_DIR / "contestant_files"
BENCH_DIR = TOP_PROJ_DIR / "benchmarks"
OPENROAD_DIR = TOP_PROJ_DIR / "OpenROAD"
OPTIMIZE_TCL = FILES_DIR / "optimize.tcl"
DATABASE_ROOT = Path("/root/database")
ILLEGAL_APP_ROOT = Path("/root/illegal placement/app")
COMMANDS_README_JSON = FILES_DIR / "commands_readme.json"
OPTIMIZATION_HELPERS_TCL = FILES_DIR / "agent_optimization_helpers.tcl"

class AgentState(TypedDict):
    design_name: str
    max_iterations: int
    iteration: int
    model: str
    verbose: bool
    
    design_analysis: str
    strategy: str
    optimization_plan: dict
    
    cpp_modified: bool
    tcl_script: str
    
    sfinal: float
    evaluation_feedback: str
    best_sfinal: float
    best_tcl: str
    best_plan: dict
    done: bool
    messages: Annotated[Sequence[BaseMessage], operator.add]

    # Design extraction summary state
    pre_opt_summary_text: str
    post_opt_summary_text: str

    # Structured metrics + plan context
    helper_thresholds: dict
    helper_thresholds_text: str
    metrics_history: list
    metrics_summary_text: str
    metrics_delta: dict
    issues_to_fix: list
    reference_guide_text: str
    plan_notes: str
    iteration_history: list

def get_llm(model: str, temperature=0.7):
    return ChatOpenAI(
        model=model,
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
        temperature=temperature
    )


@lru_cache(maxsize=1)
def get_official_openroad_command_names() -> list[str]:
    """Load the official OpenROAD command names mirrored from commands_readme.md."""
    try:
        data = json.loads(COMMANDS_README_JSON.read_text())
        return sorted(
            {
                entry["name"]
                for entry in data.get("commands", [])
                if isinstance(entry, dict) and entry.get("name")
            }
        )
    except Exception:
        return []


@lru_cache(maxsize=1)
def get_helper_command_names() -> list[str]:
    """Load the helper Tcl commands used for design-specific tuning."""
    try:
        text = OPTIMIZATION_HELPERS_TCL.read_text()
        names = re.findall(r"^proc\s+([A-Za-z_][A-Za-z0-9_]*)\s+", text, flags=re.MULTILINE)
        return sorted(set(names))
    except Exception:
        return []


def _extract_numeric_range(description: str) -> tuple[float, float, bool, bool] | None:
    """Parse numeric range hints from command option descriptions.

    Returns (low, high, low_inclusive, high_inclusive) or None.
    """
    if not description:
        return None

    text = description.lower()

    m = re.search(r"([\[\(])\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*([\]\)])", text)
    if m:
        low_inclusive = m.group(1) == "["
        high_inclusive = m.group(4) == "]"
        return float(m.group(2)), float(m.group(3)), low_inclusive, high_inclusive

    m = re.search(r"([-+]?\d+(?:\.\d+)?)\s*to\s*([-+]?\d+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1)), float(m.group(2)), True, True

    m = re.search(r"([-+]?\d+(?:\.\d+)?)\s*-\s*([-+]?\d+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1)), float(m.group(2)), True, True

    m = re.search(r"greater than\s*([-+]?\d+(?:\.\d+)?)\s*and up to\s*([-+]?\d+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1)), float(m.group(2)), False, True

    return None


@lru_cache(maxsize=1)
def get_command_option_numeric_ranges() -> dict[tuple[str, str], tuple[float, float, bool, bool]]:
    """Extract option numeric ranges from commands_readme.json descriptions."""
    ranges: dict[tuple[str, str], tuple[float, float, bool, bool]] = {}
    try:
        data = json.loads(COMMANDS_README_JSON.read_text())
        for entry in data.get("commands", []):
            if not isinstance(entry, dict):
                continue
            cmd_name = entry.get("name")
            if not cmd_name:
                continue
            for opt in entry.get("options", []):
                if not isinstance(opt, dict):
                    continue
                opt_name = opt.get("name")
                if not opt_name:
                    continue
                rng = _extract_numeric_range(opt.get("description", ""))
                if rng is not None:
                    ranges[(cmd_name, opt_name)] = rng
    except Exception:
        return {}
    return ranges


def _clamp_numeric_with_bounds(value_text: str, bounds: tuple[float, float, bool, bool]) -> tuple[str, bool]:
    low, high, low_inclusive, high_inclusive = bounds
    try:
        value = float(value_text)
    except Exception:
        return value_text, False

    clamped = value
    if value < low or (value == low and not low_inclusive):
        clamped = low if low_inclusive else low + 1e-9
    if value > high or (value == high and not high_inclusive):
        clamped = high if high_inclusive else high - 1e-9

    if clamped == value:
        return value_text, False

    if re.fullmatch(r"[-+]?\d+", value_text):
        return str(int(round(clamped))), True
    return f"{clamped:g}", True


def enforce_tcl_numeric_option_ranges(tcl_text: str) -> tuple[str, list[str]]:
    """Clamp numeric option values in TCL based on commands_readme.json guidance."""
    updated = tcl_text
    warnings: list[str] = []
    ranges = get_command_option_numeric_ranges()
    if not ranges:
        return updated, warnings

    for (cmd_name, opt_name), bounds in ranges.items():
        pattern = re.compile(
            rf"({re.escape(cmd_name)}\b[^\n#]*?{re.escape(opt_name)}\s+)([-+]?\d+(?:\.\d+)?)"
        )

        def replace(match: re.Match[str]) -> str:
            original = match.group(2)
            clamped, changed = _clamp_numeric_with_bounds(original, bounds)
            if changed:
                warnings.append(
                    f"{cmd_name} {opt_name}: clamped {original} to {clamped} based on commands_readme range"
                )
            return match.group(1) + clamped

        updated = pattern.sub(replace, updated)

    # Deduplicate warning lines while preserving order.
    seen = set()
    deduped: list[str] = []
    for line in warnings:
        if line in seen:
            continue
        seen.add(line)
        deduped.append(line)
    return updated, deduped


def trim_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n# [TRUNCATED]"


@lru_cache(maxsize=16)
def load_reference_guide_text(design_name: str) -> str:
    guide_path = ILLEGAL_APP_ROOT / design_name / "src" / "optimise.tcl"
    if not guide_path.exists():
        return ""
    try:
        return trim_text(guide_path.read_text(), 4000)
    except Exception:
        return ""


def safe_read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def read_csv_column_values(path: Path, column: str, strip_suffix: str = "") -> list[float]:
    values: list[float] = []
    if not path.exists():
        return values
    try:
        with path.open(newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                raw = row.get(column)
                if raw is None:
                    continue
                text = raw.strip()
                if strip_suffix and text.endswith(strip_suffix):
                    text = text[:-len(strip_suffix)]
                try:
                    values.append(float(text))
                except ValueError:
                    continue
    except Exception:
        return []
    return values


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    vals = sorted(values)
    if len(vals) == 1:
        return vals[0]
    k = (len(vals) - 1) * (pct / 100.0)
    f = int(math.floor(k))
    c = int(math.ceil(k))
    if f == c:
        return vals[f]
    return vals[f] + (vals[c] - vals[f]) * (k - f)


def load_helper_thresholds(design_name: str) -> dict:
    db_dir = DATABASE_ROOT / design_name
    thresholds: dict = {}

    density_vals = read_csv_column_values(db_dir / "cell_density.csv", "placement_density", "%")
    fanout_vals = read_csv_column_values(db_dir / "fanout.csv", "total_fanout")
    internal_vals = read_csv_column_values(db_dir / "instance_internal_power.csv", "Internal_uW")
    switching_vals = read_csv_column_values(db_dir / "instance_switching_power.csv", "Switching_nW")
    leakage_vals = read_csv_column_values(db_dir / "instance_leakage_power.csv", "Leakage_uW")

    def set_pct(key: str, vals: list[float], pct: float, digits: int = 3):
        val = percentile(vals, pct)
        if val is not None:
            thresholds[key] = round(val, digits)

    set_pct("density_p95", density_vals, 95.0, 2)
    set_pct("density_p99", density_vals, 99.0, 2)
    set_pct("fanout_p70", fanout_vals, 70.0, 2)
    set_pct("fanout_p80", fanout_vals, 80.0, 2)
    set_pct("fanout_p90", fanout_vals, 90.0, 2)
    set_pct("fanout_p95", fanout_vals, 95.0, 2)
    set_pct("internal_p90", internal_vals, 90.0, 5)
    set_pct("switching_p90", switching_vals, 90.0, 5)
    set_pct("leakage_p90", leakage_vals, 90.0, 7)

    if density_vals:
        thresholds["density_max"] = round(max(density_vals), 2)
    if fanout_vals:
        thresholds["fanout_max"] = int(max(fanout_vals))

    return thresholds


def format_helper_thresholds(thresholds: dict) -> str:
    if not thresholds:
        return "No helper thresholds available."
    lines = ["Helper thresholds (percentiles from CSVs):"]
    for key in sorted(thresholds.keys()):
        lines.append(f"- {key}: {thresholds[key]}")
    return "\n".join(lines)


def summarize_compact_metrics(summary: dict) -> dict:
    timing = summary.get("timing", {}) if isinstance(summary, dict) else {}
    power = summary.get("power", {}).get("by_category", {}) if isinstance(summary, dict) else {}
    nets = summary.get("nets", {}) if isinstance(summary, dict) else {}
    floorplan = summary.get("floorplan", {}) if isinstance(summary, dict) else {}

    total_power = power.get("Total", {}) if isinstance(power, dict) else {}
    fanout_nets = nets.get("high_fanout_signal_nets", []) if isinstance(nets, dict) else []

    fanout_vals = [n.get("fanout") for n in fanout_nets if isinstance(n, dict) and n.get("fanout") is not None]
    fanout_max = max(fanout_vals) if fanout_vals else None

    return {
        "worst_slack": timing.get("worst_slack_max"),
        "tns": timing.get("tns_max"),
        "power_total_w": total_power.get("total_w"),
        "power_switching_w": total_power.get("switching_w"),
        "power_internal_w": total_power.get("internal_w"),
        "core_utilization": floorplan.get("core_utilization"),
        "fanout_max": fanout_max,
        "fanout_top": fanout_nets[:5],
    }


def format_metrics_summary(metrics: dict) -> str:
    if not metrics:
        return "No metrics summary available."
    lines = ["Metrics summary (latest):"]
    if metrics.get("worst_slack") is not None or metrics.get("tns") is not None:
        lines.append(f"- timing: worst_slack={metrics.get('worst_slack')}, tns={metrics.get('tns')}")
    if metrics.get("power_total_w") is not None:
        lines.append(
            "- power: total={:.4f}W, switching={:.4f}W, internal={:.4f}W".format(
                metrics.get("power_total_w", 0.0) or 0.0,
                metrics.get("power_switching_w", 0.0) or 0.0,
                metrics.get("power_internal_w", 0.0) or 0.0,
            )
        )
    if metrics.get("fanout_max") is not None:
        lines.append(f"- fanout: max_signal_fanout={metrics.get('fanout_max')}")
    if metrics.get("core_utilization") is not None:
        lines.append(f"- utilization: core_utilization={metrics.get('core_utilization'):.3f}")
    if metrics.get("fanout_top"):
        top = ", ".join(
            f"{n.get('net')}({n.get('fanout')})" for n in metrics.get("fanout_top", []) if isinstance(n, dict)
        )
        lines.append(f"- fanout_top: {top}")
    return "\n".join(lines)


def compute_metrics_delta(prev: dict, curr: dict, placement_issue: bool) -> tuple[dict, list[str]]:
    delta: dict = {}
    issues: list[str] = []

    def delta_num(key: str):
        if prev.get(key) is None or curr.get(key) is None:
            return None
        return curr.get(key) - prev.get(key)

    delta["worst_slack"] = delta_num("worst_slack")
    delta["tns"] = delta_num("tns")
    delta["fanout_max"] = delta_num("fanout_max")
    if prev.get("power_total_w") is not None and curr.get("power_total_w") is not None:
        delta["power_total_w"] = curr.get("power_total_w") - prev.get("power_total_w")

    if curr.get("worst_slack") is not None and curr.get("worst_slack") < -5.0:
        issues.append("timing_critical")
    if delta.get("worst_slack") is not None and delta["worst_slack"] < -1.0:
        issues.append("timing_regressed")
    if delta.get("tns") is not None and delta["tns"] < -500.0:
        issues.append("tns_regressed")
    if curr.get("fanout_max") is not None and curr.get("fanout_max") > 60:
        issues.append("fanout_high")
    if delta.get("fanout_max") is not None and delta["fanout_max"] > 2:
        issues.append("fanout_regressed")
    if delta.get("power_total_w") is not None and delta["power_total_w"] > 0.01:
        issues.append("power_regressed")
    if placement_issue:
        issues.append("placement_illegal")

    return delta, issues


def build_plan_label(plan: dict) -> str:
    focus = plan.get("focus", [])
    if not focus:
        return "context_plan"
    return "context_plan:" + "+".join(focus)


def build_helper_guidance(plan: dict) -> list[str]:
    guidance: list[str] = []
    design = plan.get("design")
    if plan.get("enable_density_locks") and plan.get("density_threshold") is not None:
        guidance.append(
            f"density: consider set_dense_dont_touch for {design} at or above {plan['density_threshold']}"
        )
    if plan.get("enable_fanout_focus") and plan.get("fanout_high_threshold") is not None:
        guidance.append(
            f"fanout: consider set_fanout_dont_touch for {design} on high-fanout drivers at or above {plan['fanout_high_threshold']}"
        )
    if plan.get("enable_power_locks"):
        if plan.get("internal_power_threshold") is not None:
            guidance.append(
                f"internal power: consider set_internal_power_dont_touch for {design} at or above {plan['internal_power_threshold']}"
            )
        if plan.get("switching_power_threshold") is not None:
            guidance.append(
                f"switching power: consider set_switching_power_dont_touch for {design} at or above {plan['switching_power_threshold']}"
            )
    if not guidance:
        guidance.append("no helper constraint is clearly justified from the current metrics")
    return guidance


def build_stage0(plan: dict) -> str:
    return (
        "# Stage 0: bounded repair\n"
        f"set_opt_config -limit_sizing_area {plan['limit_sizing_area']} "
        f"-limit_sizing_leakage {plan['limit_sizing_leakage']} -keep_sizing_vt true\n"
        f"repair_design -slew_margin {plan['slew_margin']} -cap_margin {plan['cap_margin']} "
        f"-max_utilization {plan['max_utilization']} -match_cell_footprint\n"
        "estimate_parasitics -placement"
    )


def build_setup_loop(plan: dict) -> str:
    any_locks = plan.get('enable_density_locks') or plan.get('enable_fanout_focus') or plan.get('enable_power_locks')
    skip_buf = " -skip_buffering" if any_locks else ""
    skip_clone = " -skip_gate_cloning" if any_locks else ""
    skip_vt = " -skip_vt_swap" if plan.get('skip_vt_swap', True) else ""
    seq = plan.get('setup_sequence', "swap")
    max_passes = plan.get('setup_max_passes', 1)

    lines = [
        f"set setup_loop_max {plan['setup_loop_max']}",
        "for {set i 0} {$i < $setup_loop_max} {incr i} {",
        f"  set changed [repair_timing -setup -repair_tns {plan['tns_target_setup']} "
        f"-max_passes {max_passes} \\",
        f"    -sequence \"{seq}\"{skip_clone}{skip_buf}{skip_vt} \\",
        "    -match_cell_footprint]",
        "  if {!$changed} {",
        "    break",
        "  }",
        "}",
    ]
    return "\n".join(lines)


def build_strength_loop(plan: dict) -> str:
    any_locks = plan.get('enable_density_locks') or plan.get('enable_fanout_focus') or plan.get('enable_power_locks')
    skip_buf = " -skip_buffering" if any_locks else ""
    skip_clone = " -skip_gate_cloning" if any_locks else ""
    skip_vt = " -skip_vt_swap" if plan.get('skip_vt_swap', True) else ""
    max_passes = plan.get('strength_max_passes', 1)
    lines = [
        f"set strength_loop_max {plan['strength_loop_max']}",
        "for {set j 0} {$j < $strength_loop_max} {incr j} {",
        f"  set boosted [repair_timing -setup -repair_tns {plan['tns_target_strength']} "
        f"-max_passes {max_passes} \\",
        f"    -sequence \"sizeup,swap,buffer,split\"{skip_clone}{skip_vt}{skip_buf} \\",
        "    -match_cell_footprint]",
        "  if {!$boosted} {",
        "    break",
        "  }",
        "}",
    ]
    return "\n".join(lines)


def build_final_buffering(plan: dict) -> str:
    any_locks = plan.get('enable_density_locks') or plan.get('enable_fanout_focus') or plan.get('enable_power_locks')
    if any_locks:
        return (
            "# --- Final Buffering Stage ---\n"
            "unset_dont_touch [get_cells *]\n"
            f"repair_timing -setup \\\n"
            f"  -sequence \"buffer\" -match_cell_footprint{' -skip_gate_cloning' if any_locks else ''}{' -skip_buffering' if any_locks else ''}"
        )
    return ""


def build_baseline_plan(state: AgentState) -> dict:
    design = state["design_name"]
    metrics = {}
    if state.get("metrics_history"):
        metrics = state.get("metrics_history", [])[-1]
    thresholds = state.get("helper_thresholds", {})
    issues = set(state.get("issues_to_fix", []))

    worst_slack = metrics.get("worst_slack")
    tns = metrics.get("tns")
    fanout_max = metrics.get("fanout_max")
    utilization = metrics.get("core_utilization")

    timing_bad = False
    if worst_slack is not None and worst_slack < -5.0:
        timing_bad = True
    if tns is not None and tns < -2000.0:
        timing_bad = True

    enable_fanout_focus = False
    if "fanout_high" in issues or "fanout_regressed" in issues:
        enable_fanout_focus = True
    if fanout_max is not None and fanout_max > max(40, thresholds.get("fanout_p95", 40)):
        enable_fanout_focus = True

    enable_density_locks = False
    if "placement_illegal" in issues:
        enable_density_locks = True
    if utilization is not None and utilization > 0.84:
        enable_density_locks = True

    enable_power_locks = False
    if not timing_bad and "power_regressed" in issues:
        enable_power_locks = True

    focus = []
    if timing_bad:
        focus.append("timing")
    if enable_fanout_focus:
        focus.append("fanout")
    if enable_density_locks:
        focus.append("density")
    if enable_power_locks:
        focus.append("power")

    density_threshold = thresholds.get("density_p99", 98.0)
    fanout_high_threshold = thresholds.get("fanout_p95", 40)
    internal_power_threshold = thresholds.get("internal_p90")
    switching_power_threshold = thresholds.get("switching_p90")

    plan = {
        "design": design,
        "focus": focus,
        "enable_density_locks": enable_density_locks,
        "enable_fanout_focus": enable_fanout_focus,
        "enable_power_locks": enable_power_locks,
        "density_threshold": density_threshold,
        "fanout_high_threshold": fanout_high_threshold,
        "internal_power_threshold": internal_power_threshold,
        "switching_power_threshold": switching_power_threshold,
        "slew_margin": 0.0 if enable_density_locks else 5.0,
        "cap_margin": 0.0 if enable_density_locks else 2.0,
        "max_utilization": 84 if enable_density_locks else 86,
        "limit_sizing_area": 1.15 if timing_bad else (1.02 if enable_density_locks else 1.08),
        "limit_sizing_leakage": 1.15 if timing_bad else (1.02 if enable_density_locks else 1.08),
        "setup_loop_max": 15 if worst_slack is not None and worst_slack < -10 else (8 if timing_bad else 5),
        "strength_loop_max": 2,
        "tns_target_setup": 100 if timing_bad else 50,
        "tns_target_strength": 25,
        "setup_max_passes": 15 if worst_slack is not None and worst_slack < -10 else (8 if timing_bad else 5),
        "strength_max_passes": 10 if timing_bad else 3,
        "setup_sequence": "sizeup,swap,buffer,split" if timing_bad else "swap",
        "skip_vt_swap": True if enable_power_locks else False,
        "notes": "baseline context-driven plan",
    }

    plan["helper_guidance"] = build_helper_guidance(plan)
    plan["stage0"] = build_stage0(plan)
    plan["setup_loop"] = build_setup_loop(plan)
    plan["strengthening_loop"] = build_strength_loop(plan)
    plan["final_buffering"] = build_final_buffering(plan)
    return plan


def sanitize_plan_values(plan: dict) -> tuple[dict, list[str]]:
    """Clamp model-provided plan values to OpenROAD-safe ranges."""
    sanitized = dict(plan)
    warnings: list[str] = []

    int_limits = {
        "tns_target_setup": (0, 100),
        "tns_target_strength": (0, 100),
        "setup_loop_max": (1, 30),
        "strength_loop_max": (0, 15),
        "setup_max_passes": (1, 100),
        "strength_max_passes": (1, 100),
        "max_utilization": (1, 100),
    }

    float_limits = {
        "slew_margin": (0.0, 100.0),
        "cap_margin": (0.0, 100.0),
        "limit_sizing_area": (0.5, 2.0),
        "limit_sizing_leakage": (0.5, 2.0),
    }

    for key, (low, high) in int_limits.items():
        if key not in sanitized or sanitized[key] is None:
            continue
        try:
            value = int(sanitized[key])
        except Exception:
            continue
        clamped = max(low, min(high, value))
        if clamped != value:
            warnings.append(f"clamped {key} from {value} to {clamped}")
        sanitized[key] = clamped

    for key, (low, high) in float_limits.items():
        if key not in sanitized or sanitized[key] is None:
            continue
        try:
            value = float(sanitized[key])
        except Exception:
            continue
        clamped = max(low, min(high, value))
        if clamped != value:
            warnings.append(f"clamped {key} from {value} to {clamped}")
        sanitized[key] = clamped

    return sanitized, warnings


def apply_plan_overrides(plan: dict, overrides: dict | None) -> dict:
    if not overrides:
        return plan
    updated = dict(plan)

    def set_if(key: str, cast=None):
        if key in overrides and overrides[key] is not None:
            updated[key] = cast(overrides[key]) if cast else overrides[key]

    set_if("slew_margin", float)
    set_if("cap_margin", float)
    set_if("max_utilization", int)
    set_if("setup_loop_max", int)
    set_if("strength_loop_max", int)
    set_if("setup_max_passes", int)
    set_if("strength_max_passes", int)
    set_if("limit_sizing_area", float)
    set_if("limit_sizing_leakage", float)
    set_if("tns_target_setup", int)
    set_if("tns_target_strength", int)
    set_if("density_threshold", float)
    set_if("fanout_high_threshold", int)
    set_if("internal_power_threshold", float)
    set_if("switching_power_threshold", float)
    if "setup_sequence" in overrides and overrides["setup_sequence"]:
        updated["setup_sequence"] = str(overrides["setup_sequence"])
    if "skip_vt_swap" in overrides and overrides["skip_vt_swap"] is not None:
        updated["skip_vt_swap"] = bool(overrides["skip_vt_swap"])
    if "enable_power_locks" in overrides and overrides["enable_power_locks"] is not None:
        updated["enable_power_locks"] = bool(overrides["enable_power_locks"])
    if "enable_density_locks" in overrides and overrides["enable_density_locks"] is not None:
        updated["enable_density_locks"] = bool(overrides["enable_density_locks"])
    if "enable_fanout_focus" in overrides and overrides["enable_fanout_focus"] is not None:
        updated["enable_fanout_focus"] = bool(overrides["enable_fanout_focus"])
    if "notes" in overrides and overrides["notes"]:
        updated["notes"] = str(overrides["notes"])

    updated, warnings = sanitize_plan_values(updated)
    if warnings:
        note_prefix = updated.get("notes", "")
        clamped_text = " ; ".join(warnings)
        if note_prefix:
            updated["notes"] = f"{note_prefix} | guardrails: {clamped_text}"
        else:
            updated["notes"] = f"guardrails: {clamped_text}"

    updated["helper_guidance"] = build_helper_guidance(updated)
    updated["stage0"] = build_stage0(updated)
    updated["setup_loop"] = build_setup_loop(updated)
    updated["strengthening_loop"] = build_strength_loop(updated)
    updated["final_buffering"] = build_final_buffering(updated)
    return updated


def plan_to_text(plan: dict) -> str:
    lines = [f"Plan focus: {', '.join(plan.get('focus', []) or ['balanced'])}"]
    if plan.get("helper_guidance"):
        lines.append("Helper guidance:")
        for helper in plan["helper_guidance"]:
            lines.append(f"- {helper}")
    lines.append("Stage 0: bounded repair with set_opt_config + repair_design")
    lines.append(f"Setup loop: {plan.get('setup_loop_max')} iterations, repair_tns={plan.get('tns_target_setup')}")
    lines.append(
        f"Strength loop: {plan.get('strength_loop_max')} iterations, repair_tns={plan.get('tns_target_strength')}"
    )
    return "\n".join(lines)


def extract_json_from_text(text: str) -> dict | None:
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except Exception:
        return None


def build_plan_tcl_scaffold(plan: dict) -> str:
    helpers_tcl = "\n# --- Context-Driven Helper Guidance ---\n"
    if plan.get("helper_guidance"):
        for helper in plan["helper_guidance"]:
            helpers_tcl += f"# {helper}\n"
    else:
        helpers_tcl += "# (no helper guidance this iteration)\n"

    stages = "\n# --- Optimization Stages (Reference + Adapted) ---\n"
    stages += plan.get("stage0", "") + "\n\n"
    stages += plan.get("setup_loop", "") + "\n\n"
    stages += plan.get("strengthening_loop", "") + "\n\n"
    stages += plan.get("final_buffering", "") + "\n"

    return helpers_tcl + stages

# --- Tools for Coder Agent ---
@tool
def query_vectordb(query: str) -> str:
    """Queries the OpenROAD rsz VectorDB for C++ source code context."""
    db_script = FILES_DIR / "vectordb_tools" / "query_rsz_vectordb.py"
    try:
        env = os.environ.copy()
        res = subprocess.run(["python3", str(db_script), query], capture_output=True, text=True, check=True, env=env)
        return res.stdout[:2000] # Truncate to save context window
    except Exception as e:
        return f"Error querying DB: {e}"

@tool
def modify_cpp_file(file_name: str, search_string: str, replace_string: str) -> str:
    """Modifies a C++ file in OpenROAD/src/rsz/src by replacing search_string with replace_string. 
    It then recompiles OpenROAD automatically."""
    full_path = OPENROAD_DIR / "src" / "rsz" / "src" / file_name
    if not full_path.exists():
        return f"File {file_name} not found."
    try:
        content = full_path.read_text()
        if search_string not in content:
            return f"Search string not found in {file_name}"
        content = content.replace(search_string, replace_string)
        full_path.write_text(content)
        
        print(f"[Coder] Recompiling OpenROAD after modifying {file_name}...")
        res = subprocess.run(["make", "-C", str(OPENROAD_DIR / "build"), "-j4"], capture_output=True, text=True)
        if res.returncode == 0:
            return "File modified and OpenROAD rebuilt successfully."
        else:
            return f"File modified but rebuild failed. Error: {res.stderr[-1000:]}"
    except Exception as e:
        return f"Exception: {e}"

# --- Nodes ---
def analyst_node(state: AgentState):
    print(f"\n[{state['iteration']}/{state['max_iterations']}] [1/5 Analyst] Analyzing design {state['design_name']}...")
    design = state['design_name']
    
    # 1. Run design extraction on initial design -> pre_opt database
    pre_opt_dir = DATABASE_ROOT / design / "pre_opt"
    pre_opt_dir.mkdir(parents=True, exist_ok=True)
    
    extraction_script = FILES_DIR / "design_extraction_agent" / "run_extraction_agent.sh"
    print(f"[Analyst] Running pre-optimization design extraction for {design}...")
    try:
        res = subprocess.run(
            ["bash", str(extraction_script), design, str(pre_opt_dir)],
            capture_output=True, text=True, check=True
        )
        print("[Analyst] Pre-optimization extraction and compact summary generation complete.")
    except subprocess.CalledProcessError as e:
        print(f"[Analyst] Error running pre-opt extraction: {e.stderr}")
        
    compact_md_file = pre_opt_dir / "compact_summary.md"
    pre_opt_summary = compact_md_file.read_text() if compact_md_file.exists() else "No pre-opt compact summary found."

    compact_json_file = pre_opt_dir / "compact_summary.json"
    pre_metrics = summarize_compact_metrics(safe_read_json(compact_json_file)) if compact_json_file.exists() else {}
    if pre_metrics:
        pre_metrics["iteration"] = 0
    pre_metrics_text = format_metrics_summary(pre_metrics)
    
    metrics_file = BENCH_DIR / design / "metrics.csv"
    metrics = metrics_file.read_text() if metrics_file.exists() else "No baseline metrics found."
    
    llm = get_llm(state['model'], 0.2)
    prompt = f"""Analyze the baseline metrics and pre-optimization compact summary for {design}:

--- BASELINE METRICS ---
{metrics}

--- PRE-OPTIMIZATION COMPACT SUMMARY ---
{pre_opt_summary}

Identify the main challenges (e.g., TNS, slew, congestion, high fanout nets, power). Be concise."""
    resp = llm.invoke([SystemMessage(content="You are a Design Analyst."), HumanMessage(content=prompt)])
    print(f"[Analyst Output]\n{resp.content}\n")
    return {
        "design_analysis": resp.content,
        "pre_opt_summary_text": pre_opt_summary,
        "metrics_history": [pre_metrics] if pre_metrics else [],
        "metrics_summary_text": pre_metrics_text,
    }

def analyze_node(state: AgentState):
    """Prepare helper thresholds and CSV-derived stats for context-driven planning."""
    design = state["design_name"]
    iteration = state["iteration"]

    if state.get("helper_thresholds"):
        print(f"\n[{iteration}/{state['max_iterations']}] [ANALYZE] Using cached helper thresholds")
        return {}

    db_dir = DATABASE_ROOT / design
    db_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n[{iteration}/{state['max_iterations']}] [ANALYZE] Preparing helper thresholds for {design}...")

    extraction_jobs = [
        (db_dir / "cell_density.csv", ["python3", str(FILES_DIR / "extract_dense_cells.py"), design]),
        (db_dir / "fanout.csv", ["python3", str(FILES_DIR / "extract_fanout.py"), design]),
        (db_dir / "instance_internal_power.csv", ["python3", str(FILES_DIR / "extract_power_density.py"), design]),
    ]

    for csv_path, cmd in extraction_jobs:
        if csv_path.exists():
            continue
        script_name = Path(cmd[1]).stem
        try:
            print(f"  Running {script_name}...")
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=600, cwd=str(FILES_DIR))
            if res.returncode != 0:
                print(f"  Warning: {script_name} failed (rc={res.returncode})")
        except subprocess.TimeoutExpired:
            print(f"  Warning: {script_name} timed out")
        except Exception as e:
            print(f"  Warning: {script_name} error: {e}")

    thresholds = load_helper_thresholds(design)
    thresholds_text = format_helper_thresholds(thresholds)
    print("[ANALYZE] Helper thresholds prepared.")

    return {
        "helper_thresholds": thresholds,
        "helper_thresholds_text": thresholds_text,
    }


def strategist_node(state: AgentState):
    print(f"\n[{state['iteration']}/{state['max_iterations']}] [2/5 Strategist] Formulating strategy...")
    llm = get_llm(state['model'], 0.7)

    reference_text = state.get("reference_guide_text") or load_reference_guide_text(state["design_name"])
    base_plan = build_baseline_plan(state)
    plan_text = plan_to_text(base_plan)

    pre_opt_text = state.get("pre_opt_summary_text", "")
    post_opt_text = state.get("post_opt_summary_text", "")
    metrics_summary = state.get("metrics_summary_text", "")
    metrics_delta = state.get("metrics_delta", {})
    issues = state.get("issues_to_fix", [])
    thresholds_text = state.get("helper_thresholds_text", "")
    iteration_history = state.get("iteration_history", [])

    summary_block = ""
    if pre_opt_text:
        summary_block += f"\n--- PRE-OPTIMIZATION DESIGN SUMMARY ---\n{pre_opt_text}\n"
    if post_opt_text:
        summary_block += f"\n--- LATEST POST-OPTIMIZATION DESIGN SUMMARY ---\n{post_opt_text}\n"

    history_block = ""
    if iteration_history:
        history_block = "\n--- ITERATION HISTORY ---\n"
        for h in iteration_history:
            history_block += f"Iteration {h['iteration']}: Sfinal = {h['sfinal']}\n"
            history_block += f"Plan Details: {json.dumps(h['plan'])}\n"
            history_block += f"Feedback: {h['evaluation_feedback']}\n\n"

    prompt = f"""
Design Analysis: {state['design_analysis']}
Previous Evaluation Feedback: {state.get('evaluation_feedback', 'None')}
Best Sfinal so far: {state.get('best_sfinal', '-inf')}

Structured Metrics Summary:
{metrics_summary}

Metrics Delta (prev -> current):
{json.dumps(metrics_delta, indent=2)}

Issues to Fix Next Iteration:
{issues}

{thresholds_text}
{history_block}

Baseline Plan (auto-generated):
{plan_text}

Reference Optimization Guide (illegal placement/app):
{reference_text}

{summary_block}

Return JSON ONLY with optional overrides for the baseline plan. Use the iteration history to learn what works and avoid repeating unsuccessful parameter combinations.
Allowed keys: slew_margin, cap_margin, max_utilization, setup_loop_max, strength_loop_max,
tns_target_setup, tns_target_strength, density_threshold, fanout_high_threshold,
internal_power_threshold, switching_power_threshold, enable_power_locks,
enable_density_locks, enable_fanout_focus, limit_sizing_area, limit_sizing_leakage,
setup_max_passes, strength_max_passes, setup_sequence, skip_vt_swap, notes.
"""
    system_prompt = (
        "You are the Lead Strategist. Sfinal = SPPA - PERC - R - Davg - Poverflow. "
        "Use structured metrics, iteration history, and the reference guide to tune the plan for the next iteration. "
        "Use the iteration history to correlate parameter decisions with Sfinal outcomes. Avoid retrying unsuccessful parameter combinations."
    )

    resp = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=prompt)])
    overrides = extract_json_from_text(resp.content)
    plan = apply_plan_overrides(base_plan, overrides)
    plan_notes = ""
    if overrides and overrides.get("notes"):
        plan_notes = overrides.get("notes")
    else:
        plan_notes = "Using baseline plan (no overrides detected)."

    print(f"[Strategist Output — {build_plan_label(plan)}]\n{resp.content}\n")
    return {
        "strategy": plan_notes,
        "optimization_plan": plan,
        "reference_guide_text": reference_text,
        "plan_notes": plan_notes,
    }

def coder_node(state: AgentState):
    print(f"\n[{state['iteration']}/{state['max_iterations']}] [3/5 Coder] Acting on C++ modifications...")
    llm = get_llm(state['model'], 0.5)
    coder_agent = create_react_agent(llm, tools=[query_vectordb, modify_cpp_file])
    
    prompt = f"""
Strategist has provided the following strategy:
{state['strategy']}

If the strategy requires modifying C++ code in OpenROAD (rsz), use your tools to query the VectorDB, find the right file and apply the modifications using modify_cpp_file.
If the strategy only requires TCL changes, just acknowledge and do nothing.
"""
    res = coder_agent.invoke({"messages": [HumanMessage(content=prompt)]})
    last_msg = res["messages"][-1].content
    print(f"[Coder Output]\n{last_msg}\n")
    return {"cpp_modified": True}

def engineer_node(state: AgentState):
    print(f"\n[{state['iteration']}/{state['max_iterations']}] [4/5 Engineer] Generating optimise.tcl...")
    llm = get_llm(state['model'], 0.2)

    plan = state.get("optimization_plan") or build_baseline_plan(state)
    plan_tcl_scaffold = build_plan_tcl_scaffold(plan)
    plan_label = build_plan_label(plan)
    reference_text = state.get("reference_guide_text") or load_reference_guide_text(state["design_name"])
    
    # Load reference documentation
    helpers_readme = ""
    commands_json_text = ""
    try:
        helpers_readme = OPTIMIZATION_HELPERS_TCL.parent.joinpath("agent_optimization_helpers_README.md").read_text()
    except Exception as e:
        print(f"Warning: Could not load helpers README: {e}")
    try:
        commands_json_text = COMMANDS_README_JSON.read_text()
    except Exception as e:
        print(f"Warning: Could not load commands JSON: {e}")
    
    prompt = f"""
Strategist Strategy: {state['strategy']}
Design: {state['design_name']}
Plan: {plan_label}

Write the complete 'optimize.tcl' script using the PLAN TCL scaffold and the reference guide.

Do not copy helper commands mechanically from the scaffold. Use the helper documentation and current metrics to decide whether each helper is justified, and if so choose thresholds intentionally. Fanout helper usage should target high-fanout drivers, not low-fanout cells.

Reference Optimization Guide (illegal placement/app):
{reference_text}

PLAN TCL SCAFFOLD (use this exactly as provided):
```
{plan_tcl_scaffold}
```

CRITICAL CONSTRAINTS:
1. Use ONLY the commands listed in the reference documentation below—nothing else.
2. Do not invent, guess, or use undocumented commands or flags.
3. Helper constraints are already specified above; do NOT duplicate them.
4. Keep the standard setup scaffold intact and end with write_def and write_verilog.
5. Output ONLY raw TCL code. No markdown.
6. If you use set_fanout_dont_touch, apply it only to high-fanout drivers using the helper guidance and metrics. Do not lock low-fanout cells.

===== ALLOWED OPENROAD COMMANDS (from commands_readme.json) =====
{commands_json_text}

===== ALLOWED HELPER COMMANDS (from agent_optimization_helpers_README.md) =====
{helpers_readme}

Standard setup:
set top_proj_dir "$::env(TOP_PROJ_DIR)"
set eval_dir "$::env(EVAL)"
set files_dir "$::env(FILES)"
set design_name "$::env(DESIGN_NAME)"
source "${{eval_dir}}/${{design_name}}/lib_setup.tcl"
source "${{eval_dir}}/${{design_name}}/design_setup.tcl"
source "${{files_dir}}/agent_optimization_helpers.tcl"
read_def $def_file
read_verilog $verilog_netlist
read_sdc $sdc_file
set_ideal_network [all_clocks]
source $rc_file
estimate_parasitics -placement
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um -power mW
set_units -power mW

# INSERT PLAN TCL SCAFFOLD HERE (with your parameters)

# PLACEMENT LEGALIZATION HERE
proc is_placement_legal {{}} {{
  if {{[catch {{ check_placement -verbose }} err]}} {{
    puts "check_placement reported errors: $err"
    return 0
  }}
  return 1
}}

puts "### Check placement legality ###"
set placement_legal [is_placement_legal]
if {{$placement_legal}} {{
  puts "Placement is legal; skip legalization."
}} else {{
  puts "Placement NOT legal; running detailed_placement..."
  detailed_placement
  set placement_legal [is_placement_legal]
  if {{$placement_legal}} {{
    puts "Placement legalized."
  }} else {{
    puts stderr "WARN: Placement still illegal after detailed_placement."
  }}
}}

# WRITE OUTPUTS
write_def ${{files_dir}}/${{design_name}}/${{design_name}}.def
write_verilog ${{files_dir}}/${{design_name}}/${{design_name}}.v
"""
    resp = llm.invoke([SystemMessage(content="You are the EDA Engineer. Output raw TCL code only."), HumanMessage(content=prompt)])
    
    tcl_content = resp.content.strip()
    if tcl_content.startswith("```tcl"): tcl_content = tcl_content[6:]
    if tcl_content.startswith("```"): tcl_content = tcl_content[3:]
    if tcl_content.endswith("```"): tcl_content = tcl_content[:-3]
    tcl_content = tcl_content.strip()

    tcl_content, tcl_guardrail_notes = enforce_tcl_numeric_option_ranges(tcl_content)
    if tcl_guardrail_notes:
        print("[Engineer Guardrails] Applied command-reference numeric range clamps:")
        for note in tcl_guardrail_notes:
            print(f"  - {note}")
    
    OPTIMIZE_TCL.write_text(tcl_content)
    print(f"[Engineer Output] Generated optimize.tcl ({len(tcl_content)} chars) for plan '{plan_label}'")
    return {"tcl_script": tcl_content}

def evaluator_node(state: AgentState):
    current_iteration = state['iteration']
    plan = state.get("optimization_plan") or {}
    plan_label = build_plan_label(plan)
    print(
        f"\n[{current_iteration}/{state['max_iterations']}] [5/5 Evaluator] Running flow and computing Sfinal (Plan: {plan_label})..."
    )
    design = state['design_name']
    
    env = os.environ.copy()
    env["DESIGN_NAME"] = design
    env["TOP_PROJ_DIR"] = str(TOP_PROJ_DIR)
    env["EVAL"] = str(TOP_PROJ_DIR / "evaluation")
    env["FILES"] = str(FILES_DIR)
    
    try:
        if state.get("verbose", False):
            print(f"[Evaluator] Starting flow... Output streaming enabled.")
            process = subprocess.Popen(["bash", "run.sh", design], cwd=str(FILES_DIR), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
            stdout = ""
            for line in iter(process.stdout.readline, ""):
                print(line, end="")
                stdout += line
            process.stdout.close()
            process.wait(timeout=1200)
        else:
            res = subprocess.run(["bash", "run.sh", design], cwd=str(FILES_DIR), capture_output=True, text=True, timeout=1200, env=env)
            stdout = res.stdout
    except subprocess.TimeoutExpired:
        stdout = "TIMEOUT"
        
    sfinal = float("-inf")
    m = re.search(r"Sfinal\s*:\s*([-+]?\d*\.\d+)", stdout)
    if m:
        sfinal = float(m.group(1))
        
    print(f"[Evaluator] Flow completed. Sfinal = {sfinal} (Plan: {plan_label})")
    
    # 2. Run design extraction on output design -> post_opt database
    post_opt_dir = DATABASE_ROOT / design / f"post_opt_{current_iteration}"
    post_opt_dir.mkdir(parents=True, exist_ok=True)
    
    # The optimize.tcl writes to ${FILES}/${DESIGN_NAME}/${DESIGN_NAME}.{def,v}
    def_file_override = FILES_DIR / design / f"{design}.def"
    verilog_file_override = FILES_DIR / design / f"{design}.v"
    
    extraction_script = FILES_DIR / "design_extraction_agent" / "run_extraction_agent.sh"
    print(
        f"[Evaluator] Running post-optimization design extraction for {design} (Iteration {current_iteration}, Plan: {plan_label})..."
    )
    try:
        res = subprocess.run(
            [
                "bash", str(extraction_script), design, str(post_opt_dir),
                str(def_file_override), str(verilog_file_override)
            ],
            capture_output=True, text=True, check=True
        )
        print(f"[Evaluator] Post-optimization extraction and compact summary generation complete for Iteration {current_iteration}.")
    except subprocess.CalledProcessError as e:
        print(f"[Evaluator] Error running post-opt extraction: {e.stderr}")
        
    compact_md_file = post_opt_dir / "compact_summary.md"
    post_opt_summary = compact_md_file.read_text() if compact_md_file.exists() else "No post-opt compact summary found."
    
    pre_opt_summary = state.get('pre_opt_summary_text', 'No pre-opt compact summary available.')
    
    llm = get_llm(state['model'], 0.2)
    prompt = f"""The flow resulted in Sfinal = {sfinal} using plan '{plan_label}'.
Flow output tail:
{stdout[-1500:]}

--- PRE-OPTIMIZATION COMPACT SUMMARY ---
{pre_opt_summary}

--- POST-OPTIMIZATION COMPACT SUMMARY (ITERATION {current_iteration}, PLAN: {plan_label}) ---
{post_opt_summary}

Compare the differences between the pre-optimization summary and the post-optimization summary (e.g., changes in worst slack, TNS, power, cell usage, instances, high-fanout nets, ERC violations).
Provide concise, actionable feedback to the Strategist for the next iteration on what to focus on and why."""
    
    resp = llm.invoke([SystemMessage(content="You are the Evaluator."), HumanMessage(content=prompt)])
    print(f"[Evaluator Output]\n{resp.content}\n")
    
    best_sfinal = state.get("best_sfinal", float("-inf"))
    best_tcl = state.get("best_tcl", "")
    best_plan = state.get("best_plan", {})
    if sfinal > best_sfinal:
        best_sfinal = sfinal
        best_tcl = state["tcl_script"]
        best_plan = plan
        print(f"*** NEW BEST Sfinal: {best_sfinal} (Plan: {plan_label}) ***")
        (FILES_DIR / f"{design}_best_optimize.tcl").write_text(best_tcl)
        (FILES_DIR / f"{design}_best_plan.json").write_text(json.dumps(best_plan, indent=2))
        (FILES_DIR / f"{design}_best_plan.txt").write_text(
            f"Plan: {plan_label}\nSfinal: {best_sfinal}\n"
        )
        
    compact_json_file = post_opt_dir / "compact_summary.json"
    post_metrics = summarize_compact_metrics(safe_read_json(compact_json_file)) if compact_json_file.exists() else {}
    if post_metrics:
        post_metrics["iteration"] = current_iteration

    metrics_history = list(state.get("metrics_history", []))
    prev_metrics = metrics_history[-1] if metrics_history else {}
    if post_metrics:
        metrics_history.append(post_metrics)

    placement_issue = "Placement still illegal" in stdout or "WARN: Placement still illegal" in stdout
    metrics_delta, issues_to_fix = compute_metrics_delta(prev_metrics, post_metrics, placement_issue)
    metrics_summary_text = format_metrics_summary(post_metrics)
    
    iteration_history = list(state.get("iteration_history", []))
    iteration_history.append({
        "iteration": current_iteration,
        "sfinal": sfinal,
        "plan_label": plan_label,
        "plan": plan,
        "metrics": post_metrics,
        "issues_to_fix": issues_to_fix,
        "evaluation_feedback": resp.content,
    })

    next_iteration = current_iteration + 1
    done = next_iteration > state['max_iterations']

    return {
        "sfinal": sfinal, 
        "evaluation_feedback": resp.content,
        "best_sfinal": best_sfinal,
        "best_tcl": best_tcl,
        "best_plan": best_plan,
        "iteration": next_iteration,
        "done": done,
        "post_opt_summary_text": post_opt_summary,
        "metrics_history": metrics_history,
        "metrics_summary_text": metrics_summary_text,
        "metrics_delta": metrics_delta,
        "issues_to_fix": issues_to_fix,
        "iteration_history": iteration_history,
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--design", required=True, help="Design name to optimize")
    parser.add_argument("--iterations", type=int, required=True, help="Number of iterations")
    parser.add_argument("--model", default=MODEL, help="Model name")
    parser.add_argument("--verbose", action="store_true", help="Print OpenRoad output in real-time")
    args = parser.parse_args()
    
    if OPENROUTER_API_KEY == "YOUR_OPENROUTER_API_KEY_HERE":
        print("WARNING: OPENROUTER_API_KEY not set. Please set it in your environment.", file=sys.stderr)
        
    graph = StateGraph(AgentState)
    graph.add_node("analyst", analyst_node)
    graph.add_node("analyze", analyze_node)
    graph.add_node("strategist", strategist_node)
    #graph.add_node("coder", coder_node)
    graph.add_node("engineer", engineer_node)
    graph.add_node("evaluator", evaluator_node)
    
    graph.add_edge(START, "analyst")
    graph.add_edge("analyst", "analyze")
    graph.add_edge("analyze", "strategist")
    #graph.add_edge("strategist", "coder")
    graph.add_edge("strategist", "engineer")
    #graph.add_edge("coder", "engineer")
    graph.add_edge("engineer", "evaluator")
    
    def should_continue(state: AgentState):
        return END if state["done"] else "analyze"
        
    graph.add_conditional_edges("evaluator", should_continue)
    app = graph.compile()
    
    initial_state = {
        "design_name": args.design,
        "max_iterations": args.iterations,
        "iteration": 1,
        "model": args.model,
        "verbose": args.verbose,
        "best_sfinal": float("-inf"),
        "best_tcl": "",
        "best_plan": {},
        "optimization_plan": {},
        "done": False,
        "messages": [],
        "pre_opt_summary_text": "",
        "post_opt_summary_text": "",
        "helper_thresholds": {},
        "helper_thresholds_text": "",
        "metrics_history": [],
        "metrics_summary_text": "",
        "metrics_delta": {},
        "issues_to_fix": [],
        "reference_guide_text": "",
        "plan_notes": "",
        "iteration_history": [],
    }
    
    print(f"Starting 5-Agent Pipeline for {args.design} ({args.iterations} iterations)")
    app.invoke(initial_state, {"recursion_limit": 100})
    print("Optimization Complete.")

if __name__ == "__main__":
    main()