"""Reports, one-month files and two-part chat questions: regressions seen on the live site."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException

from agents.agent_1 import _analyze_column_distribution
from agents.agent_5 import ValidationLedger, _check_stats_numeric_sanity
from agents.analysis import distributions
from api.routes import reports as reports_routes
from api.services import chat_service, report_store
from api.services.job_manager import Job


class TestOneMonthFile(unittest.TestCase):
    def test_columns_that_never_vary_do_not_fail_validation(self):
        df = pd.DataFrame({"Date_month": [3] * 10, "Amount": range(10)})
        with patch.object(distributions, "_numeric_cols", return_value=list(df.columns)):
            stats = distributions._descriptive_stats(df, {})
        ledger = ValidationLedger()
        _check_stats_numeric_sanity({"stats": {"descriptive": stats}}, ledger)
        self.assertEqual(ledger.checks["stats_numeric_sanity"]["status"], "pass")

    def test_undefined_skew_becomes_zero(self):
        for values in ([3.0] * 10, [3.0]):
            with patch.object(distributions, "_numeric_cols", return_value=["x"]):
                stats = distributions._descriptive_stats(pd.DataFrame({"x": values}), {})["x"]
            self.assertEqual((stats["skewness"], stats["kurtosis"], stats["std"]), (0.0, 0.0, 0.0))

    def test_profile_of_a_constant_column_is_finite(self):
        with patch.object(pd.Series, "skew", return_value=float("nan")):
            self.assertEqual(_analyze_column_distribution(pd.Series([3.0] * 10))["skewness"], 0.0)


class TestStoredReport(unittest.TestCase):
    def _download(self, state, fmt="html"):
        job = Job(job_id="job-123456", user_id="u1", state=state)
        return reports_routes.download_report(
            job.job_id, format=fmt, settings=SimpleNamespace(backend_dir=Path("/nonexistent")),
            manager=SimpleNamespace(get_job=lambda _id: job), user=SimpleNamespace(user_id="u1"),
        )

    def test_archive_restores_the_exact_html_without_storing_the_chart_library(self):
        library = report_store._echarts_source()
        html = f"<html><script>{library}</script><p>98,130.00 रु</p></html>"
        archive = report_store.pack(html)
        self.assertLess(len(archive), 1000)
        self.assertEqual(report_store.unpack(archive), html)

    def test_damaged_archive_is_treated_as_missing(self):
        self.assertIsNone(report_store.unpack("not an archive"))
        self.assertIsNone(report_store.unpack(None))

    def test_pack_file_reads_the_html_beside_a_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "r.html").write_text("<p>hi</p>", encoding="utf-8")
            self.assertEqual(report_store.unpack(report_store.pack_file("r.pdf", Path(tmp))), "<p>hi</p>")

    def test_download_works_after_the_files_are_gone(self):
        state = {"report_path": "outputs/r.pdf", report_store.ARCHIVE_KEY: report_store.pack("<p>hi</p>")}
        self.assertEqual(self._download(state).body, b"<p>hi</p>")
        pdf = self._download(state, "pdf")
        if reports_routes.HAS_WEASYPRINT:
            self.assertEqual(pdf.media_type, "application/pdf")
            self.assertTrue(pdf.body.startswith(b"%PDF"))

    def test_missing_reports_say_why(self):
        for state, words in (({}, "checks did not pass"), ({"report_path": "r.pdf"}, "Upload the file again")):
            with self.assertRaises(HTTPException) as caught:
                self._download(state)
            self.assertIn(words, caught.exception.detail)


class TestTwoPartQuestions(unittest.TestCase):
    SALES = "Total sales were 98,130.00. " + "x" * 400 + " The best seller by money was School Bag."

    def test_final_answer_sees_the_whole_sales_fact(self):
        with patch.object(chat_service, "_call_llm_json", return_value={"answer": "ok"}) as call:
            chat_service._call_llm_for_query_answer(
                "Cash total and best seller?", {"result": 1},
                {"facts": [{"doc_type": "sales", "doc_text": self.SALES}]}, [])
        self.assertIn("School Bag", call.call_args.kwargs["user_content"])

    def _ask(self, llm_out, outcomes):
        with patch.object(chat_service, "run_data_query", side_effect=outcomes) as run, \
             patch.object(chat_service, "_call_llm_for_query_answer", return_value={"answer": "done"}) as phrase:
            answer, _ = chat_service._apply_data_query(
                Job(job_id="j"), "q", "wait", "openai", llm_out, {}, [])
        return answer, run, phrase

    def test_each_part_gets_its_own_query(self):
        queries = [{"operation": "count"}, {"operation": "sum", "column": "a"}]
        answer, run, phrase = self._ask(
            {"needs_data_query": True, "data_query": None, "data_queries": queries},
            [(True, {"result": 1}), (False, "no such column")])
        self.assertEqual((answer, run.call_count), ("done", 2))
        results = phrase.call_args.args[1]
        self.assertEqual(results[0], {"result": 1})
        self.assertEqual(results[1]["error"], "no such column")

    def test_single_query_and_limit(self):
        _, run, phrase = self._ask({"needs_data_query": True, "data_query": {"operation": "count"}},
                                   [(True, {"result": 1})])
        self.assertEqual(phrase.call_args.args[1], {"result": 1})
        _, run, _ = self._ask({"needs_data_query": True, "data_queries": [{"operation": "count"}] * 9},
                              [(True, {"result": 1})] * 9)
        self.assertEqual(run.call_count, chat_service.MAX_QUERIES_PER_QUESTION)


if __name__ == "__main__":
    unittest.main()
