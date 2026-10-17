import json
import unittest
from unittest.mock import patch

import pandas as pd

from agents import agent_2


def _fake_chat_json(calls):
    def fake(**kwargs):
        calls.append(kwargs)
        payload = kwargs["user_content"].split("Produce schema blueprint for these columns:\n", 1)[1]
        blueprint = {}
        for column in json.loads(payload):
            inferred_type = column["inferred_type"]
            blueprint[column["name"]] = {
                "intended_type": "float" if inferred_type == "numeric" else inferred_type,
                "semantic_tag": "categorical_label",
                "is_identifier": False,
                "scaling_allowed": inferred_type == "numeric",
                "imputation_strategy": "median" if inferred_type == "numeric" else "mode",
                "null_policy": {
                    "action": "impute_median" if inferred_type == "numeric" else "impute_mode",
                    "threshold_pct": 20.0,
                    "reason": "fake LLM response for batching test",
                },
                "notes": "fake LLM response for batching test",
            }
        return blueprint
    return fake


def _profile(df):
    return {
        "shape": {"rows": len(df), "cols": df.shape[1]},
        "columns": {
            name: {
                "dtype": "object",
                "missing_rate_pct": 0.0,
                "unique_count": len(df),
                "sample_values": list(df[name].head(3)),
            }
            for name in df.columns
        },
        "duplicate_rows": 0,
        "total_missing": 0,
        "overall_missing_rate_pct": 0.0,
    }


class TestAgent2Chunking(unittest.TestCase):
    def setUp(self):
        """The persistent on-disk schema cache must never satisfy a test
        that asserts actual LLM-call behaviour."""
        load_patch = patch.object(agent_2, "_load_schema_cache", return_value=None)
        load_patch.start()
        self.addCleanup(load_patch.stop)
        save_patch = patch.object(agent_2, "_save_schema_cache", lambda *args, **kwargs: None)
        save_patch.start()
        self.addCleanup(save_patch.stop)

    def test_agent2_chunks_large_column_sets_across_multiple_concurrent_llm_calls(self):
        df = pd.DataFrame({f"column_{i}": [f"value_{i}", f"value_{i + 1}"] for i in range(53)})
        state = {"_df_cache": df, "raw_profile": _profile(df), "errors": []}
        calls = []

        with patch.object(agent_2, "chat_json", side_effect=_fake_chat_json(calls)):
            result = agent_2.agent2_semantic_tagger(state)

        self.assertGreater(len(calls), 1)
        self.assertEqual(len(result["schema_blueprint"]), 53)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["schema_blueprint"]["__metadata__"]["tagging_source"], "llm")

    def test_agent2_falls_back_to_heuristics_when_llm_fails(self):
        df = pd.DataFrame({"customer_id": ["c-1", "c-2"]})
        state = {"_df_cache": df, "raw_profile": _profile(df), "errors": []}

        with patch.object(agent_2, "chat_json", side_effect=RuntimeError("OPENAI_API_KEY is not set")):
            result = agent_2.agent2_semantic_tagger(state)

        metadata = result["schema_blueprint"]["__metadata__"]
        self.assertEqual(metadata["tagging_source"], "fallback")
        self.assertIn("OPENAI_API_KEY", metadata["tagging_error"])
        self.assertIn("customer_id", result["schema_blueprint"])

    def test_batches_report_usage_from_worker_threads(self):
        df = pd.DataFrame({f"c{i}": ["a", "b"] for i in range(30)})
        state = {"_df_cache": df, "raw_profile": _profile(df), "errors": []}
        calls = []

        def fake(**kwargs):
            from agents.key_indicator import record
            record("Agent 2", "OpenAI", key="k", purpose="schema blueprint", model="gpt-6-luna")
            return _fake_chat_json(calls)(**kwargs)

        with patch.object(agent_2, "chat_json", side_effect=fake):
            result = agent_2.agent2_semantic_tagger(state)

        usage = result["api_key_usage"]["agent2"]
        self.assertTrue(usage["uses_api"])
        self.assertEqual(usage["providers"][0]["provider"], "OpenAI")


if __name__ == "__main__":
    unittest.main()
