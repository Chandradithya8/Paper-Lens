"""Shared fixtures for offline FastAPI tests."""

import os
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from starlette.datastructures import State

# Import the application without loading local secrets or starting its lifespan.
with patch.dict(os.environ, PAPERLENS_ENV=os.devnull, PGPASSWORD="test", AIRFLOW_PASSWORD="test",
                ES_PASSWORD="test", JINA_API_KEY="test", GROQ_API_KEY="test"):
    from app.main import app

PAPER = {"paper_id": "1706.03762", "url": "https://arxiv.org/abs/1706.03762",
         "title": "Attention Is All You Need", "status": "processing"}
CHUNK = {**PAPER, "text": "Attention is useful.", "page": 3, "score": 0.9}
BODY = {"question": "What is attention?", "history": []}
SOURCE = {"title": PAPER["title"], "url": PAPER["url"], "pages": [3]}
EVENTS = [{"type": "token", "text": "An "}, {"type": "token", "text": "answer"},
          {"type": "sources", "sources": [SOURCE]}]
ANSWER = {"answer": "An answer", "sources": [SOURCE]}


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.state = State({"db_pool": Mock(), "es_client": Mock(), "redis": None, "langfuse": None})
        self.enterContext(patch.object(app, "state", self.state))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
