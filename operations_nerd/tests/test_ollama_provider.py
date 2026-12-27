"""Ollama provider checks against a fake HTTP server on loopback; no model needed."""
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentic import chat, config, llm, ollama_llm as provider
from agentic.operations import apply_each, REF_PATTERN
from agentic.spec import empty_spec


def answer(**changes):
    data = {"model": provider.DEFAULT_MODEL, "done": True, "done_reason": "stop",
            "message": {"role": "assistant", "content": '{"reply":"Review first","operations":[]}'},
            "prompt_eval_count": 12, "eval_count": 8}
    data.update(changes)
    return data


class FakeOllama(BaseHTTPRequestHandler):
    status, body, requests, delay = 200, b"", [], 0

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append((self.path, dict(self.headers), payload))
        if self.delay:
            time.sleep(self.delay)
            return      # the client has given up by now
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


class OllamaProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        # A dead proxy proves that requests ignore the proxy environment.
        self.settings = patch.dict(os.environ, {"LLM_PROVIDER": "ollama", "OLLAMA_BASE_URL": self.url,
            "OLLAMA_MODEL": "", "OLLAMA_NUM_CTX": "",
            "OLLAMA_TIMEOUT_SECONDS": "", "OLLAMA_KEEP_ALIVE": "", "HTTP_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": ""})
        self.settings.start()
        self.reply(200, answer())
        FakeOllama.requests, FakeOllama.delay = [], 0

    def tearDown(self):
        self.settings.stop()

    def reply(self, status, body):
        FakeOllama.status = status
        FakeOllama.body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def call(self):
        return llm.call_structured("Fictional system", [{"role": "user", "content": "Fictional input"}],
                                   chat.RESPONSE_SCHEMA)

    def assert_fails(self, pattern):
        with self.assertRaisesRegex(llm.LLMError, pattern):
            self.call()

    def test_request_and_result(self):
        result = self.call()
        self.assertEqual((result.model, result.input_tokens, result.output_tokens), (provider.DEFAULT_MODEL, 12, 8))
        self.assertEqual(json.loads(result.text)["operations"], [])
        path, headers, payload = FakeOllama.requests[0]
        self.assertEqual(path, "/api/chat")
        self.assertNotIn("authorization", {name.lower() for name in headers})
        self.assertEqual(payload["model"], "ministral-3:8b-instruct-2512-q4_K_M")
        self.assertEqual([m["role"] for m in payload["messages"]], ["system", "user"])
        self.assertEqual(payload["format"], provider._ollama_schema(chat.RESPONSE_SCHEMA))
        self.assertEqual((payload["keep_alive"], payload["options"]["temperature"]), ("30m", 0))
        self.assertEqual((payload["stream"], payload["truncate"], payload["shift"]), (False, False, False))
        self.assertEqual(payload["options"]["num_ctx"], 16384)

    def test_a_new_entity_type_must_have_a_ref(self):
        def create(schema):
            options = schema["properties"]["operations"]["items"]["anyOf"]
            return next(o for o in options if o["properties"]["op"]["const"] == "create_entity_type")

        self.call()
        sent = create(FakeOllama.requests[0][2]["format"])
        self.assertIn("ref", sent["required"])
        self.assertEqual(sent["properties"]["ref"]["type"], "string")
        self.assertEqual(sent["properties"]["ref"]["pattern"], REF_PATTERN)
        # Other providers and the validator still treat it as optional.
        self.assertNotIn("ref", create(provider.typed_schema(chat.RESPONSE_SCHEMA))["required"])
        self.assertEqual(apply_each(empty_spec("x"), [{"op": "create_entity_type", "label": "Dog"}])["rejected"], [])

    def test_new_fields_are_optional_but_existing_ones_can_be_made_required(self):
        def properties(schema, name):
            options = schema["properties"]["operations"]["items"]["anyOf"]
            return next(o for o in options if o["properties"]["op"]["const"] == name)["properties"]

        self.call()
        sent = FakeOllama.requests[0][2]["format"]
        self.assertNotIn("required", properties(sent, "add_field"))
        self.assertIn("required", properties(sent, "update_field"))
        # Only Ollama's copy loses it.
        self.assertIn("required", properties(provider.typed_schema(chat.RESPONSE_SCHEMA), "add_field"))

    def test_keep_alive_comes_from_env(self):
        for raw, sent in (("10m", "10m"), ("1h30m", "1h30m"), (" 45s ", "45s"), ("300", 300), ("0", 0), ("-1", -1)):
            with patch.dict(os.environ, {"OLLAMA_KEEP_ALIVE": raw}):
                self.call()
            self.assertEqual(FakeOllama.requests[-1][2]["keep_alive"], sent, raw)
        FakeOllama.requests = []
        for raw in ("forever", "-2", "-5m", "1.5h", "30 m", "0m", "007"):
            with patch.dict(os.environ, {"OLLAMA_KEEP_ALIVE": raw}):
                self.assert_fails("OLLAMA_KEEP_ALIVE")
        self.assertEqual(FakeOllama.requests, [])

    def test_timing_breakdown_is_reported_in_milliseconds(self):
        self.reply(200, answer(load_duration=2_500_000_000, prompt_eval_duration=1_000_000, eval_duration=7_999_999))
        result = self.call()
        self.assertEqual((result.load_ms, result.prompt_ms, result.generation_ms), (2500, 1, 7))
        self.reply(200, answer(load_duration="slow", eval_duration=-1))
        result = self.call()
        self.assertEqual((result.load_ms, result.prompt_ms, result.generation_ms), (None, None, None))

    def test_page_wait_outlasts_both_model_calls(self):
        self.assertEqual(chat.client_timeout_ms(), (2 * (180 + 45) + 30) * 1000)
        with patch.dict(os.environ, {"OLLAMA_TIMEOUT_SECONDS": "600"}):
            self.assertGreater(chat.client_timeout_ms(), 2 * 600 * 1000)
        with patch.dict(os.environ, {"OLLAMA_TIMEOUT_SECONDS": "1"}):
            self.assertEqual(chat.client_timeout_ms(), (2 * 46 + 30) * 1000)
        with patch.dict(os.environ, {"OLLAMA_TIMEOUT_SECONDS": "9999999"}):
            self.assertEqual(chat.client_timeout_ms(), 2**31 - 1)
        for settings in ({"OLLAMA_TIMEOUT_SECONDS": "soon"}, {"LLM_PROVIDER": "gemini"}, {"LLM_PROVIDER": "nope"}):
            with patch.dict(os.environ, settings):
                self.assertEqual(chat.client_timeout_ms(), 120000, settings)

    def test_model_and_context_come_from_env(self):
        with patch.dict(os.environ, {"OLLAMA_MODEL": "other:7b", "OLLAMA_NUM_CTX": "32768"}):
            self.call()
        payload = FakeOllama.requests[0][2]
        self.assertEqual((payload["model"], payload["options"]["num_ctx"]), ("other:7b", 32768))

    def test_missing_model_says_how_to_get_it(self):
        self.reply(404, {"error": f"model '{provider.DEFAULT_MODEL}' not found"})
        self.assert_fails("was not found; run: ollama pull ministral-3")

    def test_not_running_says_so(self):
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))       # bound but not listening: the connection fails
            with patch.dict(os.environ, {"OLLAMA_BASE_URL": f"http://127.0.0.1:{unused.getsockname()[1]}"}):
                self.assert_fails("Ollama is not running at .*ollama serve")

    def test_other_http_errors_do_not_echo_the_body(self):
        self.reply(500, {"error": "private-business-data"})
        with self.assertRaises(llm.LLMError) as caught:
            self.call()
        self.assertIn("HTTP 500", str(caught.exception))
        self.assertIn("OLLAMA_NUM_CTX", str(caught.exception))
        self.assertNotIn("private-business-data", str(caught.exception))

    def test_incomplete_and_malformed_answers_fail_safely(self):
        for body in (answer(done_reason="length"), answer(done=False), answer(message={"content": "not json"}),
                     answer(message={"content": "[]"}), answer(message={}), [], b"not json",
                     b"x" * (provider.MAX_RESPONSE_BYTES + 1)):
            self.reply(200, body)
            self.assert_fails("Ollama")

    def test_only_loopback_urls_are_accepted(self):
        for url in ("http://127.0.0.1:11434", "http://127.0.0.1:11434/", "http://localhost:11434", "http://[::1]:11434"):
            with patch.dict(os.environ, {"OLLAMA_BASE_URL": url}):
                self.assertEqual(provider.get_base_url(), url.rstrip("/"))
        for url in ("http://example.com:11434", "http://192.168.1.5:11434", "http://0.0.0.0:11434",
                    "http://127.0.0.1.example.com", "https://127.0.0.1:11434", "http://name:secret@127.0.0.1:11434",
                    "http://127.0.0.1:11434/path", "http://127.0.0.1:11434?x=1", "http://127.0.0.1:port",
                    "127.0.0.1:11434"):
            with patch.dict(os.environ, {"OLLAMA_BASE_URL": url}), patch.object(provider.httpx, "Client") as client:
                with self.assertRaises(llm.LLMError, msg=url):
                    self.call()
                client.assert_not_called()

    def test_cloud_models_are_refused_before_any_request(self):
        for model in ("gpt-oss:cloud", "gpt-oss:120b-cloud", "library/qwen3:480b-CLOUD",
                      "registry.local:5000/team/model:cloud"):
            with patch.dict(os.environ, {"OLLAMA_MODEL": model}):
                self.assert_fails("cloud model")
        self.assertEqual(FakeOllama.requests, [])
        for model in ("cloud-helper:7b", "my-cloud", "model:cloudy", "registry.local:5000/team/model"):
            with patch.dict(os.environ, {"OLLAMA_MODEL": model}):
                self.assertEqual(provider.get_model(), model)

    def test_read_timeout_is_configurable_and_reported(self):
        self.assertEqual(provider.get_timeout_seconds(), 180)
        FakeOllama.delay = 2
        with patch.dict(os.environ, {"OLLAMA_TIMEOUT_SECONDS": "1"}):
            self.assert_fails("did not answer within 1 seconds.*OLLAMA_TIMEOUT_SECONDS")

    def test_bad_settings_are_rejected(self):
        for name, value in (("OLLAMA_NUM_CTX", "0"), ("OLLAMA_KEEP_ALIVE", "soon"), ("OLLAMA_NUM_CTX", "8k"), ("OLLAMA_MODEL", "bad model"),
                            ("OLLAMA_TIMEOUT_SECONDS", "0"), ("OLLAMA_TIMEOUT_SECONDS", "1.5")):
            with patch.dict(os.environ, {name: value}):
                self.assert_fails(name)
        self.assertEqual(FakeOllama.requests, [])

    def test_no_key_is_needed_and_gemini_stays_the_default(self):
        production = {"APP_ENV": "production", "SESSION_SECRET": "s" * 40, "CONFIG_AGENT_ENABLED": ""}
        with patch.dict(os.environ, production):
            self.assertIsNone(llm.required_key_env())
            self.assertEqual(config.check_environment(), [])
            with patch.dict(os.environ, {"OLLAMA_BASE_URL": "http://example.com"}):
                self.assertTrue(any("OLLAMA_BASE_URL" in p for p in config.check_environment()))
            with patch.dict(os.environ, {"OLLAMA_KEEP_ALIVE": "soon"}):
                self.assertTrue(any("OLLAMA_KEEP_ALIVE" in p for p in config.check_environment()))
        with patch.dict(os.environ, {"LLM_PROVIDER": ""}):
            self.assertEqual(llm.get_provider(), "gemini")


if __name__ == "__main__":
    unittest.main()
