"""Offline API contracts. Run with uv run --locked python -m unittest discover."""

import json
from unittest.mock import Mock, patch

import httpx
from redis.exceptions import ConnectionError as RedisConnectionError

from tests.support import ANSWER, BODY, CHUNK, EVENTS, PAPER, SOURCE, ApiTestCase
from app.core import context, db, graph, rag, retrieval


def stream_events(response):
    return [json.loads(line.removeprefix("data: ")) for line in response.iter_lines() if line]


class ApiTests(ApiTestCase):
    def test_invalid_requests(self):
        for path, body in [
            ("/chat", {}), ("/chat/stream", {"question": " "}),
            ("/chat/agent?k=0", BODY), ("/chat/agent/stream?search_type=wrong", BODY),
            ("/chat", {"question": "test", "history": [{"role": "system", "content": "x"}]}),
            ("/search", {"query": "test"}), ("/search?search_type=lexical", {"query": ""}),
            ("/context", {"url": "https://example.org/abs/1706.03762"}),
        ]:
            with self.subTest(path=path):
                response = self.client.post(path, json=body)
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json()["detail"])

    def test_context_normalizes_pdf_and_avoids_duplicate_runs(self):
        with patch.object(db, "claim_paper", side_effect=[(PAPER, True), (PAPER, False)]) as claim, \
             patch.object(context, "trigger_ingestion") as trigger:
            for _ in range(2):
                response = self.client.post("/context", json={"url": "https://arxiv.org/pdf/1706.03762.pdf"})
                self.assertEqual(response.status_code, 202)
                self.assertEqual(response.json(), PAPER)
            claim.assert_awaited_with(self.state.db_pool, PAPER["paper_id"], PAPER["url"])
            trigger.assert_awaited_once_with(PAPER["paper_id"], PAPER["url"])

    def test_failed_airflow_trigger_marks_paper_failed(self):
        with patch.object(db, "claim_paper", return_value=(PAPER, True)), \
             patch.object(context, "trigger_ingestion", side_effect=TimeoutError("private")), \
             patch.object(db, "fail_trigger") as fail, self.assertLogs("uvicorn.error", "ERROR"):
            response = self.client.post("/context", json={"url": PAPER["url"]})
            self.assertEqual(response.status_code, 500)
            self.assertNotIn("private", response.text)
            fail.assert_awaited_once_with(self.state.db_pool, PAPER["paper_id"], response.json()["detail"])

    def test_context_list_and_legacy_status(self):
        status = {"paper_id": "hep-th/9901001", "title": None, "status": "failed", "error": "No text"}
        with patch.object(db, "list_papers", return_value=[PAPER]), \
             patch.object(db, "get_paper_status", side_effect=[status, None]) as lookup:
            self.assertEqual(self.client.get("/context").json(), [PAPER])
            self.assertEqual(self.client.get("/context/hep-th/9901001/status").json(), status)
            lookup.assert_awaited_once_with(self.state.db_pool, status["paper_id"])
            self.assertEqual(self.client.get("/context/missing/status").status_code, 400)

    def test_search_modes_return_passages(self):
        for mode in ("lexical", "semantic", "hybrid"):
            with self.subTest(mode=mode), patch.object(retrieval, mode + "_search", return_value=[CHUNK]):
                r = self.client.post(f"/search?search_type={mode}", json={"query": "attention"})
                self.assertEqual(r.status_code, 200)
                result, = r.json()
                self.assertEqual(result["page"], 3)
                self.assertEqual(result["snippet"], CHUNK["text"])
                self.assertNotIn("text", result)

    def test_unique_papers_group_after_reranking(self):
        other = {**CHUNK, "paper_id": "1603.02754", "title": "XGBoost"}
        with patch.object(retrieval, "hybrid_search", return_value=[other, CHUNK, CHUNK]), \
             patch.object(retrieval, "rerank", return_value=[CHUNK, CHUNK, other]) as rank:
            r = self.client.post("/search?search_type=hybrid&rerank=true&unique_papers=true&k=2",
                                 json={"query": "attention"})
            rank.assert_called_once()
            self.assertEqual([p["paper_id"] for p in r.json()], [PAPER["paper_id"], other["paper_id"]])
            self.assertTrue(all("page" not in p for p in r.json()))

    def test_rate_limit(self):
        upstream = httpx.Response(429, request=httpx.Request("POST", "https://example.org"),
                                  headers={"Retry-After": "12"})
        error = httpx.HTTPStatusError("limit", request=upstream.request, response=upstream)
        with patch.object(retrieval, "search", side_effect=error), \
             self.assertLogs("uvicorn.error", "WARNING"):
            r = self.client.post("/search?search_type=semantic", json={"query": "test"})
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.headers["Retry-After"], "12")

    def test_chat_defaults_and_citation_grouping(self):
        chunks = [CHUNK, {**CHUNK, "page": 2}, CHUNK]
        with patch.object(retrieval, "search", return_value=chunks) as search, \
             patch.object(rag, "ChatGroq") as model:
            from langchain_core.runnables import RunnableLambda
            model.return_value = RunnableLambda(lambda prompt: "1,2,3\nAn answer")
            r = self.client.post("/chat", json=BODY)
            self.assertEqual(r.json(), {"answer": "An answer", "sources": [{**SOURCE, "pages": [2, 3]}]})
            self.assertEqual(search.call_args.args[2:], ("hybrid", 5))
            self.assertTrue(search.call_args.kwargs["use_rerank"])

    def test_agent_stream_hides_rewrites_and_grades(self):
        history = [{"role": "user", "content": "Describe transformers."}]
        with patch.object(graph, "ask", side_effect=["standalone", "NO", "retry", "YES"]), \
             patch.object(retrieval, "search", return_value=[CHUNK]) as search, \
             patch.object(rag, "answer_events", return_value=EVENTS):
            r = self.client.post("/chat/agent/stream?search_type=lexical&k=3&rerank=false",
                                 json={**BODY, "history": history})
            self.assertEqual(stream_events(r), EVENTS)
            self.assertEqual([call.args[1] for call in search.call_args_list], ["standalone", "retry"])
            self.assertEqual(search.call_args.args[2:], ("lexical", 3))
            self.assertFalse(search.call_args.kwargs["use_rerank"])

    def test_agent_stops_after_two_retries(self):
        with patch.object(graph, "ask", side_effect=["NO", "second", "NO", "third", "NO"]), \
             patch.object(retrieval, "search", return_value=[CHUNK]) as search:
            r = self.client.post("/chat/agent", json=BODY)
            self.assertEqual(search.call_count, 3)
            self.assertEqual(r.json(), {"answer": rag.NO_ANSWER, "sources": []})

    def test_cache_separates_modes_and_history_but_replays_stream(self):
        values = {}
        self.state.redis = Mock()
        self.state.redis.get.side_effect = values.get
        self.state.redis.set.side_effect = lambda key, value, ex: values.update({key: value})
        with patch.object(graph, "ask", return_value="YES"), \
             patch.object(retrieval, "search", return_value=[CHUNK]) as search, \
             patch.object(rag, "answer_events", return_value=EVENTS):
            for path in ("/chat", "/chat/agent"):
                self.assertEqual(self.client.post(path, json=BODY).json(), ANSWER)
                r = self.client.post(path + "/stream", json=BODY)
                self.assertIn("text/event-stream", r.headers["content-type"])
                self.assertEqual(stream_events(r), EVENTS)
            self.assertEqual(search.call_count, 2)
            history = [{"role": "assistant", "content": "Earlier"}]
            self.client.post("/chat", json={**BODY, "history": history}).raise_for_status()
            self.assertEqual(search.call_count, 3)

    def test_redis_outage(self):
        self.state.redis = Mock()
        self.state.redis.get.side_effect = self.state.redis.set.side_effect = RedisConnectionError()
        with patch.object(retrieval, "lexical_search", return_value=[]), self.assertLogs("uvicorn.error"):
            r = self.client.post("/search?search_type=lexical", json={"query": "test"})
            self.assertEqual(r.json(), [])

    def test_stream_errors_before_and_after_first_token(self):
        def interrupted(*args, **kwargs):
            yield EVENTS[0]
            raise TimeoutError("private")

        for path in ("/chat/stream", "/chat/agent/stream"):
            with self.subTest(path=path), self.assertLogs("uvicorn.error", "ERROR"):
                with patch.object(retrieval, "search", side_effect=TimeoutError("private")):
                    r = self.client.post(path, json=BODY)
                    self.assertEqual(r.status_code, 500)
                    self.assertNotIn("private", r.text)
                with patch.object(graph, "ask", return_value="YES"), \
                     patch.object(retrieval, "search", return_value=[CHUNK]), \
                     patch.object(rag, "answer_events", interrupted):
                    r = self.client.post(path, json=BODY)
                    self.assertEqual(r.status_code, 200)
                    first, error = stream_events(r)
                    self.assertEqual(first, EVENTS[0])
                    self.assertEqual((error["type"], error["status_code"]), ("error", 500))
                    self.assertNotIn("private", r.text)
