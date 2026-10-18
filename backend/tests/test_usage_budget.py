"""LLM spend caps: per-user monthly and global daily budgets."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from agents import llm_client
from api.services import usage_budget
from api.services.request_context import set_api_key_overrides, set_current_user_id


def _settings(user_cap=1.0, global_cap=1.0):
    return SimpleNamespace(
        database_url=None,
        llm_user_monthly_budget_usd=user_cap,
        llm_global_daily_budget_usd=global_cap,
        llm_price_input_per_1m=1.0,
        llm_price_output_per_1m=4.0,
        llm_price_embedding_per_1m=0.02,
    )


class TestUsageBudget(unittest.TestCase):
    def setUp(self):
        usage_budget._store = usage_budget._MemoryStore()
        set_api_key_overrides(None)
        set_current_user_id("alice")
        self.addCleanup(setattr, usage_budget, "_store", None)
        self.addCleanup(set_api_key_overrides, None)
        self.addCleanup(set_current_user_id, None)

    def _patch_settings(self, **kwargs):
        patcher = patch("api.config.get_settings", return_value=_settings(**kwargs))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cost_estimate_uses_configured_prices(self):
        self._patch_settings()
        self.assertAlmostEqual(usage_budget.estimate_cost("m", 1_000_000, 1_000_000), 5.0)
        self.assertAlmostEqual(usage_budget.estimate_cost("text-embedding-3-small", 1_000_000, 0), 0.02)

    def test_user_blocked_after_monthly_cap(self):
        self._patch_settings(global_cap=100)
        usage_budget.check_budget()
        usage_budget.record_usage("m", 250_000, 187_500)  # $0.25 + $0.75
        with self.assertRaises(usage_budget.BudgetExceededError) as ctx:
            usage_budget.check_budget()
        self.assertEqual(ctx.exception.scope, "user_monthly")

    def test_other_user_unaffected_by_monthly_cap(self):
        self._patch_settings(global_cap=100)
        usage_budget.record_usage("m", 1_000_000, 0)
        set_current_user_id("bob")
        usage_budget.check_budget()

    def test_global_daily_cap_blocks_everyone(self):
        self._patch_settings(user_cap=100)
        usage_budget.record_usage("m", 1_000_000, 0)
        set_current_user_id("bob")
        with self.assertRaises(usage_budget.BudgetExceededError) as ctx:
            usage_budget.check_budget()
        self.assertEqual(ctx.exception.scope, "global_daily")

    def test_own_key_is_neither_limited_nor_counted(self):
        self._patch_settings()
        set_api_key_overrides({"openai": "sk-own"})
        self.assertEqual(usage_budget.record_usage("m", 5_000_000, 5_000_000), 0.0)
        usage_budget.check_budget()
        set_api_key_overrides(None)
        usage_budget.check_budget()

    def test_zero_cap_disables_limit(self):
        self._patch_settings(user_cap=0, global_cap=0)
        usage_budget.record_usage("m", 10_000_000, 10_000_000)
        usage_budget.check_budget()

    def test_chat_json_checks_then_records_spend(self):
        self._patch_settings(global_cap=100)
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"a": 1}'), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=0),
        )
        client = MagicMock()
        client.chat.completions.create.return_value = response
        with patch.object(llm_client, "get_openai_client", return_value=client):
            llm_client.chat_json(system_prompt="s", user_content="u", max_tokens=5)
            with self.assertRaises(usage_budget.BudgetExceededError):
                llm_client.chat_json(system_prompt="s", user_content="u", max_tokens=5)
        self.assertEqual(client.chat.completions.create.call_count, 1)


if __name__ == "__main__":
    unittest.main()
