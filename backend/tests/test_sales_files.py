"""Runs every file in tests/sales_files and compares with the known answers."""

import json
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from agents import agent_2, agent_3, agent_5
from agents.agent_1 import agent1_structural_profiler
from agents.analysis.sales import analyze_sales

FOLDER = Path(__file__).parent / "sales_files"
ANSWERS = json.loads((FOLDER / "answers.json").read_text(encoding="utf-8"))
every_file = pytest.mark.parametrize("answer", ANSWERS, ids=lambda a: a["file"])


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    @lru_cache(maxsize=None)
    def run(name: str) -> dict:
        cleaned = str(tmp_path_factory.mktemp("cleaned"))
        with patch.object(agent_2, "chat_json", side_effect=RuntimeError("LLM disabled in test")), \
                patch.object(agent_3, "CLEANED_DIR", cleaned):
            state = {"csv_path": str(FOLDER / name), "errors": [], "run_id": "run-1"}
            for step in (agent1_structural_profiler, agent_2.agent2_semantic_tagger, agent_3.agent3_preprocessor,
                         agent_5.agent5_output_validator):
                state = {**state, **step(state)}
        return state
    return run


@every_file
def test_column_totals(answer, result):
    frame = result(answer["file"])["cleaned_df"]
    found = {c: round(float(pd.to_numeric(frame[c]).sum()), 2) for c in answer["column_totals"]}
    assert found == {c: round(t, 2) for c, t in answer["column_totals"].items()}


@every_file
def test_the_app_confirms_its_own_totals(answer, result):
    checked = result(answer["file"])["validation_report"]["source_totals"]
    assert checked["status"] in {"match", "explained"}, checked


@every_file
def test_dates(answer, result):
    dates = pd.to_datetime(result(answer["file"])["cleaned_df"][answer["date_column"]])
    assert dates.notna().all()
    assert sorted(set(dates.dt.strftime("%Y-%m-%d"))) == sorted(answer["by_day"])


def sales_of(state: dict) -> dict:
    return analyze_sales(state["cleaned_df"], state["schema_blueprint"])


@every_file
def test_total_sales_and_refunds(answer, result):
    sales = sales_of(result(answer["file"]))
    assert (sales["total"], sales["refunds"]) == (answer["sales_total"], answer["refund_total"]), sales["amount_from"]


@every_file
def test_sales_by_day(answer, result):
    sales = sales_of(result(answer["file"]))
    assert {day["date"]: day["total"] for day in sales["by_day"]} == {d: round(t, 2) for d, t in answer["by_day"].items()}


@every_file
def test_best_seller_and_payment_types(answer, result):
    sales = sales_of(result(answer["file"]))
    best = sales["items"][0]["name"] if sales["items"] else None
    assert best == (answer["top_item"].strip() if answer["top_item"] else None)
    assert {p["name"]: p["total"] for p in sales["payments"]} == (answer["by_payment"] or {})
