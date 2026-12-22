"""API Gateway service entrypoint and OpenAI-compatible Chat Completions endpoint."""

import asyncio
import time
from typing import Any

from fastapi import Depends, Header, Query, Response
from fastapi.responses import StreamingResponse

from services.gateway.app.adapters import GeminiProvider, OpenAIProvider
from services.gateway.app.auth import TeamContext, authenticate_request
from services.gateway.app.cache import (
    CacheConfig,
    CacheMetrics,
    get_semantic_cache,
)
from services.gateway.app.errors import (
    GatewayError,
    GatewayTimeoutError,
    ProviderError,
    register_exception_handlers,
)
from services.gateway.app.guardrails import check_blocked_topics
from shared.accounting import get_accounting_service
from services.gateway.app.normalizer import normalize_completion_response
from services.gateway.app.providers import get_provider_registry
from services.gateway.app.routing import (
    ProviderModelConfig,
    get_resilient_router,
    parse_chaos_header,
)
from services.gateway.app.schemas import ChatCompletionRequest, ChatCompletionResponse
from services.gateway.app.streaming import stream_provider_events
from shared.config import get_settings
from shared.health import create_service_app
from shared.tracing import (
    TracePayload,
    generate_request_id,
    generate_trace_id,
    get_trace_store,
    publish_trace_nonblocking,
    safe_api_key_id,
)

app = create_service_app(
    service_name="gateway",
    title="Tomato AI Platform - API Gateway",
)
register_exception_handlers(app)


def register_configured_providers() -> None:
    """Register OpenAI and Gemini adapters when API keys are configured."""
    settings = get_settings()
    registry = get_provider_registry()
    router = get_resilient_router()
    if settings.openai_api_key:
        openai_provider = OpenAIProvider(api_key=settings.openai_api_key)
        registry.register_model(
            settings.openai_default_model,
            openai_provider,
            is_default_auto=True,
        )
        router.register(
            ProviderModelConfig(
                provider_name="openai",
                model_name=settings.openai_default_model,
                provider=openai_provider,
                input_token_price=0.00015,
                output_token_price=0.0006,
                quality_score=0.90,
                measured_latency_ms=250.0,
            )
        )
    if settings.gemini_api_key:
        gemini_provider = GeminiProvider(api_key=settings.gemini_api_key)
        registry.register_model(
            settings.gemini_default_model,
            gemini_provider,
            is_default_auto=not bool(settings.openai_api_key),
        )
        router.register(
            ProviderModelConfig(
                provider_name="gemini",
                model_name=settings.gemini_default_model,
                provider=gemini_provider,
                input_token_price=0.000075,
                output_token_price=0.0003,
                quality_score=0.88,
                measured_latency_ms=200.0,
            )
        )


register_configured_providers()


@app.get("/v1/providers/health", tags=["health"])
async def providers_health() -> dict[str, dict[str, bool]]:
    """Check availability of configured LLM providers."""
    settings = get_settings()
    result: dict[str, dict[str, bool]] = {}
    if settings.openai_api_key:
        ok = await OpenAIProvider(api_key=settings.openai_api_key).health_check()
        result["openai"] = {"configured": True, "available": ok}
    else:
        result["openai"] = {"configured": False, "available": False}

    if settings.gemini_api_key:
        ok = await GeminiProvider(api_key=settings.gemini_api_key).health_check()
        result["gemini"] = {"configured": True, "available": ok}
    else:
        result["gemini"] = {"configured": False, "available": False}

    return result


from services.control_plane.app.main import EvalTeamRequest, EvalTeamResponse, create_eval_team


@app.get("/api/eval/providers", tags=["eval"])
async def eval_providers() -> dict[str, list[str]]:
    """Automated evaluation hook returning registered provider identifiers."""
    return {"providers": get_resilient_router().list_provider_names()}


@app.post("/api/eval/team", response_model=EvalTeamResponse, tags=["eval"])
async def gateway_eval_team(body: EvalTeamRequest | None = None) -> EvalTeamResponse:
    """Automated evaluation hook to provision a team and API key."""
    return await create_eval_team(body)


@app.get("/v1/cache/metrics", response_model=CacheMetrics, tags=["cache"])
async def get_cache_metrics() -> CacheMetrics:
    """Return semantic cache hit/miss metrics and active configuration."""
    return await get_semantic_cache().metrics()


@app.get("/v1/cache/config", response_model=CacheConfig, tags=["cache"])
async def get_cache_config() -> CacheConfig:
    """Return current semantic cache administrator configuration."""
    return get_semantic_cache().config


@app.put("/v1/cache/config", response_model=CacheConfig, tags=["cache"])
async def update_cache_config(config: CacheConfig) -> CacheConfig:
    """Update semantic cache administrator configuration."""
    return get_semantic_cache().update_config(config)


@app.post("/v1/cache/invalidate", tags=["cache"])
async def invalidate_cache(team_id: str | None = None) -> dict[str, int]:
    """Invalidate semantic cache entries globally or for a specific team."""
    removed = await get_semantic_cache().invalidate(team_id=team_id)
    return {"removed": removed}


@app.get("/v1/metrics", tags=["observability"])
async def get_gateway_metrics(team_id: str | None = Query(default=None)) -> dict[str, Any]:
    """Return live observability metrics computed from stored traces."""
    return get_trace_store().compute_metrics(team_id=team_id)


@app.post(
    "/v1/chat/completions",
    response_model=ChatCompletionResponse,
    tags=["chat"],
)
async def chat_completions(
    request: ChatCompletionRequest,
    response: Response,
    team: TeamContext = Depends(authenticate_request),
    x_tomato_chaos: str | None = Header(default=None, alias="X-Tomato-Chaos"),
    x_prompt_version: str = Header(default="v1", alias="X-Prompt-Version"),
    x_tomato_no_cache: bool = Header(default=False, alias="X-Tomato-No-Cache"),
) -> ChatCompletionResponse | StreamingResponse:
    """OpenAI-compatible Chat Completions endpoint with streaming, routing, cache, tracing, and fallback."""
    start = time.perf_counter()
    trace_id = generate_trace_id()
    request_id = generate_request_id()
    response.headers["X-Tomato-Trace-Id"] = trace_id

    chaos_fail_provider = parse_chaos_header(x_tomato_chaos)

    team_acc = get_accounting_service()._teams.get(team.team_id)
    if team_acc and team_acc.blocked_topics:
        combined_text = "\n".join(m.content or "" for m in request.messages)
        matched_topic = check_blocked_topics(combined_text, team_acc.blocked_topics)
        if matched_topic is not None:
            raise GatewayError(
                message=f"Request blocked by team content policy (topic: '{matched_topic}').",
                status_code=400,
                error_type="invalid_request_error",
                code="blocked_topic",
            )

    cache = get_semantic_cache()
    cache_status = "BYPASS"

    if not request.stream:
        cached_resp, cache_status = await cache.get(
            request,
            team_id=team.team_id,
            prompt_version=x_prompt_version,
            no_cache_header=x_tomato_no_cache,
        )
        response.headers["X-Tomato-Cache"] = cache_status
        if cached_resp is not None:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            asyncio.create_task(
                publish_trace_nonblocking(
                    TracePayload(
                        trace_id=trace_id,
                        request_id=request_id,
                        team_id=team.team_id,
                        api_key_id=safe_api_key_id(team.api_key),
                        selected_route=request.model,
                        provider="semantic-cache",
                        model=cached_resp.model,
                        latency_ms=latency_ms,
                        cache_status="HIT",
                        prompt_version=x_prompt_version,
                    )
                )
            )
            return cached_resp

    router = get_resilient_router()

    if not request.stream and router.list_provider_names():
        result = await router.execute(
            request,
            team_id=team.team_id,
            chaos_fail_provider=chaos_fail_provider,
        )
        normalized = normalize_completion_response(result)
        await cache.put(
            request,
            normalized,
            team_id=team.team_id,
            prompt_version=x_prompt_version,
            no_cache_header=x_tomato_no_cache,
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        asyncio.create_task(
            publish_trace_nonblocking(
                TracePayload(
                    trace_id=trace_id,
                    request_id=request_id,
                    team_id=team.team_id,
                    api_key_id=safe_api_key_id(team.api_key),
                    selected_route=request.model,
                    provider=result.provider,
                    model=result.model,
                    input_tokens=result.prompt_tokens,
                    output_tokens=result.completion_tokens,
                    cost_source="provider" if (result.prompt_tokens or result.completion_tokens) else "estimated",
                    latency_ms=latency_ms,
                    cache_status=cache_status,  # type: ignore[arg-type]
                    prompt_version=x_prompt_version,
                )
            )
        )
        return normalized

    registry = get_provider_registry()
    resolved_model, provider = registry.resolve(request.model)
    routed_request = request.model_copy(update={"model": resolved_model})

    if routed_request.stream:
        deltas = provider.stream(routed_request)
        return StreamingResponse(
            stream_provider_events(
                deltas,
                model=resolved_model,
                timeout_seconds=routed_request.timeout_seconds,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    try:
        result = await asyncio.wait_for(
            provider.complete(routed_request),
            timeout=routed_request.timeout_seconds,
        )
    except TimeoutError as exc:
        raise GatewayTimeoutError(routed_request.timeout_seconds) from exc
    except GatewayError:
        raise
    except Exception as exc:
        raise ProviderError(str(exc)) from exc

    normalized = normalize_completion_response(result)
    await cache.put(
        request,
        normalized,
        team_id=team.team_id,
        prompt_version=x_prompt_version,
        no_cache_header=x_tomato_no_cache,
    )
    return normalized
