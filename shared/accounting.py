"""Team management, hashed API keys, RPM rate limiting, and atomic INR budget accounting."""

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import secrets
import time
from uuid import uuid4


def generate_api_key() -> str:
    """Generate a cryptographically secure API key."""
    return f"tmt_{secrets.token_urlsafe(32)}"


def hash_api_key(raw_key: str) -> str:
    """Return the SHA-256 hex digest of an API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class RateLimitExceededError(Exception):
    """Raised when per-key RPM limit is exceeded."""


class BudgetExceededError(Exception):
    """Raised when a team's INR budget or token limit is exceeded."""


@dataclass
class KeyRecord:
    key_id: str
    team_id: str
    key_hash: str
    key_prefix: str
    rpm_limit: int
    revoked_at: datetime | None = None
    timestamps: deque[float] = field(default_factory=deque)


@dataclass
class TeamAccount:
    team_id: str
    name: str
    budget_inr: Decimal
    spent_inr: Decimal = Decimal("0.0000")
    token_limit: int | None = None
    tokens_used: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    blocked_topics: list[str] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass(frozen=True)
class UsageEntry:
    request_id: str
    team_id: str
    key_id: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    token_source: str
    cost_inr: Decimal


class AccountingService:
    """Transactional in-memory + DB-compatible accounting, rate-limit, and budget engine."""

    def __init__(self) -> None:
        self._teams: dict[str, TeamAccount] = {}
        self._keys_by_hash: dict[str, KeyRecord] = {}
        self._charged_request_ids: set[str] = set()
        self._usage_log: list[UsageEntry] = []

    def create_team_with_key(
        self,
        *,
        name: str | None = None,
        rpm: int = 60,
        budget_inr: Decimal | float | int = Decimal("1000"),
        token_limit: int | None = None,
        blocked_topics: list[str] | None = None,
    ) -> tuple[TeamAccount, str]:
        team_id = str(uuid4())
        team_name = name or f"team-{team_id[:8]}"
        budget_dec = Decimal(str(budget_inr)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

        team = TeamAccount(
            team_id=team_id,
            name=team_name,
            budget_inr=budget_dec,
            token_limit=token_limit,
            blocked_topics=list(blocked_topics or []),
        )
        self._teams[team_id] = team

        raw_key = generate_api_key()
        key_hash = hash_api_key(raw_key)
        self._keys_by_hash[key_hash] = KeyRecord(
            key_id=str(uuid4()),
            team_id=team_id,
            key_hash=key_hash,
            key_prefix=raw_key[:10],
            rpm_limit=rpm,
        )
        return team, raw_key

    def validate_key(self, raw_key: str) -> tuple[TeamAccount, KeyRecord] | None:
        key_hash = hash_api_key(raw_key)
        rec = self._keys_by_hash.get(key_hash)
        if rec is None or rec.revoked_at is not None:
            return None
        team = self._teams.get(rec.team_id)
        if team is None:
            return None
        return team, rec

    def revoke_key(self, raw_key: str) -> bool:
        key_hash = hash_api_key(raw_key)
        rec = self._keys_by_hash.get(key_hash)
        if rec is None:
            return False
        rec.revoked_at = datetime.now(timezone.utc)
        return True

    def check_and_record_rpm(self, key_rec: KeyRecord) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        while key_rec.timestamps and key_rec.timestamps[0] < cutoff:
            key_rec.timestamps.popleft()
        if len(key_rec.timestamps) >= key_rec.rpm_limit:
            raise RateLimitExceededError(
                f"Rate limit exceeded: {key_rec.rpm_limit} requests per minute."
            )
        key_rec.timestamps.append(now)

    @staticmethod
    def calculate_cost_inr(
        *,
        input_tokens: int,
        output_tokens: int,
        input_price_per_1k_usd: float,
        output_price_per_1k_usd: float,
        usd_to_inr: float = 84.0,
    ) -> Decimal:
        in_cost = (Decimal(input_tokens) / Decimal(1000)) * Decimal(str(input_price_per_1k_usd))
        out_cost = (Decimal(output_tokens) / Decimal(1000)) * Decimal(str(output_price_per_1k_usd))
        total_inr = (in_cost + out_cost) * Decimal(str(usd_to_inr))
        return total_inr.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

    async def authorize_and_reserve(
        self,
        *,
        team_id: str,
        estimated_cost_inr: Decimal = Decimal("0.0000"),
        estimated_tokens: int = 0,
    ) -> None:
        team = self._teams[team_id]
        async with team.lock:
            if team.spent_inr + estimated_cost_inr > team.budget_inr:
                raise BudgetExceededError(
                    f"Team INR budget exhausted ({team.spent_inr}/{team.budget_inr} INR)."
                )
            if team.token_limit is not None and (team.tokens_used + estimated_tokens > team.token_limit):
                raise BudgetExceededError(
                    f"Team token limit exhausted ({team.tokens_used}/{team.token_limit})."
                )

    async def record_usage(
        self,
        *,
        request_id: str,
        team_id: str,
        key_id: str,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cost_inr: Decimal,
        token_source: str = "provider",
    ) -> bool:
        """Atomically record usage; returns False if request_id was already charged."""
        team = self._teams[team_id]
        async with team.lock:
            if request_id in self._charged_request_ids:
                return False
            if team.spent_inr + cost_inr > team.budget_inr:
                raise BudgetExceededError(
                    f"Team INR budget exceeded ({team.spent_inr + cost_inr}/{team.budget_inr} INR)."
                )
            total_tokens = input_tokens + output_tokens
            if team.token_limit is not None and (team.tokens_used + total_tokens > team.token_limit):
                raise BudgetExceededError(
                    f"Team token limit exceeded ({team.tokens_used + total_tokens}/{team.token_limit})."
                )

            self._charged_request_ids.add(request_id)
            team.spent_inr = (team.spent_inr + cost_inr).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            team.input_tokens += input_tokens
            team.output_tokens += output_tokens
            team.tokens_used += total_tokens
            self._usage_log.append(
                UsageEntry(
                    request_id=request_id,
                    team_id=team_id,
                    key_id=key_id,
                    provider=provider,
                    model=model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    token_source=token_source,
                    cost_inr=cost_inr,
                )
            )
            return True

    def get_team_stats(self, team_id: str) -> dict | None:
        team = self._teams.get(team_id)
        if team is None:
            return None
        return {
            "team_id": team.team_id,
            "name": team.name,
            "budget_inr": float(team.budget_inr),
            "spent_inr": float(team.spent_inr),
            "remaining_inr": float(team.budget_inr - team.spent_inr),
            "tokens_used": team.tokens_used,
            "input_tokens": team.input_tokens,
            "output_tokens": team.output_tokens,
            "token_limit": team.token_limit,
        }


_default_accounting = AccountingService()


def get_accounting_service() -> AccountingService:
    """Return the active AccountingService."""
    return _default_accounting
