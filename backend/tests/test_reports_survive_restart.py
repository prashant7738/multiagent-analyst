"""Reports, one-month files and two-part chat questions: regressions seen on the live site."""
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException
from PIL import Image

from agents.agent_1 import _analyze_column_distribution
from agents.agent_5 import ValidationLedger, _check_stats_numeric_sanity
from agents.analysis import distributions
from api.routes import reports as reports_routes
from api.services import chat_service, report_store, tickets
from api.services.job_manager import Job, JobManager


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


class TestStoredCharts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.charts = Path(self.tmp.name)
        (self.charts / "job-1").mkdir()
        buffer = BytesIO()
        Image.new("RGB", (40, 30), "#3a52c4").save(buffer, format="PNG")
        self.name = "job-1/a chart.png"
        (self.charts / self.name).write_bytes(buffer.getvalue())
        self.copies = report_store.pack_charts([self.name, "job-1/never-made.png"], self.charts)

    def _get(self, name, sig=None):
        jobs = {"job-1": Job(job_id="job-1", user_id="u1", state={report_store.CHARTS_KEY: self.copies})}
        return reports_routes.get_plot(
            name, sig=sig or tickets.issue(tickets.plot_scope(name), 60),
            settings=SimpleNamespace(charts_dir=self.charts), manager=SimpleNamespace(get_job=jobs.get))

    def test_a_chart_is_served_after_its_file_is_gone(self):
        (self.charts / self.name).unlink()
        response = self._get(self.name)
        self.assertEqual(response.media_type, "image/png")
        with Image.open(BytesIO(response.body)) as image:
            self.assertEqual((image.size, image.convert("RGB").getpixel((5, 5))), ((40, 30), (58, 82, 196)))

    def test_a_stored_chart_still_needs_its_signed_link(self):
        (self.charts / self.name).unlink()
        for sig in ("wrong", tickets.issue(tickets.plot_scope("job-1/other.png"), 60)):
            with self.assertRaises(HTTPException) as caught:
                self._get(self.name, sig)
            self.assertEqual(caught.exception.status_code, 401)

    def test_unknown_charts_are_not_found(self):
        for name in ("job-1/never-made.png", "job-2/x.png", "x.png"):
            with self.assertRaises(HTTPException) as caught:
                self._get(name)
            self.assertEqual(caught.exception.status_code, 404)

    def test_charts_made_in_chat_are_added_to_the_stored_ones(self):
        manager = JobManager()
        job = manager.create_job("sales.csv", "sales.csv", user_id="u1")
        job.state = {"report_path": "r.pdf", report_store.CHARTS_KEY: {"a": "1"}}
        manager.add_state(job.job_id, report_store.CHARTS_KEY, {"b": "2"})
        self.assertEqual(manager.get_job(job.job_id).state, {"report_path": "r.pdf", report_store.CHARTS_KEY: {"a": "1", "b": "2"}})


class TestChatCharts(unittest.TestCase):
    def test_a_finished_job_can_still_draw_a_chart_that_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            charts = Path(tmp) / "charts"
            table = Path(tmp) / "cleaned.csv"
            table.write_text("Item,Sales\nPen,10\nBag,90\n")
            job = Job(job_id="job-9", user_id="u1", state={
                "cleaned_csv_path": str(table),  # no cleaned_df: it is dropped when the run finishes
                "schema_blueprint": {c: {"analysis_allowed": True} for c in ("Item", "Sales")}})
            wanted = {"needs_new_chart": True, "chart_request": {"chart_type": "bar", "x_column": "Item", "y_column": "Sales"}}
            with patch.object(chat_service, "CHARTS_DIR", str(charts)):
                answer, chart, made = chat_service._apply_chart_request(job, "Here it is", wanted)
            self.assertTrue(made, answer)
            name = chart["url"].removeprefix("/plots/")
            job.state[report_store.CHARTS_KEY] = report_store.pack_charts([name], charts)
            (charts / name).unlink()
            response = reports_routes.get_plot(
                name, sig=tickets.issue(tickets.plot_scope(name), 60), settings=SimpleNamespace(charts_dir=charts),
                manager=SimpleNamespace(get_job={"job-9": job}.get))
            self.assertEqual(response.media_type, "image/png")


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
