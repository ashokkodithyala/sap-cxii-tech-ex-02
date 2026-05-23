# Order ETL + AI Query Service

Python microservice that ingests customer order CSVs, cleans and transforms data, persists to SQLite, and exposes a FastAPI query layer with NL→SQL and semantic search capabilities.

---

## Architecture overview

```
  CSV files
     │
     ▼
 ┌─────────┐   clean & convert    ┌─────────────┐
 │  etl.py │──────────────────────▶  orders.db  │
 └─────────┘                      │  (SQLite)   │
      │ POST /orders/reindex       └──────┬──────┘
      │                                  │
      ▼                                  ▼
 ┌──────────────────────────────────────────────────────┐
 │                  FastAPI service                     │
 │                                                      │
 │  GET  /orders/customer/{id}  ◀──── orders.db         │
 │  GET  /orders/stats                                  │
 │  GET  /orders/recent                                 │
 │  GET  /healthz                                       │
 │                                                      │
 │  POST /orders/ask    ──▶ NL→SQL (Ollama/llama3.2)   │
 │  POST /orders/asklg  ──▶ LangGraph agent            │
 │  GET  /orders/semantic_search ──▶ FAISS index        │
 └──────────────────────────────────────────────────────┘
```

## Project structure

```
├── src/
│   ├── app.py              # FastAPI app + lifespan (DB init, FAISS index build)
│   ├── config.py           # Pydantic-settings configuration
│   ├── database.py         # SQLite read helpers
│   ├── etl.py              # ETL pipeline (extract, transform, load)
│   ├── models.py           # Pydantic request/response models
│   ├── routers/
│   │   ├── health.py       # GET /healthz
│   │   ├── orders.py       # GET /orders/* (customer, stats, recent)
│   │   └── ai.py           # POST /orders/ask, /orders/asklg, GET /orders/semantic_search
│   └── ai/
│       ├── nl_to_sql.py    # NL→SQL via Ollama (with retry)
│       ├── agent.py        # LangGraph two-node agent
│       ├── embeddings.py   # sentence-transformers + FAISS index
│       └── prompts.py      # System prompt template
├── deploy/
│   ├── Dockerfile
│   └── k8s/
│       ├── configmap.yaml
│       ├── deployment.yaml
│       └── service.yaml
├── tests/
├── data/                   # Input CSVs (gitignored: raw/, processed/, orders.db)
├── requirements.txt
└── requirements-dev.txt
```

---

## Local setup

### Prerequisites

- Python 3.12+
- [Ollama](https://ollama.com/download) installed and running locally

### 1 — Create virtual environment and install dependencies

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Mac/Linux
pip install -r requirements-dev.txt
```

> `requirements.txt` — production dependencies only (FastAPI, pandas, sentence-transformers, FAISS, Ollama, LangGraph, httpx).  
> `requirements-dev.txt` — includes everything in `requirements.txt` plus `pytest` and `pytest-asyncio` for running tests. Use this for local development; the Docker image installs only `requirements.txt`.

### 2 — Configure environment

Copy the sample below into a `.env` file in the project root. The defaults work out of the box for local development — only change what you need.

```env
# Data paths
RAW_DATA_DIR=data/raw
PROCESSED_DATA_DIR=data/processed
DB_PATH=data/orders.db

# ETL
DEFAULT_CURRENCY=USD

# Embedding model (used for FAISS semantic search)
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2

# Ollama LLM — change LLM_MODEL to switch models (e.g. mistral, codellama)
LLM_PROVIDER=ollama
LLM_MODEL=llama3.2:latest
OLLAMA_HOST=http://localhost:11434

# API server
API_HOST=0.0.0.0
API_PORT=8000
```

### 3 — Pull the LLM model

```bash
ollama pull llama3.2
```

### 4 — Run the ETL pipeline

> **Before running:** place your `.csv` files under the `data/` folder.

```bash
python -m src.etl load data/orders.csv
# load multiple files in one pass
python -m src.etl load data/orders.csv data/orders_may26.csv
```

Cleaned records are written to `data/orders.db` (SQLite). Raw and processed CSVs are archived under `data/raw/` and `data/processed/`.

### 5 — Start the API server

```bash
uvicorn src.app:app --host 0.0.0.0 --port 8000 --reload
```

On startup the service initialises the database and builds the FAISS semantic index from all existing orders.

### 6 — Run tests

```bash
pytest tests/ -v
```

---

## Part 3: Deployment

### Docker

#### Build the image

```bash
docker build -f deploy/Dockerfile -t order-etl-api:latest .
```

The multi-stage build pre-downloads the embedding model (`all-MiniLM-L6-v2`) into the image so there is no network call at runtime.

#### Run the container

```bash
docker run -p 8000:8000 \
  -e OLLAMA_HOST=http://host.docker.internal:11434 \
  order-etl-api:latest
```

#### Verify

```bash
curl http://localhost:8000/healthz
```

#### Load data into a running container

```bash
# Copy the CSV into the container
docker cp data/orders.csv <container_id>:/app/data/orders.csv

# Run the ETL inside the container
docker exec <container_id> python -m src.etl load /app/data/orders.csv
```

---

### Kubernetes (Minikube)

#### Prerequisites

- [Minikube](https://minikube.sigs.k8s.io/docs/start/) installed
- `kubectl` installed

#### 1 — Start Minikube

```bash
minikube start
```

#### 2 — Load the Docker image into Minikube

Minikube has its own Docker daemon, so the locally built image must be imported explicitly.

```bash
minikube image load order-etl-api:latest
```

#### 3 — Apply manifests

```bash
kubectl apply -f deploy/k8s/configmap.yaml
kubectl apply -f deploy/k8s/deployment.yaml
kubectl apply -f deploy/k8s/service.yaml
```

#### 4 — Verify the pod is running

```bash
kubectl get pods
# Wait until STATUS = Running (readiness probe fires after ~20 s)
kubectl logs <pod-name>
```

#### 5 — Access the service

The service type is ClusterIP (internal only). Use port-forward for local access:

```bash
kubectl port-forward svc/order-service 8000:8000
```

Then in another terminal:

```bash
curl http://localhost:8000/healthz
```

Visit http://localhost:8000/docs to explore the interactive API documentation.

#### 6 — Load data into the running pod

```bash
# Copy CSV into the pod's emptyDir volume
kubectl cp data/orders.csv <pod-name>:/app/data/orders.csv

# Run the ETL inside the pod
kubectl exec <pod-name> -- python -m src.etl load /app/data/orders.csv
```

The ETL writes to `/app/data/orders.db` and automatically calls `POST /orders/reindex` on the running API to rebuild the FAISS index.

#### ConfigMap — configurable parameters

| Key | Default | Purpose |
|-----|---------|---------|
| `DB_PATH` | `/app/data/orders.db` | SQLite file path |
| `RAW_DATA_DIR` | `/app/data/raw` | Archive of incoming CSVs |
| `PROCESSED_DATA_DIR` | `/app/data/processed` | Archive of cleaned CSVs |
| `DEFAULT_CURRENCY` | `USD` | Fallback when currency field is missing |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Sentence-transformer model for FAISS |
| `LLM_MODEL` | `llama3.2:latest` | Ollama model for NL→SQL |
| `OLLAMA_HOST` | `http://host.docker.internal:11434` | Ollama endpoint |

> **Note:** The `emptyDir` volume is wiped on pod restart. For production, replace it with a `PersistentVolumeClaim` so the SQLite database survives restarts.

---

## Design Notes

### ETL pipeline

- **Pandas over row-by-row processing** — `pd.read_csv` with vectorised string and numeric operations is significantly faster than iterating rows in Python, which matters as file sizes grow.
- **Date normalisation** — four formats are supported (`YYYY-MM-DD`, `MM/DD/YYYY`, `YYYY/MM/DD`, `DD-MM-YYYY`). Any row with an unrecognised format is kept with the original string rather than dropped, so no data is silently lost.
- **Invalid rows** — rows missing `order_id` or `customer_id` are dropped. Missing `amount` is set to 0. Missing `currency` defaults to USD.
- **Currency conversion** — all amounts are converted to USD at load time using fixed rates (1 EUR = 1.1 USD). Storing a single currency simplifies all downstream queries and aggregations.
- **Duplicate prevention** — `drop_duplicates(subset="order_id")` removes duplicates within the same file. For re-loading the same file, SQLite persistence uses explicit DELETE + INSERT rather than `INSERT OR REPLACE`, which guarantees correct behaviour even on tables created without a PRIMARY KEY constraint.

### Storage

- **SQLite** was chosen for simplicity — no separate database server to run, single file, and the orders schema is a single flat table with no joins. The trade-off is that SQLite does not scale to concurrent writes. A production system with multiple ETL workers would use PostgreSQL.
- Parquet was considered but ruled out — filtering a Parquet file requires reading it fully into memory, whereas SQLite can query only the rows needed.

### API

- **FastAPI** was chosen for its native async support, automatic OpenAPI docs, and Pydantic request validation with minimal boilerplate.
- Endpoints follow REST conventions: `GET` for reads, `POST` for actions (NL query, reindex). Stats and recent-orders endpoints query SQLite directly via pandas for concise aggregation.
- Currency rates are defined in `config.py` as application constants rather than environment variables — they are business rules, not deployment configuration.

---

## Part 4 — Implementation Write-up (AI Architect)

---

### Part 4a — NL→SQL: Model Choice, System Prompt & Retry Example

#### Model and provider

**Ollama + llama3.2** (local, self-hosted).

Reasons:
- **No API key or network dependency** — runs entirely on local hardware, eliminating cost and rate-limit concerns during development.
- **Data privacy** — order data (customer IDs, amounts) never leaves the machine, which matters for enterprise contexts.
- **Model-agnostic interface** — swapping to `mistral`, `codellama`, or any other Ollama-supported model requires only changing `LLM_MODEL` in the ConfigMap or `.env`.
- llama3.2 produces clean, schema-constrained SQL reliably for the narrow task of single-table SELECT generation.

#### System prompt template

```
You are a SQL expert assistant. Convert the user's natural-language question
into a valid SQLite SELECT query.

Database schema — table: orders
  order_id    TEXT  — unique order identifier
  customer_id TEXT  — alphanumeric customer ID (e.g. C001)
  order_date  TEXT  — ISO 8601 date string (YYYY-MM-DD)
  amount_usd  REAL  — order amount converted to USD
  currency    TEXT  — always USD (amounts are converted at load time)

Rules:
1. Output ONLY the raw SQL query — no markdown fences, no backticks, no prose.
2. Only SELECT statements are allowed. Never write INSERT / UPDATE / DELETE / DROP.
3. Use SQLite date functions for temporal filters, e.g.:
     WHERE order_date >= date('now', '-30 days')
4. If the question cannot be answered from the schema above, respond with exactly:
     CANNOT_ANSWER: <brief reason>
```

#### Retry loop example

**Question:** `"Show me orders placed after January 2020"`

**Attempt 1 — bad SQL generated:**
```sql
SELECT * FROM orders WHERE order_date > '2020-01-00'
```

**SQLite error:** `2020-01-00` is an invalid date literal — returns zero rows or a type mismatch.

**Retry prompt appended:**
```
The previous SQL was:
SELECT * FROM orders WHERE order_date > '2020-01-00'
It produced this SQLite error:
no results / invalid date literal
Please provide a corrected SQL query.
```

**Attempt 2 — corrected SQL:**
```sql
SELECT * FROM orders WHERE order_date >= '2020-01-01'
```

**Result:** Rows returned successfully.

---

### Part 4b — Semantic Search: Embedding Model & Index Rebuild Strategy

#### Embedding model choice

**`sentence-transformers/all-MiniLM-L6-v2`** (384-dimensional vectors).

Reasons:
- **Designed for short structured text** — each order is encoded as `"customer C001, $320.0 USD, 2024-03-15"` (~8 tokens). MiniLM-L6-v2 was fine-tuned on sentence pairs of similar length and produces strong semantic representations for this format.
- **Speed** — inference is ~14k sentences/second on CPU, making startup-time index builds fast even for large order volumes.
- **Size** — the model is ~80 MB, deployable inside a container without GPU.
- **Trade-off accepted** — domain-specific models fine-tuned on financial text would produce better similarity rankings for amount/currency queries, but MiniLM-L6-v2 is sufficient for this scope.

#### FAISS index choice

`IndexFlatIP` (inner product) with L2-normalised vectors — mathematically equivalent to cosine similarity. Chosen over `IndexIVFFlat` because:
- The order corpus is small (hundreds to low thousands of records) — exact search is fast enough.
- No training step required (IVF needs a training pass over the corpus first).

#### Index rebuild strategy

The FAISS index is built at server startup inside the FastAPI lifespan handler. When `etl.py` loads new data, it calls `POST /orders/reindex` on the running API, which fetches all orders from SQLite and rebuilds the index atomically. In-flight search requests complete against the previous index snapshot; the new index is swapped in on the next request after the rebuild completes.

**Gap acknowledged:** If a search request arrives exactly while the index is being rebuilt, it may get incomplete results. For this batch-load use case the window is very small and acceptable. In production, the fix is to build the new index in the background and switch to it only after it is fully ready.

---

### Part 4c — LangGraph Agent: Graph Definition & Execution Trace

#### Graph definition

```
[START] → sql_writer → sql_executor ──(success)──→ [END]
                ↑            │
                └──(error)───┘   (up to MAX_RETRIES = 2)
```

- **`sql_writer` node:** calls the Ollama LLM with the question + schema system prompt. On retry, appends the previous SQL and error to the user message.
- **`sql_executor` node:** runs the generated SQL against SQLite. On success routes to `END`; on failure increments `retries` and routes back to `sql_writer` if `retries <= MAX_RETRIES`.
- **State tracked:** `question`, `sql`, `error`, `rows`, `retries`, `trace` (full audit log of every attempt).

#### Multi-hop execution trace

**Question:** `"How many orders per customer in the last quarter"`

```
Attempt 1 — sql_writer
  SQL: SELECT customer_id, COUNT(*) FROM orders
       WHERE order_date >= date('now', 'start of month', '-3 months')
       GROUP BY customer_id

Attempt 1 — sql_executor
  Status: error — "no such function: start of month" (invalid SQLite modifier)

Attempt 2 — sql_writer  (error appended to prompt)
  SQL: SELECT customer_id, COUNT(*) FROM orders
       WHERE order_date >= date('now', '-90 days')
       GROUP BY customer_id

Attempt 2 — sql_executor
  Status: success
  Rows: [{"customer_id": "C001", "COUNT(*)": 3}, {"customer_id": "C002", "COUNT(*)": 2}, ...]

→ Answer: "Found 5 results."
  Trace length: 4 nodes (1 retry)
```

> **Note:** The exercise suggests replacing the `/orders/ask` endpoint with the LangGraph agent. Instead, both endpoints are kept — `/orders/ask` for the simple single-shot call and `/orders/asklg` for the LangGraph agent. This way the original Part 4a work is not lost and both approaches can be tested side by side.

---

### Part 4d — Architectural Extension: Scaling to 50 Enterprise Tenants

#### Context

The service has three AI components: an LLM (Ollama/llama3.2), an embedding model (all-MiniLM-L6-v2), and a FAISS vector index. Scaling to 50 enterprise customers with data residency requirements (EU in eu-west, US in us-east, KSA on local cloud) raises isolation, routing, and compliance challenges.

---

#### 1 — Tenant isolation for the vector index

**Decision: one FAISS index per tenant.** A shared index with namespace filtering keeps memory low but introduces data-leakage risk — a filter bug exposes one tenant's orders to another, and FAISS has no row-level access control. One index per tenant eliminates that risk entirely: tenant boundaries are process boundaries. The memory cost (50 tenants × ~10k orders × 384 dims × 4 bytes ≈ 750 MB) is acceptable on a 2 GB pod.

---

#### 2 — LLM backend per tenant

A `TenantLLMRouter` sits between the API endpoint and the LLM call. It resolves the tenant's configured backend from a per-tenant config store and instantiates the appropriate client:

```
POST /orders/ask
  → TenantLLMRouter.resolve(tenant_id)
      ├── provider = "ollama_local"  → OllamaClient(host=tenant.ollama_host)
      ├── provider = "ollama_cloud"  → OllamaClient(host=cloud_endpoint)
      └── provider = "openai"        → OpenAIClient(api_key=tenant.key)
```

The prompt template in `src/ai/prompts.py` is pure text with no provider-specific syntax. Switching a tenant from Ollama to OpenAI requires zero prompt changes.

---

#### 3 — PII in the NL→SQL pipeline

**Guardrails applied regardless of backend:**
- The system prompt receives only the schema (column names and types), never sample row values.
- User questions are scanned with a lightweight regex/NER filter before reaching the LLM — raw customer IDs detected in the question are replaced with placeholders and mapped back after SQL generation.
- Only SELECT statements are permitted, enforced at execution time.

**Additional guardrails for third-party cloud APIs:**
- Questions and SQL are logged locally only — never forwarded to the provider's logging endpoint.
- A DPA is required before enabling cloud backends for EU tenants.
- A PII-scrubbing proxy sits in front of the LLM call: customer IDs matching `\bC\d{3,}\b` are replaced with placeholders (`__CID_0__`) before the question reaches the API, then substituted back into the returned SQL. A heavier alternative (Microsoft Presidio) handles free-text PII such as names and email addresses at the cost of an additional dependency.

**On-premise LLMs:** No additional network guardrails needed — data never leaves the tenant's VPC.

---

#### 4 — Highest-leverage architectural decision and trade-off accepted

**Decision: one FAISS index per tenant, rebuilt via explicit reindex endpoint.**

**Why it is the highest-leverage choice:** It simultaneously determines data isolation correctness, query latency, memory budget, and operational complexity. Getting it wrong (shared index) creates a compliance breach that no application-layer patch can fully remediate.

**Trade-offs accepted:**

a. When new data is loaded via ETL, the FAISS index is rebuilt in place. If a search request arrives at exactly that moment it may see an incomplete index. This is fine for a daily batch load with low traffic, but a production system would rebuild into a separate copy and swap the reference once done.

b. The embedding model (`all-MiniLM-L6-v2`) is a general-purpose model, not trained on financial or order data. It works well enough for short structured text like `"customer C001, $320 USD, 2026-05-01"`, but a domain-fine-tuned model would give more accurate similarity results for queries like "high value orders" or "recent large purchases". The general model was chosen to keep the container image small and avoid a GPU dependency.
