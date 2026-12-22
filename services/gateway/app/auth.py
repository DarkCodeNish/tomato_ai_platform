"""Per-team Bearer API key authentication."""

from dataclasses import dataclass
from fastapi import Header

from services.gateway.app.errors import AuthenticationError, RateLimitOrBudgetError
from shared.accounting import (
    BudgetExceededError,
    RateLimitExceededError,
    get_accounting_service,
)


@dataclass(frozen=True)
class TeamContext:
    """Authenticated team identity attached to a gateway request."""

    team_id: str
    team_name: str
    api_key: str


class ApiKeyStore:
    """In-memory per-team API key store (backed by Control Plane DB in production)."""

    def __init__(self, keys: dict[str, TeamContext] | None = None) -> None:
        self._keys: dict[str, TeamContext] = keys or {}

    def register(self, api_key: str, team_id: str, team_name: str) -> None:
        self._keys[api_key] = TeamContext(
            team_id=team_id,
            team_name=team_name,
            api_key=api_key,
        )

    def authenticate(self, api_key: str) -> TeamContext | None:
        return self._keys.get(api_key)


_default_store = ApiKeyStore()


def get_api_key_store() -> ApiKeyStore:
    """Return the active API key store."""
    return _default_store


def extract_bearer_token(authorization: str | None) -> str:
    """Extract Bearer token from Authorization header."""
    if not authorization:
        raise AuthenticationError("Missing Authorization header.")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthenticationError("Authorization header must be 'Bearer <API_KEY>'.")
    return parts[1].strip()


async def authenticate_request(
    authorization: str | None = Header(default=None),
) -> TeamContext:
    """FastAPI dependency that validates the per-team Bearer API key and enforces RPM/budget."""
    token = extract_bearer_token(authorization)
    team = get_api_key_store().authenticate(token)
    if team is not None:
        return team

    accounting = get_accounting_service()
    validated = accounting.validate_key(token)
    if validated is None:
        raise AuthenticationError("Invalid API key.")

    team_acc, key_rec = validated
    try:
        accounting.check_and_record_rpm(key_rec)
        await accounting.authorize_and_reserve(team_id=team_acc.team_id)
    except RateLimitExceededError as exc:
        raise RateLimitOrBudgetError(str(exc), code="rate_limit_exceeded") from exc
    except BudgetExceededError as exc:
        raise RateLimitOrBudgetError(str(exc), code="budget_exceeded") from exc

    return TeamContext(
        team_id=team_acc.team_id,
        team_name=team_acc.name,
        api_key=token,
    )
