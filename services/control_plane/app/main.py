"""Control Plane service entrypoint."""

from datetime import datetime, timezone
from decimal import Decimal
import os
from typing import Any

from fastapi import Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from shared.accounting import get_accounting_service
from shared.config import get_settings
from shared.health import create_service_app
from shared.prompt_registry import (
    PromptRecord,
    PromptVersionRecord,
    get_prompt_registry,
)

app = create_service_app(
    service_name="control-plane",
    title="Tomato AI Platform - Control Plane",
)


def require_admin(x_admin_token: str | None = Header(default=None, alias="X-Admin-Token")) -> None:
    """Enforce admin token when ADMIN_API_KEY is configured."""
    expected = os.getenv("ADMIN_API_KEY", "")
    if expected and x_admin_token != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Admin-Token.",
        )


class EvalTeamRequest(BaseModel):
    """Optional request body for POST /api/eval/team."""

    rpm: int = Field(default=60, gt=0)
    budget_inr: float = Field(default=1000.0, ge=0.0)
    blocked_topics: list[str] = Field(default_factory=list)


class EvalTeamResponse(BaseModel):
    """Response for POST /api/eval/team."""

    api_key: str


@app.post("/api/eval/team", response_model=EvalTeamResponse, tags=["eval"])
async def create_eval_team(body: EvalTeamRequest | None = None) -> EvalTeamResponse:
    """Create a team and API key for automated evaluation (requires ENABLE_EVAL_HOOKS=true)."""
    if not get_settings().enable_eval_hooks:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evaluation hooks are disabled.",
        )
    req = body or EvalTeamRequest()
    _team, raw_key = get_accounting_service().create_team_with_key(
        rpm=req.rpm,
        budget_inr=req.budget_inr,
        blocked_topics=req.blocked_topics,
    )
    return EvalTeamResponse(api_key=raw_key)


@app.get("/v1/teams/{team_id}/usage", tags=["teams"])
async def get_team_usage(team_id: str) -> dict:
    """Return team budget and token usage statistics."""
    stats = get_accounting_service().get_team_stats(team_id)
    if stats is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found.")
    return stats


class CreateTeamRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    rpm: int = Field(default=60, gt=0)
    budget_inr: float = Field(default=1000.0, ge=0.0)
    token_limit: int | None = Field(default=None, gt=0)
    blocked_topics: list[str] = Field(default_factory=list)


class UpdateTeamRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    budget_inr: float | None = Field(default=None, ge=0.0)
    token_limit: int | None = Field(default=None, gt=0)


@app.get("/v1/teams", tags=["teams"], dependencies=[Depends(require_admin)])
async def list_teams() -> list[dict[str, Any]]:
    svc = get_accounting_service()
    return [svc.get_team_stats(tid) for tid in list(svc._teams.keys())]  # type: ignore[misc]


@app.post("/v1/teams", status_code=201, tags=["teams"], dependencies=[Depends(require_admin)])
async def create_team(body: CreateTeamRequest) -> dict[str, Any]:
    svc = get_accounting_service()
    team, raw_key = svc.create_team_with_key(
        name=body.name,
        rpm=body.rpm,
        budget_inr=body.budget_inr,
        token_limit=body.token_limit,
        blocked_topics=body.blocked_topics,
    )
    return {"team": svc.get_team_stats(team.team_id), "api_key": raw_key}


@app.patch("/v1/teams/{team_id}", tags=["teams"], dependencies=[Depends(require_admin)])
async def update_team(team_id: str, body: UpdateTeamRequest) -> dict[str, Any]:
    svc = get_accounting_service()
    team = svc._teams.get(team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found.")
    if body.name is not None:
        team.name = body.name
    if body.budget_inr is not None:
        team.budget_inr = Decimal(str(body.budget_inr))
    if body.token_limit is not None:
        team.token_limit = body.token_limit
    return svc.get_team_stats(team_id) or {}


@app.get("/v1/api-keys", tags=["api-keys"], dependencies=[Depends(require_admin)])
async def list_api_keys() -> list[dict[str, Any]]:
    svc = get_accounting_service()
    return [
        {
            "key_id": rec.key_id,
            "team_id": rec.team_id,
            "key_prefix": rec.key_prefix,
            "key_hash": rec.key_hash,
            "rpm_limit": rec.rpm_limit,
            "status": "revoked" if rec.revoked_at else "active",
            "revoked_at": rec.revoked_at.isoformat() if rec.revoked_at else None,
        }
        for rec in svc._keys_by_hash.values()
    ]


@app.post("/v1/api-keys/{key_hash}/revoke", tags=["api-keys"], dependencies=[Depends(require_admin)])
async def revoke_api_key_by_hash(key_hash: str) -> dict[str, str]:
    svc = get_accounting_service()
    rec = svc._keys_by_hash.get(key_hash)
    if rec is None:
        raise HTTPException(status_code=404, detail="API key not found.")
    rec.revoked_at = datetime.now(timezone.utc)
    return {"status": "revoked", "key_id": rec.key_id}


@app.get("/v1/budgets", tags=["budgets"], dependencies=[Depends(require_admin)])
async def list_budgets() -> list[dict[str, Any]]:
    svc = get_accounting_service()
    items: list[dict[str, Any]] = []
    for team in svc._teams.values():
        pct = float((team.spent_inr / team.budget_inr) * 100) if team.budget_inr > 0 else 0.0
        keys = [k for k in svc._keys_by_hash.values() if k.team_id == team.team_id]
        items.append(
            {
                "team_id": team.team_id,
                "name": team.name,
                "budget_inr": float(team.budget_inr),
                "spent_inr": float(team.spent_inr),
                "utilization_pct": round(pct, 1),
                "tokens_used": team.tokens_used,
                "token_limit": team.token_limit,
                "rpm_limit": keys[0].rpm_limit if keys else 60,
                "alert": pct >= 80.0,
            }
        )
    return items


class CreatePromptRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class CreatePromptVersionRequest(BaseModel):
    template: str = Field(min_length=1)
    system_prompt: str | None = None
    variables: list[str] | None = None


@app.post("/v1/prompts", response_model=PromptRecord, status_code=201, tags=["prompts"])
async def create_prompt(body: CreatePromptRequest) -> PromptRecord:
    try:
        return get_prompt_registry().create_prompt(
            name=body.name, description=body.description
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/prompts", response_model=list[PromptRecord], tags=["prompts"])
async def list_prompts() -> list[PromptRecord]:
    return get_prompt_registry().list_prompts()


@app.post(
    "/v1/prompts/{prompt_id}/versions",
    response_model=PromptVersionRecord,
    status_code=201,
    tags=["prompts"],
)
async def create_prompt_version(
    prompt_id: str, body: CreatePromptVersionRequest
) -> PromptVersionRecord:
    try:
        return get_prompt_registry().create_version(
            prompt_id,
            template=body.template,
            system_prompt=body.system_prompt,
            variables=body.variables,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(
    "/v1/prompts/{prompt_id}/versions",
    response_model=list[PromptVersionRecord],
    tags=["prompts"],
)
async def list_prompt_versions(prompt_id: str) -> list[PromptVersionRecord]:
    try:
        return get_prompt_registry().list_versions(prompt_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(
    "/v1/prompts/{prompt_id}/active",
    response_model=PromptVersionRecord,
    tags=["prompts"],
)
async def get_active_prompt_version(prompt_id: str) -> PromptVersionRecord:
    ver = get_prompt_registry().get_active_version(prompt_id)
    if ver is None:
        raise HTTPException(status_code=404, detail="No active prompt version found.")
    return ver


@app.post(
    "/v1/prompts/{prompt_id}/promote/{version}",
    response_model=PromptRecord,
    tags=["prompts"],
)
async def promote_prompt_version(prompt_id: str, version: int) -> PromptRecord:
    try:
        return get_prompt_registry().promote(prompt_id, version)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/v1/prompts/{prompt_id}/rollback",
    response_model=PromptRecord,
    tags=["prompts"],
)
async def rollback_prompt_version(prompt_id: str) -> PromptRecord:
    try:
        return get_prompt_registry().rollback(prompt_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
