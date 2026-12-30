"""Agent 4: runs the analyses in agents/analysis and picks the charts worth showing."""
import os
from collections.abc import Callable
from pathlib import Path

from agents.agent_1 import GraphState
from agents.analysis.business import analyze_business
from agents.analysis.chart_plan import _build_chart_plan
from agents.analysis.charts import _RUN_SUBDIR, _clear_chart_dir, _run_charts_dir
from agents.analysis.correlation import _correlation
from agents.analysis.distributions import (
    _category_distributions,
    _derived_metrics_charts,
    _descriptive_stats,
    _distribution_charts,
)
from agents.analysis.orders import (
    _avg_order_value_by_segment,
    _discount_and_margin_by_rep,
    _discount_vs_return_rate,
    _margin_by_category_over_time,
    _shipping_cost_by_region,
    _shipping_lead_time_analysis,
)
from agents.analysis.quality import (
    ANOMALY_IQR_MULTIPLIER,
    ANOMALY_Z_THRESHOLD,
    _apply_anomaly_quality_penalty,
    _check_formula_reconciliation,
    _check_temporal_logic,
    _detect_anomalies,
    _detect_data_quality_issues,
    _filter_broken_validation_rules,
)
from agents.analysis.rankings import _profit_breakdown_by_dimension, _top_bottom_rankings
from agents.analysis.sales import adds_to_sales
from agents.analysis.trends import _growth_rates, _regression_trends, _seasonality
from agents.chart_planner import build_chart_specs as _build_planner_specs
from agents.chart_spec import finalize_specs, validate_spec, wrap_legacy_candidate
from agents.rule_definitions import rule_manifest
from main import update_reliability

# Global cap on total charts across all families, applied by informativeness
# ranking rather than truncating whichever family happens to run last.
MAX_CHARTS_PER_REPORT = int(os.getenv("MAX_CHARTS_PER_REPORT", "16"))

# Each name is both the key in stats and the chart family that switches it on.
GENERAL_ANALYSES = (
    ("correlation", _correlation),
    ("growth_rates", _growth_rates),
    ("top_bottom", _top_bottom_rankings),
    ("seasonality", _seasonality),
)
GROUP_ANALYSES = (
    ("distributions", _category_distributions),
    ("regression", _regression_trends),
)
ORDER_ANALYSES = (
    ("profit_breakdown", _profit_breakdown_by_dimension),
    ("discount_return_rate", _discount_vs_return_rate),
    ("category_margin_trend", _margin_by_category_over_time),
    ("rep_discount_margin", _discount_and_margin_by_rep),
    ("segment_order_value", _avg_order_value_by_segment),
    ("region_shipping_cost", _shipping_cost_by_region),
    ("shipping_lead_time", _shipping_lead_time_analysis),
)


def _no_anomalies() -> dict:
    return {
        "z_threshold": ANOMALY_Z_THRESHOLD,
        "iqr_multiplier": ANOMALY_IQR_MULTIPLIER,
        "flagged_columns": 0,
        "total_flagged_values": 0,
        "unique_flagged_rows": 0,
        "unique_flagged_row_pct": 0.0,
        "prioritized_anomalies": [],
        "business_impact_total": 0.0,
        "rule_manifest": rule_manifest(),
    }


def _only_useful_with_sales(candidates: list[dict]) -> list[dict]:
    """Drop charts about columns (and their files) once there are real sales charts to show."""
    for candidate in candidates:
        if not adds_to_sales(candidate["family"]):
            Path(candidate["path"]).unlink(missing_ok=True)
    return [candidate for candidate in candidates if adds_to_sales(candidate["family"])]


def agent4_analysis(state: GraphState) -> GraphState:
    errors = state.get("errors", [])
    schema_blueprint = state.get("schema_blueprint", {})
    df = state.get("cleaned_df")

    if df is None:
        errors.append("Agent4: No cleaned_df in state. Agent 3 failed.")
        return {**state, "errors": errors}

    run_id = str(state.get("run_id") or "").strip()
    run_token = _RUN_SUBDIR.set(run_id) if run_id else None
    try:
        return _agent4_analysis_inner(state, errors, schema_blueprint, df)
    finally:
        if run_token is not None:
            _RUN_SUBDIR.reset(run_token)


def _agent4_analysis_inner(state: GraphState, errors: list, schema_blueprint, df) -> GraphState:
    _clear_chart_dir()

    print(f"[Agent 4] Starting analysis: {df.shape[0]} rows × {df.shape[1]} cols")

    business_results, business_charts = analyze_business(df, schema_blueprint)
    sales = business_results.get("sales")
    if sales and sales["source"]["kind"] == "column":
        # Rankings, growth and trends must talk about the same money as the sales figures.
        metadata = {**(schema_blueprint.get("__metadata__") or {}), "sales_amount_column": sales["amount_from"]}
        schema_blueprint = {**schema_blueprint, "__metadata__": metadata}

    chart_plan = _build_chart_plan(df, schema_blueprint)
    print(
        f"[Agent 4] Dataset type: {chart_plan['dataset_type']} | "
        f"numeric={len(chart_plan['numeric_columns'])} | "
        f"categorical={len(chart_plan['categorical_columns'])} | "
        f"time_axis={chart_plan['has_time_axis']}"
    )

    all_chart_candidates = []
    families = chart_plan["chart_families"]
    stats = {
        "chart_plan": chart_plan,
        **business_results,
        "descriptive": _descriptive_stats(df, schema_blueprint),
    }

    def run(analyses: tuple[tuple[str, Callable], ...]) -> None:
        for name, analysis in analyses:
            stats[name], candidates = analysis(df, schema_blueprint) if families[name] else ({}, [])
            all_chart_candidates.extend(candidates)
            print(f"[Agent 4] {name}: {f'{len(candidates)} charts' if stats[name] or candidates else 'skipped'}")

    run(GENERAL_ANALYSES)

    if families["anomalies"]:
        stats["anomalies"], stats["anomaly_summary"] = _detect_anomalies(df, schema_blueprint)
    else:
        stats["anomalies"], stats["anomaly_summary"] = {}, _no_anomalies()
    print(f"[Agent 4] anomalies: {stats['anomaly_summary']['unique_flagged_rows']} rows flagged")

    # Structural data-quality issues are computed independently of the
    # statistical anomaly pass so the two can penalize the score differently.
    stats["data_quality_issues"] = _filter_broken_validation_rules(
        _detect_data_quality_issues(df, schema_blueprint)
    )
    print(
        f"[Agent 4] Structural data-quality issues: "
        f"{stats['data_quality_issues']['data_quality_issue_rows']} rows "
        f"({stats['data_quality_issues']['data_quality_issue_row_pct']}%) across "
        f"{len(stats['data_quality_issues']['rules_checked'])} rule(s)"
    )

    # Temporal logic and formula reconciliation checks
    temporal_violations = _check_temporal_logic(df)
    if any(temporal_violations.get(k) for k in ["delivery_before_order", "ship_before_order", "delivery_before_ship"]):
        print(
            f"[Agent 4] Temporal integrity violations detected: "
            f"delivery_before_order={len(temporal_violations.get('delivery_before_order', []))} "
            f"ship_before_order={len(temporal_violations.get('ship_before_order', []))} "
            f"delivery_before_ship={len(temporal_violations.get('delivery_before_ship', []))}"
        )
        stats["temporal_violations"] = temporal_violations

    formula_reconciliations = _check_formula_reconciliation(df, schema_blueprint)
    if formula_reconciliations:
        mismatches = [k for k, v in formula_reconciliations.items() if not v.get("within_tolerance")]
        if mismatches:
            print(f"[Agent 4] Formula reconciliation mismatches: {mismatches}")
        stats["formula_reconciliation"] = formula_reconciliations

    run(GROUP_ANALYSES)
    if families["distribution_charts"]:
        all_chart_candidates.extend(_distribution_charts(df, schema_blueprint))
    if families["derived_metrics"]:
        all_chart_candidates.extend(_derived_metrics_charts(df))
    run(ORDER_ANALYSES)

    data_quality = _apply_anomaly_quality_penalty(
        state.get("data_quality"),
        stats.get("anomaly_summary", {}),
        stats.get("data_quality_issues", {}),
    )
    if data_quality is not None:
        print(
            f"[Agent 4] Quality score adjusted: "
            f"{data_quality.get('overall_quality_score_pre_anomaly')} -> {data_quality.get('overall_quality_score')} "
            f"(structural={data_quality.get('data_quality_issue_penalty')}, "
            f"statistical={data_quality.get('anomaly_quality_penalty')})"
        )
    # Rank all chart candidates across every family by informativeness score
    # and keep only the top MAX_CHARTS_PER_REPORT. Without this cap, a wide
    # dataset with many numeric/categorical columns produces dozens of charts
    # of wildly uneven value (e.g. a near-uniform category bar chart next to a
    # strong correlation heatmap), which buries the genuinely useful ones and
    # makes every report look the same regardless of what the data says.
    if sales:
        all_chart_candidates = _only_useful_with_sales(all_chart_candidates)
    ranked = sorted(all_chart_candidates, key=lambda c: c["score"], reverse=True)
    kept = ranked[:MAX_CHARTS_PER_REPORT]
    kept_paths = {c["path"] for c in kept}
    dropped = [c for c in all_chart_candidates if c["path"] not in kept_paths]
    for c in dropped:
        try:
            os.remove(c["path"])
        except OSError:
            pass
    # Preserve original generation order among the kept charts so the report
    # gallery still reads top-to-bottom the way the pipeline produced it,
    # rather than jumping around in score order.
    all_chart_paths = [c["path"] for c in all_chart_candidates if c["path"] in kept_paths]

    # ── Unified data-driven ChartSpec gallery ────────────────────────────────
    # Planner specs are computed straight from cleaned_df/schema/stats (domain-
    # free signal scoring); legacy agent_4 PNGs are wrapped so both kinds share
    # one priority-ranked gallery consumed by the report template.
    try:
        planner_specs = _build_planner_specs(df, schema_blueprint, stats)
    except Exception as exc:  # noqa: BLE001 — report still renders via legacy charts
        planner_specs = []
        errors.append(f"Agent4: chart planner failed, falling back to legacy charts: {exc}")

    if sales:
        planner_specs = [spec for spec in planner_specs if adds_to_sales(spec["family"])]

    legacy_specs = []
    for candidate in all_chart_candidates:
        if candidate.get("path") in kept_paths:
            wrapped = wrap_legacy_candidate(candidate)
            if wrapped:
                legacy_specs.append(wrapped)

    chart_specs = finalize_specs(business_charts + planner_specs + legacy_specs, cap=MAX_CHARTS_PER_REPORT)
    for spec_problems in (validate_spec(s) for s in chart_specs):
        for problem in spec_problems:
            errors.append(f"Agent4: invalid chart spec: {problem}")
    print(
        f"[Agent 4] Chart specs: {len(planner_specs)} planner + {len(legacy_specs)} legacy "
        f"-> {len(chart_specs)} final (cap={MAX_CHARTS_PER_REPORT})"
    )

    stats["chart_selection"] = {
        "candidates": all_chart_candidates,
        "kept_count": len(all_chart_paths),
        "dropped_count": len(dropped),
        "max_charts_per_report": MAX_CHARTS_PER_REPORT,
        "planner_specs": len(planner_specs),
        "final_specs": len(chart_specs),
    }
    print(
        f"[Agent 4] Chart selection: {len(all_chart_candidates)} candidates -> "
        f"kept {len(all_chart_paths)} (dropped {len(dropped)} low-informativeness charts)"
    )

    print(f"[Agent 4] Done — {len(all_chart_paths)} charts saved to {_run_charts_dir()}/")

    state_with_reliability = update_reliability(
        state,
        "agent4",
        0.9 if stats else 0.4,
        evidence=[f"stat_sections={len(stats)}", f"charts={len(all_chart_paths)}"],
        decision_readiness="ready" if stats else "blocked",
    )

    return {
        **state_with_reliability,
        "stats":        stats,
        "chart_paths":  all_chart_paths,
        "chart_specs":  chart_specs,
        "data_quality": data_quality if data_quality is not None else state.get("data_quality"),
        "errors":       errors,
    }
