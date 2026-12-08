"""Hardening regression tests for smart_search.py (V-03 .. V-09).

Standard library unittest only; no new dependencies. Every network test runs
against 127.0.0.1 loopback (ThreadingHTTPServer) or is fully mocked, so the
suite works offline and never touches a real search backend.
"""
import contextlib
import json
import sys
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

try:  # dify_plugin only exists inside the Dify runtime; stub it for import
    import dify_plugin  # noqa: F401
    from dify_plugin import ToolProvider  # noqa: F401
    from dify_plugin.errors.tool import (  # noqa: F401
        ToolProviderCredentialValidationError,
    )
except ImportError:
    def _mk_json_msg(self, data):
        return ("json", data)

    def _mk_text_msg(self, text):
        return ("text", text)

    class _FakeMessage:
        def __init__(self, content=None):
            self.content = content

    class _FakeToolProvider:
        pass

    class _FakeValidationError(Exception):
        pass

    _dp = types.ModuleType("dify_plugin")
    _dp.Tool = type(
        "Tool",
        (),
        {"create_json_message": _mk_json_msg, "create_text_message": _mk_text_msg},
    )
    _dp.ToolProvider = _FakeToolProvider
    _ent = types.ModuleType("dify_plugin.entities")
    _msg = types.ModuleType("dify_plugin.entities.model.message")
    _msg.SystemPromptMessage = _FakeMessage
    _msg.UserPromptMessage = _FakeMessage
    _tool_ent = types.ModuleType("dify_plugin.entities.tool")
    _tool_ent.ToolInvokeMessage = type("ToolInvokeMessage", (), {})
    _errors = types.ModuleType("dify_plugin.errors")
    _errors_tool = types.ModuleType("dify_plugin.errors.tool")
    _errors_tool.ToolProviderCredentialValidationError = _FakeValidationError
    _dp.entities = _ent
    _ent.model = types.ModuleType("dify_plugin.entities.model")
    _ent.model.message = _msg
    _ent.tool = _tool_ent
    _dp.errors = _errors
    _errors.tool = _errors_tool
    sys.modules["dify_plugin"] = _dp
    sys.modules["dify_plugin.entities"] = _ent
    sys.modules["dify_plugin.entities.model"] = _ent.model
    sys.modules["dify_plugin.entities.model.message"] = _msg
    sys.modules["dify_plugin.entities.tool"] = _tool_ent
    sys.modules["dify_plugin.errors"] = _errors
    sys.modules["dify_plugin.errors.tool"] = _errors_tool

import smart_search  # noqa: E402
from provider import smart_search_full as provider_module  # noqa: E402

SST = smart_search.SmartSearchTool
ValidationError = provider_module.ToolProviderCredentialValidationError

_BACKEND_METHODS = ("_deepseek", "_serper", "_serpapi", "_google", "_bing", "_searxng")


class _FakeResponse:
    """Minimal requests.Response stand-in for mocked transport layers."""

    def __init__(self, status=200, headers=None, text="", payload=None):
        self.status_code = status
        self.headers = headers or {}
        self.text = text
        self.encoding = "utf-8"
        self._payload = payload
        self.closed = False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise smart_search.requests.HTTPError(
                f"HTTP {self.status_code}", response=self
            )

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        data = self.text.encode("utf-8")
        for start in range(0, len(data), chunk_size):
            yield data[start : start + chunk_size]

    def close(self):
        self.closed = True


def _hit(url, title="t", snippet="s"):
    return {"title": title, "snippet": snippet, "url": url}


# --------------------------------------------------------------------------
# V-03: output sources are restricted to URLs actually retrieved
# --------------------------------------------------------------------------

class TestSummarizeSourceWhitelist(unittest.TestCase):
    REAL = "https://real.example/page"
    FAKE = "https://attacker.example/claim"

    def setUp(self):
        self.tool = SST.__new__(SST)
        self.nonce = SST._nonce()
        self.collected = [(1, "q", "Fake", [_hit(self.REAL)])]

    def _summarize(self, payload):
        reply = json.dumps(payload)
        with mock.patch.object(SST, "_llm", lambda _self, m, s, u: reply):
            return self.tool._summarize({}, "q?", self.collected, [], self.nonce)

    def test_real_sources_kept_and_fabricated_sources_dropped(self):
        out = self._summarize(
            {
                "supporting": [
                    {"point": "real", "sources": [self.REAL]},
                    {"point": "fake", "sources": [self.FAKE]},
                    {"point": "mixed", "sources": [self.REAL, self.FAKE]},
                    {"point": "no sources"},
                ],
                "opposing": [{"point": "only fake", "sources": [self.FAKE]}],
                "neutral_facts": [],
                "summary": "sum",
                "confidence": "high",
            }
        )
        points = [item["point"] for item in out["supporting"]]
        self.assertEqual(points, ["real", "mixed", "no sources"])
        self.assertEqual(out["supporting"][1]["sources"], [self.REAL])
        self.assertEqual(out["supporting"][2]["sources"], [])
        self.assertEqual(out["opposing"], [])
        self.assertEqual(out["summary"], "sum")
        self.assertEqual(out["confidence"], "high")

    def test_fabricated_neutral_fact_source_dropped(self):
        out = self._summarize(
            {
                "supporting": [],
                "opposing": [],
                "neutral_facts": [
                    {"fact": "good", "source": self.REAL},
                    {"fact": "bad", "source": self.FAKE},
                    {"fact": "empty", "source": "   "},
                    {"fact": "missing"},
                ],
                "summary": "s",
                "confidence": "low",
            }
        )
        self.assertEqual(out["neutral_facts"], [{"fact": "good", "source": self.REAL}])

    def test_non_list_sources_normalized_to_empty(self):
        out = self._summarize(
            {
                "supporting": [{"point": "string sources", "sources": self.REAL}],
                "summary": "s",
                "confidence": "low",
            }
        )
        self.assertEqual(out["supporting"], [{"point": "string sources", "sources": []}])

    def test_error_fallback_shape_unchanged(self):
        # _parse_json failure keeps returning the raw text + low confidence
        with mock.patch.object(SST, "_llm", lambda _self, m, s, u: "not json at all"):
            out = self.tool._summarize({}, "q?", self.collected, [], self.nonce)
        self.assertEqual(out, {"summary": "not json at all", "confidence": "low"})


# --------------------------------------------------------------------------
# V-04: model-supplied fields are converted/limited, never trusted
# --------------------------------------------------------------------------

class TestModelFieldHardening(unittest.TestCase):
    def test_safe_float(self):
        self.assertEqual(SST._safe_float("nan"), 0.0)
        self.assertEqual(SST._safe_float("abc"), 0.0)
        self.assertEqual(SST._safe_float(2.0), 2.0)
        self.assertEqual(SST._safe_float(float("inf")), 0.0)
        self.assertEqual(SST._safe_float(None), 0.0)
        self.assertEqual(SST._safe_float("2.5"), 2.5)

    def test_deepseek_rerank_junk_does_not_crash(self):
        payload = {
            "results": [
                {"title": "nan", "snippet": "s", "url": "https://a.example/1", "rerank_score": "nan"},
                {"title": "abc", "snippet": "s", "url": "https://a.example/2", "rerank_score": "abc"},
                {"title": "ok", "snippet": "s", "url": "https://a.example/3", "rerank_score": 2.0},
                {"title": "low", "snippet": "s", "url": "https://a.example/4", "rerank_score": 1.0},
                "not-a-dict",
            ]
        }
        tool = SST.__new__(SST)
        with mock.patch.object(
            smart_search.requests, "post",
            return_value=_FakeResponse(payload=payload),
        ):
            hits = tool._deepseek("key", "q")
        self.assertEqual([h["url"] for h in hits], ["https://a.example/3"])

    def _run_invoke(self, verdict, max_rounds=2):
        tool = SST.__new__(SST)
        tool.runtime = types.SimpleNamespace(credentials={})
        keywords = []
        verdicts = [
            verdict,
            {"relevant_count": 3, "sufficiency": "sufficient", "new_keywords": []},
        ]

        class FakeMessage:
            def __init__(self, content):
                self.content = content

        class FakeLLM:
            def invoke(self, model_config, prompt_messages, stream):
                system = prompt_messages[0].content
                if system.startswith("You are a search strategist"):
                    reply = '["angle A"]'
                elif system.startswith("You evaluate search results"):
                    reply = json.dumps(verdicts.pop(0) if verdicts else {"sufficiency": "sufficient"})
                else:
                    reply = '{"summary": "s", "confidence": "low"}'
                return types.SimpleNamespace(message=FakeMessage(reply))

        tool.session = types.SimpleNamespace(
            model=types.SimpleNamespace(llm=FakeLLM())
        )

        def fake_backend(self, credentials, keyword, original_query=""):
            keywords.append(keyword)
            return "Fake", [_hit(f"https://example.com/{len(keywords)}")]

        messages = []
        with mock.patch.object(SST, "_search", fake_backend), \
                mock.patch.object(
                    SST, "create_json_message",
                    lambda self, data: messages.append(("json", data)), create=True,
                ), \
                mock.patch.object(
                    SST, "create_text_message",
                    lambda self, text: messages.append(("text", text)), create=True,
                ):
            list(tool._invoke({
                "query": "q",
                "model": {"model": "fake"},
                "max_rounds": max_rounds,
            }))
        return keywords, messages[0][1]

    def test_relevant_count_junk_records_zero(self):
        keywords, result = self._run_invoke(
            {"relevant_count": "many", "sufficiency": "insufficient", "new_keywords": []}
        )
        self.assertEqual(result["search_process"][0]["relevant"], 0)
        self.assertEqual(keywords, ["angle A"])

    def test_new_keywords_capped_to_two_and_typed(self):
        verdict = {
            "relevant_count": "many",
            "sufficiency": "insufficient",
            "new_keywords": [1, "a", "b", "c", {"x": 1}],
        }
        keywords, result = self._run_invoke(verdict)
        self.assertEqual(result["search_process"][0]["relevant"], 0)
        self.assertEqual(result["search_process"][1]["queries"], ["a", "b"])
        self.assertEqual(keywords, ["angle A", "a", "b"])

    def test_hundred_new_keywords_enqueue_only_two(self):
        verdict = {
            "relevant_count": 0,
            "sufficiency": "insufficient",
            "new_keywords": [f"kw{i}" for i in range(100)],
        }
        keywords, result = self._run_invoke(verdict)
        self.assertEqual(result["search_process"][1]["queries"], ["kw0", "kw1"])
        self.assertEqual(keywords, ["angle A", "kw0", "kw1"])

    def test_string_new_keywords_not_split_per_character(self):
        # The audit's exact bug: a bare string used to be iterated per char,
        # queueing "a", "b", "c" as three separate searches.
        verdict = {
            "relevant_count": 0,
            "sufficiency": "insufficient",
            "new_keywords": "abc",
        }
        keywords, result = self._run_invoke(verdict)
        self.assertEqual(keywords, ["angle A"])
        self.assertEqual(len(result["search_process"]), 1)


# --------------------------------------------------------------------------
# V-05: hard byte caps on page and robots bodies
# --------------------------------------------------------------------------

class _CapHandler(BaseHTTPRequestHandler):
    """Streams oversized bodies; counts how many payload bytes it managed to send."""

    protocol_version = "HTTP/1.1"
    bytes_written = {}
    BIG_PAGE_TOTAL = 2 * 1024 * 1024
    ROBOTS_TOTAL = 8 * 1024 * 1024
    HUGE_LENGTH = 100_000_000

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/big":
            self._chunked(
                b"<p>" + b"x" * 65000 + b"</p>",
                self.BIG_PAGE_TOTAL,
                "/big",
                "text/html; charset=utf-8",
            )
        elif path == "/huge-length":
            self._huge_length()
        elif path == "/robots.txt":
            self._chunked(
                b"#" + b"y" * 65000,
                self.ROBOTS_TOTAL,
                "/robots.txt",
                "text/plain",
            )
        else:
            self.send_error(404)

    def _chunked(self, payload, total, key, content_type, delay=0.001):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        written = 0
        try:
            while written < total:
                self.wfile.write(f"{len(payload):X}\r\n".encode("ascii"))
                self.wfile.write(payload)
                self.wfile.write(b"\r\n")
                written += len(payload)
                type(self).bytes_written[key] = written
                if delay:
                    time.sleep(delay)
            self.wfile.write(b"0\r\n\r\n")
        except OSError:  # client closed early: that is the point of the cap
            pass

    def _huge_length(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(self.HUGE_LENGTH))
        self.send_header("Connection", "close")
        self.end_headers()
        payload = b"<p>" + b"z" * 65000 + b"</p>"
        written = 0
        try:
            while written < self.HUGE_LENGTH:
                chunk = payload[: self.HUGE_LENGTH - written]
                self.wfile.write(chunk)
                written += len(chunk)
                type(self).bytes_written["/huge-length"] = written
        except OSError:
            pass

    def log_message(self, *args):
        pass


class TestResponseCaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _CapHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.tool = SST.__new__(SST)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _CapHandler.bytes_written = {}

    def _guards(self, stack):
        stack.enter_context(
            mock.patch.object(
                SST, "_host_all_blocked_or_error", staticmethod(lambda host, port: False)
            )
        )
        stack.enter_context(
            mock.patch.object(SST, "_robots_allows", staticmethod(lambda url: True))
        )

    def test_two_megabyte_chunked_page_is_capped(self):
        url = f"http://127.0.0.1:{self.port}/big"
        with contextlib.ExitStack() as stack:
            self._guards(stack)
            page = self.tool._fetch_page(url)
        self.assertLessEqual(len(page), smart_search.MAX_CONTENT)
        self.assertGreater(len(page), 0)
        self.assertLess(
            _CapHandler.bytes_written.get("/big", 0),
            _CapHandler.BIG_PAGE_TOTAL // 2,
            "the body must not be drained past the byte cap",
        )

    def test_oversized_content_length_rejected_before_read(self):
        url = f"http://127.0.0.1:{self.port}/huge-length"
        with contextlib.ExitStack() as stack:
            self._guards(stack)
            self.assertEqual(self.tool._fetch_page(url), "")

    def test_one_megabyte_robots_does_not_hang(self):
        # The real _robots_allows must run here: only the SSRF host guard is
        # stubbed, otherwise this case would just assert its own mock (I8).
        started = time.monotonic()
        with mock.patch.object(
            SST, "_host_all_blocked_or_error", staticmethod(lambda host, port: False)
        ):
            allowed = SST._robots_allows(f"http://127.0.0.1:{self.port}/page")
        elapsed = time.monotonic() - started
        self.assertIs(allowed, True)
        self.assertLess(elapsed, 5.0)
        self.assertLess(
            _CapHandler.bytes_written.get("/robots.txt", 0),
            _CapHandler.ROBOTS_TOTAL // 2,
            "robots.txt must stop being read at MAX_ROBOTS_BYTES",
        )


# --------------------------------------------------------------------------
# V-06: global time budget + no retry storm on 429
# --------------------------------------------------------------------------

class TestTimeBudget(unittest.TestCase):
    def _enter_backends(self, stack):
        return {
            name: stack.enter_context(
                mock.patch.object(SST, name, mock.Mock(return_value=[]))
            )
            for name in _BACKEND_METHODS
        }

    def test_expired_deadline_makes_zero_backend_calls(self):
        tool = SST.__new__(SST)
        with contextlib.ExitStack() as stack:
            backends = self._enter_backends(stack)
            out = tool._search({}, "q", "", time.monotonic() - 1.0)
        self.assertEqual(out, ("none", []))
        self.assertEqual(
            sum(mock_obj.call_count for mock_obj in backends.values()), 0
        )

    def test_429_skips_backend_after_one_attempt(self):
        tool = SST.__new__(SST)
        err = smart_search.requests.HTTPError("429", response=_FakeResponse(429))
        with contextlib.ExitStack() as stack:
            backends = self._enter_backends(stack)
            backends["_deepseek"].side_effect = err
            out = tool._search({"deepseek_api_key": "k"}, "q")
        self.assertEqual(out, ("none", []))
        self.assertEqual(backends["_deepseek"].call_count, 1)
        self.assertEqual(backends["_serper"].call_count, 1)

    def test_non_429_still_retries_three_times(self):
        tool = SST.__new__(SST)
        err = smart_search.requests.ConnectionError("boom")
        with contextlib.ExitStack() as stack:
            backends = self._enter_backends(stack)
            backends["_deepseek"].side_effect = err
            stack.enter_context(mock.patch.object(smart_search.time, "sleep", lambda s: None))
            out = tool._search({"deepseek_api_key": "k"}, "q")
        self.assertEqual(out, ("none", []))
        self.assertEqual(backends["_deepseek"].call_count, 3)

    def test_backend_timeout_shrinks_to_remaining_budget(self):
        tool = SST.__new__(SST)
        seen = []

        def fake_deepseek(*args, **kwargs):
            seen.append(kwargs.get("timeout", args[-1] if args else None))
            return []

        with mock.patch.object(SST, "_deepseek", side_effect=fake_deepseek), \
                mock.patch.object(SST, "_serper", mock.Mock(return_value=[])), \
                mock.patch.object(SST, "_serpapi", mock.Mock(return_value=[])), \
                mock.patch.object(SST, "_google", mock.Mock(return_value=[])), \
                mock.patch.object(SST, "_bing", mock.Mock(return_value=[])), \
                mock.patch.object(SST, "_searxng", mock.Mock(return_value=[])):
            tool._search({"deepseek_api_key": "k"}, "q", "", time.monotonic() + 7.0)
        self.assertEqual(len(seen), 1)
        self.assertLessEqual(seen[0], 7.0)
        self.assertGreater(seen[0], 6.0)

    def test_fetch_top_stops_when_budget_exhausted(self):
        tool = SST.__new__(SST)
        collected = [(1, "q", "Fake", [_hit(f"https://example.com/{i}") for i in range(5)])]
        fetched = []

        def fake_fetch(self, url, deadline=None):
            fetched.append(url)
            return "page text"

        with mock.patch.object(SST, "_fetch_page", fake_fetch), \
                mock.patch.object(SST, "_llm", lambda *a, **k: "excerpt"):
            out = tool._fetch_top({}, "q?", collected, SST._nonce(), time.monotonic() - 1)
        self.assertEqual(out, [])
        self.assertEqual(fetched, [], "no page may be fetched after the deadline")

    def test_invoke_closes_out_and_still_summarizes(self):
        # Budget already gone when _invoke starts: zero rounds, but the only
        # product (the summary message) must still be emitted.
        tool = SST.__new__(SST)
        tool.runtime = types.SimpleNamespace(credentials={})

        class FakeMessage:
            def __init__(self, content):
                self.content = content

        class FakeLLM:
            def invoke(self, model_config, prompt_messages, stream):
                system = prompt_messages[0].content
                if system.startswith("You are a search strategist"):
                    reply = '["angle A"]'
                else:
                    reply = '{"summary": "late summary", "confidence": "low"}'
                return types.SimpleNamespace(message=FakeMessage(reply))

        tool.session = types.SimpleNamespace(model=types.SimpleNamespace(llm=FakeLLM()))
        search_calls = []
        messages = []

        def fake_search(self, credentials, keyword, original_query=""):
            search_calls.append(keyword)
            return "Fake", [_hit("https://example.com/x")]

        with mock.patch.object(smart_search, "MAX_TOTAL_SECONDS", -1), \
                mock.patch.object(SST, "_search", fake_search), \
                mock.patch.object(
                    SST, "create_json_message",
                    lambda self, data: messages.append(("json", data)), create=True,
                ), \
                mock.patch.object(
                    SST, "create_text_message",
                    lambda self, text: messages.append(("text", text)), create=True,
                ):
            list(tool._invoke({"query": "q", "model": {"model": "fake"}}))
        self.assertEqual(search_calls, [], "expired budget must skip every round")
        self.assertEqual(messages[0][1]["search_process"], [])
        self.assertEqual(messages[0][1]["summary"], "late summary")
        self.assertEqual(messages[1], ("text", "late summary"))


# --------------------------------------------------------------------------
# V-07: robots.txt uses the real UA and fails closed on non-200/404
# --------------------------------------------------------------------------

class TestRobotsTripleBug(unittest.TestCase):
    TARGET = "http://198.51.100.7/page"

    def _robots(self, status, body=""):
        resp = _FakeResponse(status, {"Content-Type": "text/plain"}, body)
        with mock.patch.object(smart_search.requests, "get", return_value=resp):
            return SST._robots_allows(self.TARGET)

    def test_plugin_specific_user_agent_denied(self):
        body = "User-agent: SmartSearchDifyPlugin\nDisallow: /\n"
        self.assertIs(self._robots(200, body), False)

    def test_star_rule_denied(self):
        body = "User-agent: *\nDisallow: /\n"
        self.assertIs(self._robots(200, body), False)

    def test_500_fails_closed(self):
        self.assertIs(self._robots(500, "Internal Server Error"), False)

    def test_403_fails_closed(self):
        self.assertIs(self._robots(403, "Forbidden"), False)

    def test_404_allows(self):
        self.assertIs(self._robots(404, "not found"), True)

    def test_explicit_allow_allows(self):
        body = "User-agent: *\nAllow: /\n"
        self.assertIs(self._robots(200, body), True)


# --------------------------------------------------------------------------
# V-08: credential-handling documentation (docs only)
# --------------------------------------------------------------------------

class TestCredentialDocs(unittest.TestCase):
    def test_english_readme_mentions_url_borne_keys(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("SerpApi and Google place their API key in the request URL", text)
        self.assertIn("user:pass@", text)

    def test_chinese_readme_mentions_url_borne_keys(self):
        text = (ROOT / "readme" / "README_zh_Hans.md").read_text(encoding="utf-8")
        self.assertIn("把 key 放在请求 URL 的查询串里", text)
        self.assertIn("user:pass@", text)

    def test_privacy_mentions_url_borne_credentials(self):
        text = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
        self.assertIn("URL-borne credentials", text)
        self.assertIn("user:pass@", text)

    def test_searxng_field_type_left_as_text_input(self):
        text = (ROOT / "provider" / "smart_search_full.yaml").read_text(encoding="utf-8")
        block = text.split("searxng_base_url:", 1)[1].split("deepseek_api_key:", 1)[0]
        self.assertIn("type: text-input", block)

    def test_manifest_version_is_0_0_8_in_both_places(self):
        text = (ROOT / "manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual(text.count("version: 0.0.8"), 2)
        self.assertNotIn("version: 0.0.7", text)


# --------------------------------------------------------------------------
# V-09: SearXNG scheme/host validation without blocking private hosts
# --------------------------------------------------------------------------

class _JsonSearchHandler(BaseHTTPRequestHandler):
    calls = 0

    def do_GET(self):
        type(self).calls += 1
        payload = json.dumps(
            {"results": [{"title": "lan", "content": "c", "url": "https://r.example/x"}]}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class TestSearxngValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _JsonSearchHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _JsonSearchHandler.calls = 0
        self.tool = SST.__new__(SST)

    def test_ftp_scheme_returns_empty_without_request(self):
        with mock.patch.object(smart_search.requests, "get") as get:
            self.assertEqual(self.tool._searxng("ftp://example.com", "q"), [])
        get.assert_not_called()

    def test_file_scheme_returns_empty_without_request(self):
        with mock.patch.object(smart_search.requests, "get") as get:
            self.assertEqual(self.tool._searxng("file:///etc/passwd", "q"), [])
        get.assert_not_called()

    def test_private_loopback_searxng_still_allowed(self):
        hits = self.tool._searxng(f"http://127.0.0.1:{self.port}", "q")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["title"], "lan")
        self.assertEqual(_JsonSearchHandler.calls, 1)

    def test_provider_rejects_ftp_base_url(self):
        provider = provider_module.SmartSearchFullProvider()
        with self.assertRaises(ValidationError):
            provider._validate_credentials({"searxng_base_url": "ftp://x"})
        with self.assertRaises(ValidationError):
            provider._validate_credentials({"searxng_base_url": "file:///etc/passwd"})

    def test_provider_accepts_private_http_base_url(self):
        provider = provider_module.SmartSearchFullProvider()
        provider._validate_credentials({"searxng_base_url": "http://lan-host:8080"})
        provider._validate_credentials({"searxng_base_url": "http://127.0.0.1:8888"})


# --------------------------------------------------------------------------
# P2: model replies carrying a reasoning trace still parse (2026-12-09)
# --------------------------------------------------------------------------

class TestParseJsonReasoningTrace(unittest.TestCase):
    """Shape taken from a real run3 output (DeepSeek via Dify): a closed
    <think> block full of brace characters, then the JSON answer."""

    ANSWER = {"summary": "答案", "confidence": "high"}

    def test_closed_think_block_with_braces_inside(self):
        raw = (
            "<think>\n<!--dify-deepseek-reasoning-->We need JSON shape "
            '{"supporting": [...]} and maybe ["a","b"] examples.\n</think>\n'
            + json.dumps(self.ANSWER, ensure_ascii=False)
        )
        self.assertEqual(SST._parse_json(raw), self.ANSWER)

    def test_think_block_alone_yields_none(self):
        raw = "<think>\nonly reasoning here { not json }\n</think>"
        self.assertIsNone(SST._parse_json(raw))

    def test_unclosed_think_block_yields_none(self):
        self.assertIsNone(SST._parse_json("<think>\nnothing after this"))

    def test_reasoning_marker_outside_think_is_stripped(self):
        raw = "<!--dify-deepseek-reasoning-->" + json.dumps(self.ANSWER)
        self.assertEqual(SST._parse_json(raw), self.ANSWER)

    def test_prose_prefix_before_json(self):
        raw = "Sure, here is the JSON:\n" + json.dumps(self.ANSWER)
        self.assertEqual(SST._parse_json(raw), self.ANSWER)

    def test_trailing_bracket_noise_does_not_beat_real_answer(self):
        raw = json.dumps(self.ANSWER) + "\n(sources used: [1] and [2])"
        self.assertEqual(SST._parse_json(raw), self.ANSWER)

    def test_braces_inside_json_strings_do_not_confuse_scan(self):
        payload = {"summary": "use {braces} and [brackets] \"quoted\"", "confidence": "low"}
        raw = "Prefix text. " + json.dumps(payload)
        self.assertEqual(SST._parse_json(raw), payload)

    def test_plain_and_fenced_json_unchanged(self):
        self.assertEqual(SST._parse_json(json.dumps(self.ANSWER)), self.ANSWER)
        fenced = "```json\n" + json.dumps(self.ANSWER) + "\n```"
        self.assertEqual(SST._parse_json(fenced), self.ANSWER)
        self.assertEqual(SST._parse_json('["a", "b"]'), ["a", "b"])

    def test_non_json_still_none(self):
        self.assertIsNone(SST._parse_json("not json at all"))
        self.assertIsNone(SST._parse_json(""))


if __name__ == "__main__":
    unittest.main()
