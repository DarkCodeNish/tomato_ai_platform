"""Embedding-based semantic caching with strict team & compatibility isolation."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import re
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from services.gateway.app.schemas import ChatCompletionRequest, ChatCompletionResponse
from shared.config import get_settings
from shared.models import SemanticCacheEntry

# Conservative patterns indicating personalized or sensitive requests that must NOT be cached.
_SENSITIVE_PATTERNS = re.compile(
    r"(\bmy\s+(account|order|password|balance|refund|invoice|address|email|phone|ssn|card)\b"
    r"|\b[\w.+-]+@[\w-]+\.[\w.-]+\b"
    r"|\b\d{3}-\d{2}-\d{4}\b"
    r"|\b(?:sk|tmt)_[A-Za-z0-9_-]{12,}\b)",
    re.IGNORECASE,
)


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def extract_prompt_components(request: ChatCompletionRequest) -> tuple[str, str]:
    """Extract (system_prompt, user_text) from a ChatCompletionRequest."""
    system_parts: list[str] = []
    user_parts: list[str] = []
    for msg in request.messages:
        content = msg.content or ""
        if msg.role == "system":
            system_parts.append(content)
        elif msg.role == "user":
            user_parts.append(content)
        elif msg.role == "assistant":
            user_parts.append(f"assistant:{content}")
    return "\n".join(system_parts), "\n".join(user_parts).strip()


def build_compatibility_key(
    request: ChatCompletionRequest,
    *,
    team_id: str,
    prompt_version: str = "v1",
) -> str:
    """Build a deterministic SHA-256 cache compatibility key.

    Includes every parameter that can affect response correctness so that
    similar user messages with incompatible contexts never collide.
    """
    system_prompt, _ = extract_prompt_components(request)
    payload: dict[str, Any] = {
        "team_id": team_id,
        "system_prompt": system_prompt,
        "prompt_version": prompt_version,
        "model": request.model,
        "temperature": request.temperature if request.temperature is not None else 1.0,
        "max_tokens": request.max_tokens,
        "tools": [t.model_dump() for t in request.tools] if request.tools else None,
        "tool_choice": request.tool_choice,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def is_cache_eligible(
    request: ChatCompletionRequest,
    *,
    no_cache_header: bool = False,
) -> tuple[bool, str | None]:
    """Return (eligible, reason) conservatively excluding unsafe/non-deterministic requests."""
    if no_cache_header:
        return False, "bypass_header"
    if request.stream:
        return False, "streaming_request"
    if request.tools or request.tool_choice is not None:
        return False, "tool_calling_request"
    if request.temperature is not None and request.temperature > 0.7:
        return False, "high_temperature"
    _, user_text = extract_prompt_components(request)
    if not user_text:
        return False, "empty_prompt"
    if _SENSITIVE_PATTERNS.search(user_text):
        return False, "sensitive_or_personalized_content"
    return True, None


class BaseEmbedder(ABC):
    """Abstract interface for generating text embeddings."""

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """Return an embedding vector for the given text."""


class CacheConfig(BaseModel):
    """Administrator-configurable semantic cache settings."""

    enabled: bool = True
    similarity_threshold: float = Field(default=0.95, ge=0.0, le=1.0)
    ttl_seconds: int = Field(default=3600, gt=0)


class CacheMetrics(BaseModel):
    """Semantic cache hit/miss telemetry."""

    enabled: bool
    hits: int
    misses: int
    bypasses: int
    hit_rate: float
    invalidations: int
    similarity_threshold: float
    ttl_seconds: int
    entries_count: int


@dataclass
class _MemoryEntry:
    entry_id: str
    team_id: str
    compatibility_key: str
    prompt_text: str
    model: str
    prompt_version: str
    response_json: dict[str, Any]
    embedding: list[float]
    expires_at: datetime
    hit_count: int = 0


class BaseSemanticCacheStore(ABC):
    """Storage backend interface for team-isolated semantic cache entries."""

    @abstractmethod
    async def lookup(
        self,
        *,
        team_id: str,
        compatibility_key: str,
        embedding: list[float],
        similarity_threshold: float,
    ) -> tuple[dict[str, Any], float] | None:
        """Return (response_json, similarity) for best valid match, or None."""

    @abstractmethod
    async def store(
        self,
        *,
        team_id: str,
        compatibility_key: str,
        prompt_text: str,
        model: str,
        prompt_version: str,
        response_json: dict[str, Any],
        embedding: list[float],
        ttl_seconds: int,
    ) -> str:
        """Persist a new cache entry and return its ID."""

    @abstractmethod
    async def invalidate_team(self, team_id: str) -> int:
        """Delete all entries for a single team and return removed count."""

    @abstractmethod
    async def invalidate_all(self) -> int:
        """Delete all cache entries and return removed count."""

    @abstractmethod
    async def count(self) -> int:
        """Return current number of stored cache entries."""


class InMemorySemanticCacheStore(BaseSemanticCacheStore):
    """In-memory semantic cache store for unit tests and local dev."""

    def __init__(self) -> None:
        self._entries: dict[str, _MemoryEntry] = {}

    async def lookup(
        self,
        *,
        team_id: str,
        compatibility_key: str,
        embedding: list[float],
        similarity_threshold: float,
    ) -> tuple[dict[str, Any], float] | None:
        now = datetime.now(timezone.utc)
        best_entry: _MemoryEntry | None = None
        best_sim = -1.0

        for entry in list(self._entries.values()):
            if entry.expires_at <= now:
                self._entries.pop(entry.entry_id, None)
                continue
            if entry.team_id != team_id or entry.compatibility_key != compatibility_key:
                continue
            sim = cosine_similarity(embedding, entry.embedding)
            if sim >= similarity_threshold and sim > best_sim:
                best_sim = sim
                best_entry = entry

        if best_entry is None:
            return None
        best_entry.hit_count += 1
        return best_entry.response_json, best_sim

    async def store(
        self,
        *,
        team_id: str,
        compatibility_key: str,
        prompt_text: str,
        model: str,
        prompt_version: str,
        response_json: dict[str, Any],
        embedding: list[float],
        ttl_seconds: int,
    ) -> str:
        entry_id = str(uuid4())
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
        self._entries[entry_id] = _MemoryEntry(
            entry_id=entry_id,
            team_id=team_id,
            compatibility_key=compatibility_key,
            prompt_text=prompt_text,
            model=model,
            prompt_version=prompt_version,
            response_json=response_json,
            embedding=embedding,
            expires_at=expires_at,
        )
        return entry_id

    async def invalidate_team(self, team_id: str) -> int:
        to_delete = [eid for eid, e in self._entries.items() if e.team_id == team_id]
        for eid in to_delete:
            self._entries.pop(eid, None)
        return len(to_delete)

    async def invalidate_all(self) -> int:
        removed = len(self._entries)
        self._entries.clear()
        return removed

    async def count(self) -> int:
        now = datetime.now(timezone.utc)
        expired = [eid for eid, e in self._entries.items() if e.expires_at <= now]
        for eid in expired:
            self._entries.pop(eid, None)
        return len(self._entries)


class PgVectorSemanticCacheStore(BaseSemanticCacheStore):
    """PostgreSQL + pgvector semantic cache store."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lookup(
        self,
        *,
        team_id: str,
        compatibility_key: str,
        embedding: list[float],
        similarity_threshold: float,
    ) -> tuple[dict[str, Any], float] | None:
        vec_literal = "[" + ",".join(str(x) for x in embedding) + "]"
        stmt = text(
            """
            SELECT id, response_json, 1 - (embedding <=> CAST(:vec AS vector)) AS similarity
            FROM semantic_cache_entries
            WHERE team_id = :team_id
              AND compatibility_key = :compatibility_key
              AND expires_at > NOW()
              AND 1 - (embedding <=> CAST(:vec AS vector)) >= :threshold
            ORDER BY embedding <=> CAST(:vec AS vector)
            LIMIT 1
            """
        )
        result = await self._session.execute(
            stmt,
            {
                "vec": vec_literal,
                "team_id": team_id,
                "compatibility_key": compatibility_key,
                "threshold": similarity_threshold,
            },
        )
        row = result.first()
        if row is None:
            return None
        await self._session.execute(
            text(
                "UPDATE semantic_cache_entries SET hit_count = hit_count + 1 WHERE id = :id"
            ),
            {"id": row.id},
        )
        await self._session.commit()
        return row.response_json, float(row.similarity)

    async def store(
        self,
        *,
        team_id: str,
        compatibility_key: str,
        prompt_text: str,
        model: str,
        prompt_version: str,
        response_json: dict[str, Any],
        embedding: list[float],
        ttl_seconds: int,
    ) -> str:
        entry = SemanticCacheEntry(
            team_id=team_id,
            compatibility_key=compatibility_key,
            prompt_text=prompt_text,
            model=model,
            prompt_version=prompt_version,
            response_json=response_json,
            embedding=embedding,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds),
        )
        self._session.add(entry)
        await self._session.commit()
        return entry.id

    async def invalidate_team(self, team_id: str) -> int:
        res = await self._session.execute(
            delete(SemanticCacheEntry).where(SemanticCacheEntry.team_id == team_id)
        )
        await self._session.commit()
        return res.rowcount or 0

    async def invalidate_all(self) -> int:
        res = await self._session.execute(delete(SemanticCacheEntry))
        await self._session.commit()
        return res.rowcount or 0

    async def count(self) -> int:
        res = await self._session.execute(
            select(SemanticCacheEntry).where(
                SemanticCacheEntry.expires_at > datetime.now(timezone.utc)
            )
        )
        return len(res.scalars().all())


@dataclass
class SemanticCacheService:
    """Coordinates eligibility, compatibility keys, embeddings, storage, and metrics."""

    store: BaseSemanticCacheStore = field(default_factory=InMemorySemanticCacheStore)
    embedder: BaseEmbedder | None = None
    config: CacheConfig = field(
        default_factory=lambda: CacheConfig(
            enabled=get_settings().semantic_cache_enabled,
            similarity_threshold=get_settings().semantic_cache_similarity_threshold,
            ttl_seconds=get_settings().semantic_cache_ttl_seconds,
        )
    )
    hits: int = 0
    misses: int = 0
    bypasses: int = 0
    invalidations: int = 0

    def update_config(self, new_config: CacheConfig) -> CacheConfig:
        self.config = new_config
        return self.config

    async def get(
        self,
        request: ChatCompletionRequest,
        *,
        team_id: str,
        prompt_version: str = "v1",
        no_cache_header: bool = False,
    ) -> tuple[ChatCompletionResponse | None, str]:
        """Look up a cached response. Returns (response_or_none, status_header)."""
        if not self.config.enabled or self.embedder is None:
            self.bypasses += 1
            return None, "BYPASS"

        eligible, _reason = is_cache_eligible(request, no_cache_header=no_cache_header)
        if not eligible:
            self.bypasses += 1
            return None, "BYPASS"

        _, user_text = extract_prompt_components(request)
        compat_key = build_compatibility_key(
            request, team_id=team_id, prompt_version=prompt_version
        )
        embedding = await self.embedder.embed(user_text)
        found = await self.store.lookup(
            team_id=team_id,
            compatibility_key=compat_key,
            embedding=embedding,
            similarity_threshold=self.config.similarity_threshold,
        )
        if found is None:
            self.misses += 1
            return None, "MISS"

        self.hits += 1
        response_json, _sim = found
        return ChatCompletionResponse.model_validate(response_json), "HIT"

    async def put(
        self,
        request: ChatCompletionRequest,
        response: ChatCompletionResponse,
        *,
        team_id: str,
        prompt_version: str = "v1",
        no_cache_header: bool = False,
    ) -> str | None:
        """Store an eligible completion response in the semantic cache."""
        if not self.config.enabled or self.embedder is None:
            return None
        eligible, _reason = is_cache_eligible(request, no_cache_header=no_cache_header)
        if not eligible:
            return None

        _, user_text = extract_prompt_components(request)
        compat_key = build_compatibility_key(
            request, team_id=team_id, prompt_version=prompt_version
        )
        embedding = await self.embedder.embed(user_text)
        return await self.store.store(
            team_id=team_id,
            compatibility_key=compat_key,
            prompt_text=user_text,
            model=response.model,
            prompt_version=prompt_version,
            response_json=response.model_dump(),
            embedding=embedding,
            ttl_seconds=self.config.ttl_seconds,
        )

    async def invalidate(self, *, team_id: str | None = None) -> int:
        if team_id is not None:
            removed = await self.store.invalidate_team(team_id)
        else:
            removed = await self.store.invalidate_all()
        self.invalidations += removed
        return removed

    async def metrics(self) -> CacheMetrics:
        total = self.hits + self.misses
        hit_rate = (self.hits / total) if total > 0 else 0.0
        return CacheMetrics(
            enabled=self.config.enabled,
            hits=self.hits,
            misses=self.misses,
            bypasses=self.bypasses,
            hit_rate=round(hit_rate, 4),
            invalidations=self.invalidations,
            similarity_threshold=self.config.similarity_threshold,
            ttl_seconds=self.config.ttl_seconds,
            entries_count=await self.store.count(),
        )


_default_cache_service = SemanticCacheService()


def get_semantic_cache() -> SemanticCacheService:
    """Return the active SemanticCacheService."""
    return _default_cache_service
