<div align="center">
  <img src="docs/logos/logo.svg" width="62" alt="">
  <h1>PaperLens</h1>
  <p><strong>Ask questions across your arXiv library and trace answers back to the page.</strong></p>
  <p>
    <a href="#system-architecture">Architecture</a> ·
    <a href="#technology-stack">Stack</a> ·
    <a href="#user-interface">UI</a> ·
    <a href="#backend-api-reference">API</a> ·
    <a href="#project-structure">Structure</a> ·
    <a href="#flow">Flow</a> ·
    <a href="#run-on-a-kubernetes-cluster">Kubernetes</a> ·
    <a href="#local-development">Local development</a> ·
    <a href="#tests-and-evaluation">Evaluation</a>
  </p>
</div>

PaperLens is a retrieval-augmented generation (RAG) application for exploring arXiv papers. It combines keyword and semantic search with optional reranking to find the most relevant passages across your library. You can receive answers in full or stream them as they’re generated, with citations to the supporting PDF pages.

## System architecture

[![PaperLens architecture showing the Airflow ingestion pipeline, FastAPI and Gradio, storage, retrieval, answer generation and tracing](docs/architecture.svg)](docs/architecture.svg)

Gradio, FastAPI, Airflow, PostgreSQL, Elasticsearch and Redis run on Kubernetes. The cluster calls arXiv, Jina, Groq and optionally Langfuse Cloud over HTTPS.

## Technology stack

<table>
  <tr>
    <th align="left">Application</th>
    <td width="180"><img src="docs/logos/python.svg" width="24" height="24" align="middle" alt=""> &nbsp;Python</td>
    <td width="180"><img src="docs/logos/gradio.svg" width="24" height="24" align="middle" alt=""> &nbsp;Gradio</td>
    <td width="180"><img src="docs/logos/fastapi.svg" width="24" height="24" align="middle" alt=""> &nbsp;FastAPI</td>
  </tr>
  <tr>
    <th align="left">Ingestion &amp; search</th>
    <td width="180"><img src="docs/logos/apacheairflow.svg" width="24" height="24" align="middle" alt=""> &nbsp;Apache Airflow</td>
    <td width="180"><img src="docs/logos/elasticsearch.svg" width="24" height="24" align="middle" alt=""> &nbsp;Elasticsearch</td>
    <td width="180"><img src="docs/logos/jina.svg" width="24" height="24" align="middle" alt=""> &nbsp;Jina</td>
  </tr>
  <tr>
    <th align="left">AI &amp; orchestration</th>
    <td width="180"><img src="docs/logos/langchain.svg" width="24" height="24" align="middle" alt=""> &nbsp;LangChain</td>
    <td width="180"><img src="docs/logos/langgraph.svg" width="24" height="24" align="middle" alt=""> &nbsp;LangGraph</td>
    <td width="180"><img src="docs/logos/groq.svg" width="24" height="24" align="middle" alt=""> &nbsp;Groq</td>
  </tr>
  <tr>
    <th align="left">Data &amp; tracing</th>
    <td width="180"><img src="docs/logos/postgresql.svg" width="24" height="24" align="middle" alt=""> &nbsp;PostgreSQL</td>
    <td width="180"><img src="docs/logos/redis.svg" width="24" height="24" align="middle" alt=""> &nbsp;Redis</td>
    <td width="180"><img src="docs/logos/langfuse.svg" width="24" height="24" align="middle" alt=""> &nbsp;Langfuse</td>
  </tr>
  <tr>
    <th align="left">Build &amp; CI</th>
    <td width="180"><img src="docs/logos/uv.svg" width="24" height="24" align="middle" alt=""> &nbsp;uv</td>
    <td width="180"><img src="docs/logos/docker.svg" width="24" height="24" align="middle" alt=""> &nbsp;Docker</td>
    <td width="180"><img src="docs/logos/githubactions.svg" width="24" height="24" align="middle" alt=""> &nbsp;GitHub Actions</td>
  </tr>
  <tr>
    <th align="left">Delivery</th>
    <td width="180"><img src="docs/logos/dockerhub.svg" width="24" height="24" align="middle" alt=""> &nbsp;Docker Hub</td>
    <td width="180"><img src="docs/logos/kubernetes.svg" width="24" height="24" align="middle" alt=""> &nbsp;Kubernetes</td>
    <td width="180"><img src="docs/logos/helm.svg" width="24" height="24" align="middle" alt=""> &nbsp;Helm</td>
  </tr>
</table>

## User interface

Switching between tabs preserves your chat history and search results for the current session. Select a screenshot to open it at full resolution.

| Chat tab | Search tab | Context tab |
|---|---|---|
| [![A chat answer citing Attention Is All You Need](docs/screenshots/answer.png)](docs/screenshots/answer.png) | [![Ranked passages with search latency and retrieval controls](docs/screenshots/search.png)](docs/screenshots/search.png) | [![Paper library showing arXiv links and ingestion status](docs/screenshots/context.png)](docs/screenshots/context.png) |
| Ask a question, enable agentic mode or stream the answer. Follow the source links to check the evidence. | Compare search modes, change `k`, rerank or group by paper. The UI displays result count and round-trip latency. | Add an abstract or PDF URL. The library refreshes while papers are processing. |

## Backend API reference

Swagger UI is available at `/docs`, ReDoc at `/redoc`, and the OpenAPI schema at `/openapi.json`.

| Method | Endpoint | Request and result |
|---|---|---|
| `POST` | `/context` | Submit `{"url":"https://arxiv.org/abs/1706.03762"}`. Returns HTTP 202 and the current paper record. |
| `GET` | `/context` | List submitted papers, newest first. |
| `GET` | `/context/{paper_id}/status` | Get `processing`, `succeeded` or `failed` and any stored error. |
| `POST` | `/search` | Send `{"query":"positional encoding"}` and the required `search_type` query parameter. Returns ranked snippets. |
| `POST` | `/chat` | Send `question` and optional `history`. Returns `answer` and `sources`. |
| `POST` | `/chat/stream` | Stream the basic answer and citations as SSE. |
| `POST` | `/chat/agent` | Run the agentic workflow and return the same response shape as basic chat. |
| `POST` | `/chat/agent/stream` | Stream the final agentic answer. Rewrites and grades stay internal. |

| Query parameter | Search | All chat routes |
|---|---|---|
| `search_type` | Required. Choose `lexical`, `semantic` or `hybrid`. | Same choices, default `hybrid` |
| `k` | Default 5, range 1–10,000 | Default 5, range 1–10,000 |
| `rerank` | Default `false` | Default `true` |
| `unique_papers` | Default `false`. When enabled, results omit page numbers. | Unsupported |

The client supplies chat history as `user` and `assistant` messages. The default history window is six messages. Each source includes `title`, `url` and a list of `pages`.

Read each SSE `data:` payload as JSON. For each `token` event, append its `text` field to the answer. A `sources` event marks completion. Validation failures and upstream rate limits return HTTP 400. Other handled service failures return HTTP 500. Once streaming begins, HTTP stays 200 and a terminal `error` event carries `status_code` and `detail`.

[![PaperLens Swagger UI showing Context, Search, Chat and Agentic chat operations](docs/screenshots/swagger.png)](docs/screenshots/swagger.png)

## Project structure

```text
app/
├── main.py               FastAPI lifespan, shared clients, routers and errors
├── config.py             Typed settings and environment overrides
├── api/                  Context, search, basic chat and agentic routes
├── core/                 Database, retrieval, RAG, graph, cache and tracing
├── models/               API request and response schemas
└── ui/                   Gradio app, navigation, styles and illustrations
dags/
├── paper_ingestion/      Airflow DAG, task helpers and importable variables
└── Dockerfile.airflow    Custom Airflow image for GitSync
deploy/helm/              Independent API and UI charts
k8s/                      Helm values for infrastructure services
eval/                     Benchmark questions and report generator
tests/                    Offline API and evaluation tests
docs/                     Deployment guide, diagrams and UI captures
.github/workflows/        Docker image and OCI chart publishing
Dockerfile.api            FastAPI runtime
Dockerfile.ui             Gradio runtime
pyproject.toml            Shared dependencies and api, ui, ingestion groups
uv.lock                   Locked Python dependencies
```

## Flow

### From an arXiv URL to a searchable paper

1. **Register.** FastAPI normalizes the abstract or PDF URL and records the paper in PostgreSQL. New and previously failed submissions trigger the [Airflow DAG](dags/paper_ingestion/ingest_paper.py). Submitting a paper already processing or indexed returns its current status.
2. **Extract.** Airflow fetches the title and downloads the PDF in parallel. It extracts text page by page, validates it, and splits each page into chunks of up to 1,200 characters with 150 characters of overlap. Blank pages retain their place in the numbering.
3. **Index.** Jina creates 1,024-dimensional passage embeddings. Elasticsearch stores text, vectors, paper IDs, URLs and pages in `paper_chunks`. Airflow updates the paper status and removes temporary files.

### From a question to a citation

Both chat modes use recent conversation history to understand follow-ups and support **full and streaming responses**. **Basic chat** searches once using your question as written. **Agentic chat** can use that history to rewrite the search query before retrieval.

| Stage | What happens |
|---|---|
| Retrieve | Lexical search uses BM25. Semantic search uses cosine similarity over Jina vectors. Hybrid search combines the two ranked lists with reciprocal rank fusion (RRF). |
| Rerank | When enabled, Jina scores candidate passages against the query before the API selects the top `k`. Search can also keep just the highest-ranked passage per paper. |
| Check evidence | In agentic mode, LangGraph checks whether the passages support an answer. If the evidence falls short, it revises the query and searches again, up to **three total attempts**. |
| Answer | Groq generates an answer from the selected passages. PaperLens turns passage numbers into links and sorted, unique page numbers using the indexed metadata. Only the final answer and sources reach the user. |

### Agentic chat workflow

<p align="center"><img src="docs/agentic-graph.png" width="510" alt="Agentic chat flow with cache lookup, query rewrite, retrieval, grading, retries and fallback"></p>

The [graph implementation](app/core/graph.py) uses the same retrieval functions and final answer generator as basic chat. If the third attempt still lacks evidence, the graph returns the standard no-answer response without another generation call.

### Caching

Redis stores exact matches for query embeddings, ranked results and completed responses for five minutes by default. Basic and agentic answers use separate keys. Changing the history can produce a new answer while reusing the same passages. Recently indexed papers may take up to one TTL to appear in cached searches. Redis failures fall back to uncached execution.

### Tracing

Optional Langfuse Cloud traces cover search, context and chat. The retrieval observation records cache hits. Chat traces record response cache hits, and agentic traces include attempt count and evidence sufficiency. A cached answer skips generation.

This `/chat/agent/stream` request took 3.41 seconds. The trace tree shows how PaperLens retrieved and reranked passages, graded the evidence and generated the answer. The log shows the duration of each step.

![Langfuse request list, trace tree and timing log for a streaming agentic chat request](./docs/screenshots/langfuse-trace.png)

[Open the full-resolution Langfuse screenshot](./docs/screenshots/langfuse-trace.png)

### Chat demo

<p align="center">
  <img src="docs/screenshots/chat-demo.gif" width="800" alt="Typing a question, changing retrieval to Semantic with three results, enabling Agentic mode and sending the message to receive a cited answer">
</p>

<p align="center"><a href="docs/screenshots/chat.png">Chat screenshot</a> · <a href="docs/screenshots/answer.png">Example answer</a></p>

## Run on a Kubernetes cluster

Follow the [Kubernetes deployment guide](docs/kubernetes.md) to deploy PaperLens on Minikube or another Kubernetes cluster. The guide covers dependency installation, Airflow configuration, credentials, TLS certificates, the API and UI Helm charts, and a first-paper ingestion check.

You can choose any namespace. If it differs from the deployment guide’s example, update the service hostnames and `ES_TLS_NAME` in the [API chart values](deploy/helm/paperlens-api/values.yaml). Use the same Elasticsearch hostname and TLS name in the Airflow connection and [DAG variables](dags/paper_ingestion/variables.json).

[![K9s showing all 11 pods running in an example PaperLens deployment, including the API, UI and supporting services](docs/screenshots/kubernetes.png)](docs/screenshots/kubernetes.png)

## Local development

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). To run the API and UI locally against the services in your Kubernetes cluster, stop any port-forwards occupying ports 8000 or 7860. Verify your current Kubernetes context and run each dependency port-forward in a separate terminal. Set `NAMESPACE` in each terminal to the namespace where the dependencies are running.

```bash
export NAMESPACE="your-namespace"

kubectl -n "$NAMESPACE" port-forward svc/my-postgresql 30032:5432
kubectl -n "$NAMESPACE" port-forward svc/my-redis-master 30079:6379
kubectl -n "$NAMESPACE" port-forward svc/elasticsearch-es-http 30092:9200
kubectl -n "$NAMESPACE" port-forward svc/my-airflow-api-server 30080:8080
```

Install the dependencies and create your local settings file.

```bash
uv sync --locked
cp -n .env.example .env
```

Fill in the credential fields in `.env`. Use local addresses for the forwarded services and an absolute path to your CA certificate. Replace `<namespace>` in `ES_TLS_NAME` with the namespace where Elasticsearch runs.

```dotenv
PGHOST=127.0.0.1
PGPORT=30032
REDIS_HOST=127.0.0.1
REDIS_PORT=30079
AIRFLOW_URL=http://127.0.0.1:30080
ES_URL=https://127.0.0.1:30092
ES_TLS_NAME=elasticsearch-es-http.<namespace>.svc
ES_CA_CERT=/absolute/path/to/es-ca.crt
API_BASE_URL=http://127.0.0.1:8000
UI_HOST=127.0.0.1
```

Start each process in its own terminal. The UI can also run alone against a forwarded API. It only needs the UI settings.

```bash
uv run --locked python -m uvicorn app.main:app --reload
uv run --locked python -m app.ui
```

## Tests and evaluation

### Offline tests

These tests use simulated providers and do not require Kubernetes, API keys or running servers.

```bash
uv run --locked python -m unittest discover -v
```

### Test the API with curl

Set `API_BASE_URL` to the running API without a trailing slash. The example uses the local server or the Kubernetes port-forward.

```bash
export API_BASE_URL="http://localhost:8000"
```

**Submit a paper and check its status**

The first request starts ingestion for a new or previously failed paper. Repeat the status check until it returns `succeeded` before testing search and chat.

```bash
curl -sS "$API_BASE_URL/context" \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://arxiv.org/abs/1706.03762"}'

curl -sS "$API_BASE_URL/context"
curl -sS "$API_BASE_URL/context/1706.03762/status"
```

**Search and compare basic and agentic chat**

```bash
curl -sS "$API_BASE_URL/search?search_type=hybrid&k=3&rerank=true" \
  -H 'Content-Type: application/json' \
  -d '{"query":"scaled dot-product attention"}'

question='{"question":"How does scaled dot-product attention work?","history":[]}'

curl -sS "$API_BASE_URL/chat" -H 'Content-Type: application/json' -d "$question"
curl -sS "$API_BASE_URL/chat/agent" -H 'Content-Type: application/json' -d "$question"
```

**Stream an answer and an agentic follow-up**

The `-N` flag disables curl buffering so you can see events as they arrive.

```bash
curl -N "$API_BASE_URL/chat/stream" -H 'Content-Type: application/json' -d "$question"

curl -N "$API_BASE_URL/chat/agent/stream" \
  -H 'Content-Type: application/json' \
  -d '{
    "question": "Why divide by the square root?",
    "history": [
      {"role":"user","content":"Explain scaled dot-product attention."},
      {"role":"assistant","content":"It scales query-key dot products before applying softmax."}
    ]
  }'
```

### Live evaluation

The [evaluator](eval/evaluate.py) compares basic and agentic chat on [50 questions](eval/questions.json), including 45 answerable questions and 5 unanswerable ones. A subset of 20 questions also tests retrieval independently.

First index [Attention Is All You Need](https://arxiv.org/abs/1706.03762), [XGBoost](https://arxiv.org/abs/1603.02754) and [the GPT review](https://arxiv.org/abs/2305.10435). Fill in the required settings in `.env` and ensure the evaluator can reach Elasticsearch, Jina and Groq. It uses the configured Elasticsearch index, so additional papers can affect the rankings.

```bash
uv run --locked python -m eval.evaluate
```

The evaluator calls `/chat` and `/chat/agent` in-process with hybrid search, reranking, `k=5` and caching disabled. It passes the supplied history for follow-ups. No running API server is required. The run makes live provider calls and writes `eval/results.md` only after completion. Interrupted runs start over.

| Measurement | What the report covers |
|---|---|
| Retrieval baseline | Lexical, semantic, hybrid and reranked hybrid search. Hit Rate@5 measures the share of questions with a matching paper ID and PDF page in the top five. MRR averages the reciprocal rank of the first match, scoring misses as zero. Its cutoff is `max(5, RERANK_CANDIDATES)`, default 20. |
| Answer quality | Faithfulness, relevance and correctness on a 1–5 scale, plus correct and false refusal rates. |
| Citations | Accuracy measures the share of cited pages judged to support a claim. Coverage measures the share of answerable questions that received at least one citation. |
| Retrieval attempts | Mean attempts and the share of answerable questions where the last search found every expected paper and page. Retry recovery measures this share among initial misses that were retried. |
| Performance | Mean and P95 endpoint latency, including retries, and reported model token usage. Both exclude the separate judging step. |
| Response cache | When Redis is available, a separate check times one `/chat` cache miss and a verified hit for the same question. |

The report compares chat modes overall and by category (factual, conceptual, comparison, follow-up, ambiguous and unanswerable). The same model generates and judges answers, which can bias scores. Review the reference answers and source pages before drawing conclusions.

## Builds and releases

The [GitHub Actions workflows](.github/workflows) run manually or on relevant changes to `main`. Image builds target Linux AMD64 and ARM64. Set the repository secret `DOCKERHUB_TOKEN` with write access to the target repositories before publishing.

| Artifact | Published location | Version convention |
|---|---|---|
| [UI](.github/workflows/ui.yml) | [chandradithya/services-core](https://hub.docker.com/r/chandradithya/services-core) | `paperlens-ui-vN` |
| [Backend API](.github/workflows/api.yml) | [chandradithya/services-core](https://hub.docker.com/r/chandradithya/services-core) | `paperlens-api-vN` |
| [Airflow](.github/workflows/airflow.yml) | Same container repository | `airflow-ingest-<Airflow version>-vN` |
| [Helm charts](.github/workflows/helm.yml) | `oci://registry-1.docker.io/chandradithya/` | Chart major and minor plus the workflow run number as patch |

The [Airflow deployment](k8s/airflow.yaml) selects `airflow-ingest-3.2.3-v1`. The [Dockerfile](dags/Dockerfile.airflow) currently builds from `3.2.2`. When rebuilding, align the deployed tag with the image you published. GitSync picks up DAG-only changes independently.

<details>
<summary>Build all three images locally</summary>

```bash
docker build -f Dockerfile.api -t paperlens-api:local .
docker build -f Dockerfile.ui -t paperlens-ui:local .
docker build -f dags/Dockerfile.airflow -t paperlens-airflow:local .
```

The API and UI install separate dependency groups. The Airflow build exports the ingestion group from the same lockfile. Push local images to a registry accessible to your Kubernetes cluster or load them directly onto its nodes.

</details>

## Troubleshooting

| Symptom | First check |
|---|---|
| API pod restarts during startup | Set `NAMESPACE` to the API namespace and run `kubectl -n "$NAMESPACE" logs deployment/paperlens-api`. Check PostgreSQL database creation privileges, the Elasticsearch index mapping and Airflow health. |
| Elasticsearch TLS error | Confirm the CA file is readable and that `ES_TLS_NAME` still matches the Kubernetes service, even over a local port-forward. |
| A paper stays in processing | Check the Airflow DAG run, GitSync repository, connections, variables and scheduler CA mount. Resubmit a failed paper after fixing the cause. |
| PDF ingestion reports no text | The pipeline uses text extraction. Image-only PDFs need OCR before they can be indexed. |
| A new paper is missing from search | Check its ingestion status and allow cached results to expire. |
| No generation trace | Check `response_cache_hit` and `sufficient`. Cache hits and the agent's insufficient-evidence fallback skip the final LLM call. |
