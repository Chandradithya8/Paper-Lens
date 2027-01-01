"""Exercise the evaluation through the real HTTP routes with offline providers."""

import json
from collections import Counter
from contextlib import nullcontext
from unittest.mock import Mock, patch

from tests.support import CHUNK, EVENTS, ApiTestCase, app
from app.core import graph, rag, retrieval
from eval import evaluate


class EvaluationTests(ApiTestCase):
    def test_rank_needs_matching_paper_and_page(self):
        item = {"expected_sources": [CHUNK]}
        wrong_page = {**CHUNK, "page": 4}
        wrong_paper = {**CHUNK, "paper_id": "different"}
        self.assertIsNone(evaluate.first_rank([wrong_page, wrong_paper], item))
        self.assertEqual(evaluate.first_rank([wrong_page, CHUNK, CHUNK], item), 2)

    def test_compare_uncached_answers_with_final_evidence(self):
        judge = Mock()
        judge.invoke.return_value.content = json.dumps({
            "faithfulness": 5, "relevance": 4, "correctness": 3, "refused": False,
            "supported_citations": [1, 1, 99],
        })
        item = {"expected_sources": [CHUNK], "question": "Explain attention", "category": "factual",
                "answerable": True, "reference_answer": "Reference", "retrieval_baseline": True}
        revised = {**CHUNK, "text": "Evidence after retry"}
        redis = app.state.redis = Mock()
        with patch.object(evaluate, "rankings", return_value=[[CHUNK], [], [CHUNK], [CHUNK]]), \
             patch.object(retrieval, "search", side_effect=[[CHUNK], [], [revised]]) as search, \
             patch.object(graph, "ask", side_effect=["another query", "YES"]), \
             patch.object(rag, "answer_events", return_value=EVENTS):
            row = evaluate.evaluate(app.state.es_client, self.client, judge, item)
        self.assertIs(app.state.redis, redis)
        redis.get.assert_not_called()
        self.assertTrue(all(c.kwargs["redis"] is None for c in search.call_args_list))
        evidence = [json.loads(c.args[0][1][1])["passages"][0]["text"] for c in judge.invoke.call_args_list]
        self.assertEqual(evidence, [CHUNK["text"], revised["text"]])
        agent = row["answers"]["Agentic"]
        self.assertEqual((agent["attempts"], agent["supported"], agent["correctness"]), (2, 1, 3))
        self.assertFalse(agent["initial_hit"])
        self.assertTrue(agent["final_hit"])
        self.assertEqual(evaluate.summary([(item, agent)])["Retry recovery"], "1/1 (100.0%)")
        report = evaluate.report([item], [row], (55.0, 2.0))
        self.assertIn("| Lexical | 1/1 | 100.0% | 1.000 |", report)
        self.assertIn("| Semantic | 0/1 | 0.0% | 0.000 |", report)
        self.assertIn("| Faithfulness | 5.00 | 5.00 |", report)
        self.assertIn("| Relevance | 4.00 | 4.00 |", report)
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

    def test_dataset(self):
        items = json.loads((evaluate.HERE / "questions.json").read_text())
        self.assertEqual(Counter(q["category"] for q in items), {
            "factual": 15, "conceptual": 10, "comparison": 5, "follow_up": 10,
            "ambiguous": 5, "unanswerable": 5,
        })
        self.assertEqual(len({q["question"] for q in items}), 50)
        self.assertEqual(sum(q.get("retrieval_baseline", False) for q in items), 20)
        for item in items:
            self.assertTrue(item["reference_answer"])
            self.assertEqual(item["answerable"], bool(item["expected_sources"]))
            self.assertEqual(bool(item.get("history")), item["category"] == "follow_up")
            if item["category"] == "comparison":
                self.assertEqual(len({s["paper_id"] for s in item["expected_sources"]}), 2)

    def test_follow_up_requires_both_papers_and_passes_history(self):
        item = {"category": "comparison", "answerable": True, "question": "Compare them.",
                "history": [{"role": "user", "content": "Describe A and B."}],
                "expected_sources": [CHUNK, {**CHUNK, "paper_id": "other"}], "reference_answer": "A and B"}
        judge = Mock()
        judge.invoke.return_value.content = json.dumps({
            "faithfulness": 4, "relevance": 3, "correctness": 2, "refused": False,
            "supported_citations": [],
        })
        with patch.object(retrieval, "search", return_value=[CHUNK]), \
             patch.object(rag, "answer_events", return_value=EVENTS) as generate:
            row = evaluate.score_answer(self.client, "/chat", item, judge)
        self.assertFalse(row["final_hit"])
        self.assertEqual(generate.call_args.args[1], [("user", "Describe A and B.")])
        payload = json.loads(judge.invoke.call_args.args[0][1][1])
        self.assertEqual(payload["history"], item["history"])

    def test_summary_denominators_and_p95(self):
        rows = [({"answerable": i < 18}, {
            "faithfulness": 4, "relevance": 4, "correctness": 4, "refused": i in [0, 18],
            "latency_ms": i + 1, "tokens": None if i == 0 else 10, "attempts": 1,
            "initial_hit": False, "final_hit": False, "supported": 0, "citations": 0,
        }) for i in range(20)]
        metrics = evaluate.summary(rows)
        self.assertEqual(metrics["P95 ms"], "19.0")
        self.assertEqual(metrics["Mean tokens"], "10.0")
        self.assertEqual(metrics["Correct refusals"], "1/2 (50.0%)")
        self.assertEqual(metrics["False refusals"], "1/18 (5.6%)")
        self.assertEqual(metrics["Citation accuracy"], "—")
        self.assertEqual(metrics["Retry recovery"], "—")

    def test_standard_refusal_overrides_inconsistent_judge(self):
        item = {"question": "Unknown?", "answerable": False, "reference_answer": "Not available",
                "expected_sources": []}
        judge = Mock()
        judge.invoke.return_value.content = json.dumps({
            "faithfulness": 1, "relevance": 1, "correctness": 1, "refused": False,
            "supported_citations": [],
        })
        with patch.object(retrieval, "search", return_value=[]):
            row = evaluate.score_answer(self.client, "/chat", item, judge)
        self.assertTrue(row["refused"])
        self.assertEqual(row["correctness"], 5)
        self.assertEqual(row["citations"], 0)
