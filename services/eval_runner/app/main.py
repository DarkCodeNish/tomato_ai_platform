"""Evaluation Runner service entrypoint and background evaluation APIs."""

from typing import Any
from fastapi import HTTPException, status
from pydantic import BaseModel, Field

from services.eval_runner.app.runner import (
    DatasetExample,
    EvalDatasetRecord,
    EvalResultRecord,
    EvalRunRecord,
    get_eval_runner,
)
from shared.health import create_service_app
from shared.prompt_registry import PromptRecord, get_prompt_registry

app = create_service_app(
    service_name="eval-runner",
    title="Tomato AI Platform - Evaluation Runner",
)


class CreateDatasetRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    version: int = Field(default=1, gt=0)
    description: str = ""
    criteria: dict[str, Any] = Field(default_factory=lambda: {"match": "contains"})
    examples: list[DatasetExample] = Field(min_length=1)


class StartEvalRunRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    dataset_id: str
    prompt_id: str
    prompt_versions: list[int] = Field(min_length=1)
    models: list[str] = Field(min_length=1)
    generation_settings: dict[str, Any] = Field(default_factory=dict)


@app.post(
    "/v1/evals/datasets",
    response_model=EvalDatasetRecord,
    status_code=status.HTTP_201_CREATED,
    tags=["evals"],
)
async def create_dataset(body: CreateDatasetRequest) -> EvalDatasetRecord:
    return get_eval_runner().create_dataset(
        name=body.name,
        version=body.version,
        description=body.description,
        criteria=body.criteria,
        examples=body.examples,
    )


@app.get("/v1/evals/datasets", response_model=list[EvalDatasetRecord], tags=["evals"])
async def list_datasets() -> list[EvalDatasetRecord]:
    return get_eval_runner().list_datasets()


@app.post(
    "/v1/evals/runs",
    response_model=EvalRunRecord,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["evals"],
)
async def start_eval_run(body: StartEvalRunRequest) -> EvalRunRecord:
    try:
        return get_eval_runner().start_run(
            name=body.name,
            dataset_id=body.dataset_id,
            prompt_id=body.prompt_id,
            prompt_versions=body.prompt_versions,
            models=body.models,
            generation_settings=body.generation_settings,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/v1/evals/runs/{run_id}", response_model=EvalRunRecord, tags=["evals"])
async def get_eval_run(run_id: str) -> EvalRunRecord:
    run = get_eval_runner().get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Evaluation run not found.")
    return run


@app.get(
    "/v1/evals/runs/{run_id}/results",
    response_model=list[EvalResultRecord],
    tags=["evals"],
)
async def get_eval_results(run_id: str) -> list[EvalResultRecord]:
    if get_eval_runner().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="Evaluation run not found.")
    return get_eval_runner().get_results(run_id)


@app.get("/v1/evals/runs/{run_id}/compare", tags=["evals"])
async def compare_eval_run(run_id: str) -> dict[str, Any]:
    try:
        return get_eval_runner().compare_results(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(
    "/v1/evals/prompts/{prompt_id}/promote/{version}",
    response_model=PromptRecord,
    tags=["evals"],
)
async def promote_evaluated_prompt(prompt_id: str, version: int) -> PromptRecord:
    try:
        return get_prompt_registry().promote(prompt_id, version)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
