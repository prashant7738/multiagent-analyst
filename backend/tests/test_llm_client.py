"""OpenAI client wrapper: JSON mode, unsupported-parameter fallback, per-user key override."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
from openai import BadRequestError

from agents import llm_client
from api.services.request_context import set_api_key_overrides


def _response(content, finish="stop"):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish)])


def _bad_request(message):
    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return BadRequestError(message, response=httpx.Response(400, request=request), body=None)


class TestChatJson(unittest.TestCase):
    def setUp(self):
        llm_client._unsupported_params.clear()
        set_api_key_overrides(None)
        self.addCleanup(llm_client._unsupported_params.clear)
        self.addCleanup(set_api_key_overrides, None)

    def _client(self, *side_effects):
        client = MagicMock()
        client.chat.completions.create.side_effect = list(side_effects)
        return client

    def test_returns_parsed_json_and_requests_json_mode(self):
        client = self._client(_response('{"a": 1}'))
        with patch.object(llm_client, "get_openai_client", return_value=client):
            out = llm_client.chat_json(system_prompt="s", user_content="u", max_tokens=50)
        self.assertEqual(out, {"a": 1})
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], llm_client.OPENAI_MODEL)
        self.assertEqual(kwargs["response_format"], {"type": "json_object"})
        self.assertEqual(kwargs["max_completion_tokens"], 50)

    def test_drops_parameter_the_model_rejects_and_remembers_it(self):
        client = self._client(
            _bad_request("Unsupported value: 'temperature' does not support 0.2 with this model."),
            _response('{"ok": true}'),
            _response('{"ok": true}'),
        )
        with patch.object(llm_client, "get_openai_client", return_value=client):
            llm_client.chat_json(system_prompt="s", user_content="u", max_tokens=50, temperature=0.2)
            llm_client.chat_json(system_prompt="s", user_content="u", max_tokens=50, temperature=0.2)
        calls = client.chat.completions.create.call_args_list
        self.assertIn("temperature", calls[0].kwargs)
        self.assertNotIn("temperature", calls[1].kwargs)
        self.assertNotIn("temperature", calls[2].kwargs)

    def test_unparseable_reply_raises_jsondecodeerror(self):
        client = self._client(_response('{"a": 1 "b": 2}', finish="length"))
        with patch.object(llm_client, "get_openai_client", return_value=client):
            with self.assertRaises(json.JSONDecodeError):
                llm_client.chat_json(system_prompt="s", user_content="u", max_tokens=5)

    def test_user_override_key_builds_fresh_client_and_is_not_cached(self):
        set_api_key_overrides({"openai": "sk-user"})
        with patch.object(llm_client, "_make_client", return_value="user-client") as make:
            self.assertEqual(llm_client.get_openai_client(), "user-client")
        make.assert_called_once_with("sk-user")
        self.assertIsNone(llm_client._client)

    def test_missing_key_raises_controlled_error(self):
        with patch.dict(llm_client.os.environ, {"OPENAI_API_KEY": ""}), \
             patch.object(llm_client, "_client", None):
            with self.assertRaises(RuntimeError):
                llm_client.get_openai_client()


class TestEmbedBatch(unittest.TestCase):
    def test_orders_by_index_and_requests_configured_dimensions(self):
        client = MagicMock()
        client.embeddings.create.return_value = SimpleNamespace(data=[
            SimpleNamespace(index=1, embedding=[2.0]),
            SimpleNamespace(index=0, embedding=[1.0]),
        ])
        with patch.object(llm_client, "get_openai_client", return_value=client):
            out = llm_client.embed_batch(["a", "b"])
        self.assertEqual(out, [[1.0], [2.0]])
        kwargs = client.embeddings.create.call_args.kwargs
        self.assertEqual(kwargs["dimensions"], llm_client.OPENAI_EMBEDDING_DIM)


if __name__ == "__main__":
    unittest.main()
