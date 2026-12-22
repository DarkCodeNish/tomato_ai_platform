# Tomato AI Platform

**The LLM Gateway 40 Teams Ship On** — A multi-service, OpenAI-compatible AI infrastructure platform with intelligent routing, resilience, semantic caching, INR budget accounting, versioned prompts, background evaluations, asynchronous tracing, and an agentic refund resolution demo.

## Architecture

```mermaid
flowchart LR
    Client["Teams / Admin Dashboard (:3000)"] --> GW["API Gateway (:8000)"]
    Client --> CP["Control Plane (:8001)"]
    Client --> ER["Evaluation Runner (:8003)"]
    Client --> RA["Refund Agent (:8004)"]

    RA -->|POST /v1/chat/completions| GW
    GW --> OAI["OpenAI API"]
    GW --> GEM["Google Gemini API"]

    GW -->|XADD non-blocking| RS["Redis Streams (:6379)"]
    RS --> TW["Async Trace Worker (:8002)"]
    TW --> PG["PostgreSQL + pgvector (:5432)"]

    GW --> PG
    CP --> PG
    ER --> PG
    GW --> RD["Redis (:6379)"]
```

## Services

| Service | Port | Responsibility |
| --- | --- | --- |
| API Gateway | `8000` | `POST /v1/chat/completions`, auth, routing, fallback, chaos hook, semantic cache, guardrails |
| Control Plane | `8001` | Teams, hashed API keys, INR budgets, prompt registry, admin endpoints |
| Async Trace Worker | `8002` | Redis Streams consumer, PII-safe trace storage, metrics & retention |
| Evaluation Runner | `8003` | Non-blocking background evaluation jobs (`prompt_versions × models`) |
| Refund Resolution Agent | `8004` | Multi-step tool-calling agent routing exclusively through the Gateway |
| Admin Dashboard | `3000` | React + TypeScript + Tailwind CSS live dashboard (9 pages) |
| PostgreSQL + pgvector | `5432` | Relational state + `Vector(1536)` semantic cache |
| Redis | `6379` | Cache, rate limits, and Redis Streams |

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Edit .env to set OPENAI_API_KEY, GEMINI_API_KEY, ADMIN_API_KEY, and ENABLE_EVAL_HOOKS (true for evals only)
docker compose up --build
```

For production overrides:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | `tomato_ai` / `tomato` / dev password | PostgreSQL credentials |
| `DATABASE_URL` | `postgresql+asyncpg://...` | Async SQLAlchemy connection string |
| `REDIS_URL` | `redis://redis:6379/0` | Redis connection URL |
| `TRACE_STREAM_KEY` | `tomato:traces` | Redis Stream key for async traces |
| `OPENAI_API_KEY` / `OPENAI_DEFAULT_MODEL` | `""` / `gpt-4o-mini` | OpenAI credentials and default model |
| `GEMINI_API_KEY` / `GEMINI_DEFAULT_MODEL` | `""` / `gemini-2.5-flash` | Gemini credentials and default model |
| `ENABLE_EVAL_HOOKS` | `false` | Gates `POST /api/eval/team` |
| `ADMIN_API_KEY` | `""` | Protects admin routes via `X-Admin-Token` when set |
| `USD_TO_INR_RATE` | `84.0` | Currency conversion rate for cost accounting |
| `SEMANTIC_CACHE_ENABLED` | `true` | Enable/disable pgvector semantic caching |
| `SEMANTIC_CACHE_SIMILARITY_THRESHOLD` | `0.95` | Conservative cosine similarity threshold |
| `SEMANTIC_CACHE_TTL_SECONDS` | `3600` | Semantic cache TTL |

## Automated Evaluation Hooks

| Endpoint | Gate | Contract |
| --- | --- | --- |
| `POST /api/eval/team` | `ENABLE_EVAL_HOOKS=true` | Body `{ "rpm": 60, "budget_inr": 1000, "blocked_topics": [] }` → returns `{ "api_key": "..." }` |
| `GET /api/eval/providers` | Public | Returns `{ "providers": ["openai", "gemini"] }` matching `X-Tomato-Chaos` IDs |
| `POST /v1/chat/completions` | Bearer API Key | OpenAI-compatible, supports `model="auto"`, SSE streaming, tools, `X-Tomato-Chaos: fail-provider=<name>` |

## Example API Requests

```bash
# Provision an eval team (requires ENABLE_EVAL_HOOKS=true)
curl -X POST http://localhost:8000/api/eval/team \
  -H "Content-Type: application/json" \
  -d '{"rpm": 60, "budget_inr": 1000, "blocked_topics": ["crypto"]}'

# Non-streaming completion with auto routing
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "Hello"}]}'

# Streaming SSE request with chaos fallback
curl -N -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "X-Tomato-Chaos: fail-provider=openai" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "stream": true, "messages": [{"role": "user", "content": "Hi"}]}'
```

## Key API Groups

- **Gateway (`:8000`)**: `POST /v1/chat/completions`, `GET /v1/providers/health`, `GET /v1/metrics`, `GET /api/eval/providers`, `POST /api/eval/team`, `GET /v1/cache/metrics`, `GET/PUT /v1/cache/config`, `POST /v1/cache/invalidate`
- **Control Plane (`:8001`)**: `/v1/teams`, `/v1/api-keys`, `/v1/budgets`, `/v1/prompts`, `/api/eval/team`
- **Trace Worker (`:8002`)**: `GET /v1/traces`, `GET /v1/traces/metrics`, `GET /v1/traces/worker-health`, `POST /v1/traces/retention/prune`
- **Eval Runner (`:8003`)**: `/v1/evals/datasets`, `/v1/evals/runs`, `/v1/evals/runs/{id}/results`, `/v1/evals/runs/{id}/compare`
- **Refund Agent (`:8004`)**: `GET /v1/refunds/orders`, `POST /v1/refunds/chat`, `GET /v1/refunds/activity`

## Testing & Load Testing

```bash
pip install -e ".[dev]"
pytest -v

# Real-provider integration tests (skipped automatically if keys are unset)
pytest tests/test_providers_integration.py -v

# 50 concurrent streaming requests load test
python scripts/load_test_streaming.py --url http://localhost:8000 --api-key YOUR_API_KEY --concurrency 50
```

## Dashboard Screenshots

> Capture screenshots of all 9 dashboard pages (`Overview`, `Teams`, `API Keys`, `Providers`, `Budgets`, `Prompt Registry`, `Evaluations`, `Tracing`, `Refund Agent`) after starting the stack locally with `docker compose up --build`. No fabricated screenshots are committed.

## Security Checklist

- `.env` and secret keys are excluded via `.gitignore`.
- API keys are cryptographically generated (`tmt_*`) and stored only as SHA-256 hashes.
- Raw API keys and raw PII/prompt bodies are excluded from async traces.
- `POST /api/eval/team` is disabled (`404`) unless `ENABLE_EVAL_HOOKS=true`.
- Admin endpoints enforce `X-Admin-Token` when `ADMIN_API_KEY` is configured.
- Configure HTTPS termination (reverse proxy / cloud load balancer) and restrict CORS `allow_origins` before public production exposure.

## Known Limitations

- In-memory stores back runtime state in `AccountingService`, `PromptRegistryService`, `EvalRunnerService`, and `TraceStore` alongside full SQLAlchemy models and Alembic migrations (`0001`–`0005`).
- Real-provider integration tests, Docker Compose startup, frontend production build, and 50-concurrency streaming load test were not executed in the offline sandbox environment used to author this repository.

## Feature-to-Evaluation Mapping

See [SUBMISSION_REPORT.md](SUBMISSION_REPORT.md) for the complete requirement-to-implementation-and-test matrix.
