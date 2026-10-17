"""Agent 2 schema-blueprint JSON parsing + bad-JSON halving retry."""

import json
import unittest
from unittest.mock import patch

import pandas as pd

from agents import agent_2


class TestLenientBlueprintParse(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(agent_2._parse_schema_blueprint_response('{"a": 1}'), {"a": 1})

    def test_trailing_comma_in_object_is_repaired(self):
        raw = '{"a": {"x": 1,}, "b": 2,}'
        self.assertEqual(agent_2._parse_schema_blueprint_response(raw), {"a": {"x": 1}, "b": 2})

    def test_trailing_comma_inside_fenced_block(self):
        raw = '```json\n{"a": [1, 2,],}\n```'
        self.assertEqual(agent_2._parse_schema_blueprint_response(raw), {"a": [1, 2]})

    def test_prose_wrapped_json_with_trailing_comma(self):
        raw = 'Here is the blueprint:\n{"col": {"intended_type": "float",}}\nDone.'
        self.assertEqual(
            agent_2._parse_schema_blueprint_response(raw), {"col": {"intended_type": "float"}}
        )

    def test_genuinely_broken_json_still_raises(self):
        with self.assertRaises(json.JSONDecodeError):
            agent_2._parse_schema_blueprint_response('{"a": 1 "b": 2}')  # missing comma, not trailing


class TestBadJsonPropagates(unittest.TestCase):
    """Unparseable JSON must surface as JSONDecodeError so the batch-halving retry fires."""

    def test_bad_json_stays_jsondecodeerror(self):
        df = pd.DataFrame({"c1": [1], "c2": [2]})
        raw_profile = {"columns": {c: {"dtype": "int64", "missing_rate_pct": 0.0,
                                       "unique_count": 1, "sample_values": [1]} for c in ("c1", "c2")}}
        with patch.object(agent_2, "chat_json",
                          side_effect=json.JSONDecodeError("Expecting ',' delimiter", "{}", 5)):
            with self.assertRaises(json.JSONDecodeError):
                agent_2._call_llm_for_schema_blueprint(
                    df, {"c1": "numeric", "c2": "numeric"}, raw_profile, ["c1", "c2"])

    def test_halving_retry_recovers_when_smaller_batches_parse(self):
        df = pd.DataFrame({"c1": [1], "c2": [2]})
        calls = {"n": 0}

        def fake_single_call(_df, _types, _profile, columns):
            calls["n"] += 1
            if len(columns) > 1:
                raise json.JSONDecodeError("Expecting ',' delimiter", "{}", 5)
            return {columns[0]: {"intended_type": "float", "semantic_tag": "categorical_label"}}

        with patch.object(agent_2, "_call_llm_for_schema_blueprint", side_effect=fake_single_call):
            merged = agent_2._call_llm_for_schema_blueprint_with_retry(
                df, {"c1": "numeric", "c2": "numeric"}, {"columns": {}}, ["c1", "c2"]
            )

        self.assertEqual(set(merged), {"c1", "c2"})
        self.assertGreaterEqual(calls["n"], 3)  # 1 failed full batch + 2 single-column retries


if __name__ == "__main__":
    unittest.main()
