"""Unit tests for embedding-based semantic caching and correctness isolation."""

import time
import pytest

from services.gateway.app.cache import (
    BaseEmbedder,
    CacheConfig,
    InMemorySemanticCacheStore,
    SemanticCacheService,
)
from services.gateway.app.schemas import (
    ChatCompletionChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    ChoiceMessage,
    FunctionDefinition,
    ToolDefinition,
)


class ControlledEmbedder(BaseEmbedder):
    """Deterministic embedder test double for semantic similarity tests."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    async def embed(self, text: str) -> list[float]:
        if text in self._vectors:
            return self._vectors[text]
        return [0.0, 0.0, 1.0]


def _make_req(
    content: str,
    *,
    model: str = "gpt-4o-mini",
    system: str | None = None,
    temperature: float | None = 0.0,
    max_tokens: int | None = None,
    tools: list[ToolDefinition] | None = None,
) -> ChatCompletionRequest:
    messages: list[ChatMessage] = []
    if system is not None:
        messages.append(ChatMessage(role="system", content=system))
    messages.append(ChatMessage(role="user", content=content))
    return ChatCompletionRequest(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        tools=tools,
    )


def _make_resp(text: str, model: str = "gpt-4o-mini") -> ChatCompletionResponse:
    return ChatCompletionResponse(
        id="chatcmpl-test",
        created=int(time.time()),
        model=model,
        choices=[
            ChatCompletionChoice(
                index=0,
                message=ChoiceMessage(role="assistant", content=text),
                finish_reason="stop",
            )
        ],
    )


def _build_cache(threshold: float = 0.95, ttl_seconds: int = 3600) -> SemanticCacheService:
    embedder = ControlledEmbedder(
        {
            "What is the capital of France?": [1.0, 0.0, 0.0],
            "Tell me the capital of France": [0.98, 0.199, 0.0],  # cosine ~ 0.98
            "How do I boil pasta?": [0.0, 1.0, 0.0],  # cosine = 0.0
            "What is my account balance?": [1.0, 0.0, 0.0],
        }
    )
    return SemanticCacheService(
        store=InMemorySemanticCacheStore(),
        embedder=embedder,
        config=CacheConfig(
            enabled=True,
            similarity_threshold=threshold,
            ttl_seconds=ttl_seconds,
        ),
    )


async def test_identical_and_similar_hits_and_dissimilar_miss() -> None:
    cache = _build_cache(threshold=0.95)
    req1 = _make_req("What is the capital of France?")
    assert (await cache.get(req1, team_id="team-1"))[1] == "MISS"

    await cache.put(req1, _make_resp("Paris"), team_id="team-1")

    # Identical hit
    hit_exact, status_exact = await cache.get(req1, team_id="team-1")
    assert status_exact == "HIT"
    assert hit_exact is not None and hit_exact.choices[0].message.content == "Paris"

    # Similar hit (~0.98 >= 0.95)
    req_sim = _make_req("Tell me the capital of France")
    hit_sim, status_sim = await cache.get(req_sim, team_id="team-1")
    assert status_sim == "HIT"
    assert hit_sim is not None and hit_sim.choices[0].message.content == "Paris"

    # Dissimilar miss (0.0 < 0.95)
    req_diff = _make_req("How do I boil pasta?")
    hit_diff, status_diff = await cache.get(req_diff, team_id="team-1")
    assert status_diff == "MISS"
    assert hit_diff is None

    metrics = await cache.metrics()
    assert metrics.hits == 2
    assert metrics.misses == 2
    assert metrics.hit_rate == 0.5


async def test_team_isolation() -> None:
    cache = _build_cache()
    req = _make_req("What is the capital of France?")
    await cache.put(req, _make_resp("Paris"), team_id="team-a")

    hit_b, status_b = await cache.get(req, team_id="team-b")
    assert status_b == "MISS"
    assert hit_b is None


async def test_prompt_version_and_model_config_isolation() -> None:
    cache = _build_cache()
    req = _make_req("What is the capital of France?", system="Be concise.", temperature=0.0)
    await cache.put(req, _make_resp("Paris"), team_id="team-a", prompt_version="v1")

    # Different prompt version
    assert (await cache.get(req, team_id="team-a", prompt_version="v2"))[1] == "MISS"
    # Different system prompt
    req_sys = _make_req("What is the capital of France?", system="Be poetic.", temperature=0.0)
    assert (await cache.get(req_sys, team_id="team-a", prompt_version="v1"))[1] == "MISS"
    # Different model
    req_model = _make_req("What is the capital of France?", model="gemini-2.5-flash", system="Be concise.", temperature=0.0)
    assert (await cache.get(req_model, team_id="team-a", prompt_version="v1"))[1] == "MISS"
    # Different temperature
    req_temp = _make_req("What is the capital of France?", system="Be concise.", temperature=0.5)
    assert (await cache.get(req_temp, team_id="team-a", prompt_version="v1"))[1] == "MISS"


async def test_ttl_expiry_and_invalidation() -> None:
    cache = _build_cache(ttl_seconds=1)
    req = _make_req("What is the capital of France?")
    await cache.put(req, _make_resp("Paris"), team_id="team-a")
    assert (await cache.get(req, team_id="team-a"))[1] == "HIT"

    time.sleep(1.05)
    assert (await cache.get(req, team_id="team-a"))[1] == "MISS"

    # Explicit invalidation
    cache2 = _build_cache(ttl_seconds=3600)
    await cache2.put(req, _make_resp("Paris"), team_id="team-a")
    removed = await cache2.invalidate(team_id="team-a")
    assert removed == 1
    assert (await cache2.get(req, team_id="team-a"))[1] == "MISS"


async def test_unsafe_and_incompatible_requests_bypass_cache() -> None:
    cache = _build_cache()

    # Personalized/sensitive content
    req_sens = _make_req("What is my account balance?")
    assert (await cache.get(req_sens, team_id="team-a"))[1] == "BYPASS"

    # Tool calls
    tool = ToolDefinition(
        type="function",
        function=FunctionDefinition(name="get_time", description="time", parameters={}),
    )
    req_tool = _make_req("What is the capital of France?", tools=[tool])
    assert (await cache.get(req_tool, team_id="team-a"))[1] == "BYPASS"

    # High temperature
    req_high_temp = _make_req("What is the capital of France?", temperature=1.2)
    assert (await cache.get(req_high_temp, team_id="team-a"))[1] == "BYPASS"

    # Explicit bypass header
    req_ok = _make_req("What is the capital of France?")
    assert (await cache.get(req_ok, team_id="team-a", no_cache_header=True))[1] == "BYPASS"
