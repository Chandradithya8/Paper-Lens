"""Exercise the evaluation through the real HTTP routes with offline providers."""

import json
from contextlib import nullcontext
from unittest.mock import Mock, patch

from tests.support import CHUNK, EVENTS, ApiTestCase, app
from app.core import graph, rag, retrieval
from eval import evaluate


class EvaluationTests(ApiTestCase):
    def test_rank_needs_matching_paper_and_page(self):
        wrong_page = {**CHUNK, "page": 4}
        wrong_paper = {**CHUNK, "paper_id": "different"}
        self.assertIsNone(evaluate.first_rank([wrong_page, wrong_paper], CHUNK))
        self.assertEqual(evaluate.first_rank([wrong_page, CHUNK, CHUNK], CHUNK), 2)

    def test_compare_uncached_answers_with_final_evidence(self):
        judge = Mock()
        judge.invoke.return_value.content = '{"faithfulness":5,"relevance":4}'
        item = {**CHUNK, "question": "Explain attention"}
        revised = {**CHUNK, "text": "Evidence after retry"}
        redis = app.state.redis = Mock()
        with patch.object(evaluate, "rankings", return_value=[[CHUNK], [], [CHUNK], [CHUNK]]), \
             patch.object(retrieval, "search", side_effect=[[CHUNK], [CHUNK], [revised]]) as search, \
             patch.object(graph, "ask", side_effect=["NO", "another query", "YES"]), \
             patch.object(rag, "answer_events", return_value=EVENTS):
            row = evaluate.evaluate(app.state.es_client, self.client, judge, item)
        self.assertIs(app.state.redis, redis)
        redis.get.assert_not_called()
        self.assertTrue(all(c.kwargs["redis"] is None for c in search.call_args_list))
        evidence = [json.loads(c.args[0][1][1])["passages"][0]["text"] for c in judge.invoke.call_args_list]
        self.assertEqual(evidence, [CHUNK["text"], revised["text"]])
        report = evaluate.report([item], [row], (55.0, 2.0))
        self.assertIn("| Lexical | 1/1 | 100.0% | 1.000 |", report)
        self.assertIn("| Semantic | 0/1 | 0.0% | 0.000 |", report)
        for name in ("Basic", "Agentic"):
            self.assertIn(f"| {name} | 5.00 | 4.00 |", report)
        self.assertIn("2.0 ms on a verified hit", report)

    def test_cache_measurement_verifies_hit(self):
        redis = Mock()
        data = {}
        redis.get.side_effect = data.get
        redis.set.side_effect = lambda key, value, ex: data.update({key: value})
        with patch.object(evaluate.cache, "create_client", return_value=nullcontext(redis)), \
             patch.object(retrieval, "hybrid_search", return_value=[]) as search:
            timings = evaluate.cache_timings(self.client, "test")
            self.assertTrue(all(ms >= 0 for ms in timings))
            search.assert_called_once()
            self.assertTrue(all(key.startswith("eval:") for key in data))
            redis.get.side_effect = lambda key: None
            with self.assertRaisesRegex(RuntimeError, "verify a response cache hit"):
                evaluate.cache_timings(self.client, "test")
