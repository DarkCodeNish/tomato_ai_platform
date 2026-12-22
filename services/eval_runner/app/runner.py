"""Background evaluation runner comparing prompt versions × models."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from shared.prompt_registry import PromptRegistryService, get_prompt_registry, render_prompt


class DatasetExample(BaseModel):
    input: dict[str, str]
    expected_output: str
    reference_answer: str | None = None


class EvalDatasetRecord(BaseModel):
    id: str
    name: str
    version: int = 1
    description: str = ""
    criteria: dict[str, Any] = Field(default_factory=lambda: {"match": "contains"})
    examples: list[DatasetExample]
    created_at: datetime


class EvalModelOutput(BaseModel):
    output: str
    latency_ms: float
    cost_inr: float


ModelExecutor = Callable[[str, str | None, str, dict[str, Any]], Awaitable[EvalModelOutput]]


class EvalResultRecord(BaseModel):
    id: str
    run_id: str
    prompt_version: int
    model: str
    accuracy: float
    avg_latency_ms: float
    total_cost_inr: float
    success_count: int
    failure_count: int
    success_rate: float
    failure_rate: float
    details: list[dict[str, Any]] = Field(default_factory=list)


class EvalRunRecord(BaseModel):
    id: str
    name: str
    dataset_id: str
    dataset_version: int
    prompt_id: str
    prompt_versions: list[int]
    models: list[str]
    generation_settings: dict[str, Any] = Field(default_factory=dict)
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


def score_output(expected: str, actual: str, criteria: dict[str, Any]) -> bool:
    """Score an evaluation output according to dataset criteria."""
    mode = criteria.get("match", "contains")
    exp_norm = expected.strip().lower()
    act_norm = actual.strip().lower()
    if mode == "exact":
        return act_norm == exp_norm
    return exp_norm in act_norm


class EvalRunnerService:
    """Coordinates versioned datasets and non-blocking background evaluation runs."""

    def __init__(self, prompt_registry: PromptRegistryService | None = None) -> None:
        self._prompts = prompt_registry or get_prompt_registry()
        self._datasets: dict[str, EvalDatasetRecord] = {}
        self._runs: dict[str, EvalRunRecord] = {}
        self._results: dict[str, list[EvalResultRecord]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._executor: ModelExecutor | None = None

    def set_executor(self, executor: ModelExecutor) -> None:
        self._executor = executor

    def create_dataset(
        self,
        *,
        name: str,
        examples: list[DatasetExample],
        description: str = "",
        criteria: dict[str, Any] | None = None,
        version: int = 1,
    ) -> EvalDatasetRecord:
        ds = EvalDatasetRecord(
            id=str(uuid4()),
            name=name,
            version=version,
            description=description,
            criteria=criteria or {"match": "contains"},
            examples=examples,
            created_at=datetime.now(timezone.utc),
        )
        self._datasets[ds.id] = ds
        return ds

    def list_datasets(self) -> list[EvalDatasetRecord]:
        return list(self._datasets.values())

    def get_run(self, run_id: str) -> EvalRunRecord | None:
        return self._runs.get(run_id)

    def get_results(self, run_id: str) -> list[EvalResultRecord]:
        return list(self._results.get(run_id, []))

    def compare_results(self, run_id: str) -> dict[str, Any]:
        run = self._runs.get(run_id)
        if run is None:
            raise KeyError(f"Run '{run_id}' not found.")
        results = self._results.get(run_id, [])
        matrix = [
            {
                "prompt_version": r.prompt_version,
                "model": r.model,
                "accuracy": r.accuracy,
                "avg_latency_ms": r.avg_latency_ms,
                "total_cost_inr": r.total_cost_inr,
                "success_rate": r.success_rate,
                "failure_rate": r.failure_rate,
            }
            for r in results
        ]
        best = max(matrix, key=lambda x: (x["accuracy"], -x["total_cost_inr"]), default=None)
        return {
            "run_id": run.id,
            "status": run.status,
            "dataset_version": run.dataset_version,
            "generation_settings": run.generation_settings,
            "matrix": matrix,
            "best_combination": best,
        }

    def start_run(
        self,
        *,
        name: str,
        dataset_id: str,
        prompt_id: str,
        prompt_versions: list[int],
        models: list[str],
        generation_settings: dict[str, Any] | None = None,
    ) -> EvalRunRecord:
        dataset = self._datasets.get(dataset_id)
        if dataset is None:
            raise KeyError(f"Dataset '{dataset_id}' not found.")
        if self._prompts.get_prompt(prompt_id) is None:
            raise KeyError(f"Prompt '{prompt_id}' not found.")
        if self._executor is None:
            raise RuntimeError("No evaluation model executor is configured.")

        run = EvalRunRecord(
            id=str(uuid4()),
            name=name,
            dataset_id=dataset.id,
            dataset_version=dataset.version,
            prompt_id=prompt_id,
            prompt_versions=prompt_versions,
            models=models,
            generation_settings=generation_settings or {},
            status="pending",
            created_at=datetime.now(timezone.utc),
        )
        self._runs[run.id] = run
        self._results[run.id] = []
        self._tasks[run.id] = asyncio.create_task(self._execute_run(run.id))
        return run

    async def wait_for_run(self, run_id: str) -> EvalRunRecord:
        task = self._tasks.get(run_id)
        if task is not None:
            await task
        return self._runs[run_id]

    async def _execute_run(self, run_id: str) -> None:
        run = self._runs[run_id]
        run.status = "running"
        dataset = self._datasets[run.dataset_id]
        executor = self._executor
        assert executor is not None

        try:
            for pv in run.prompt_versions:
                prompt_ver = self._prompts.get_version(run.prompt_id, pv)
                if prompt_ver is None:
                    raise ValueError(f"Prompt version {pv} not found.")

                for model in run.models:
                    correct = 0
                    success_count = 0
                    failure_count = 0
                    total_latency = 0.0
                    total_cost = Decimal("0.000000")
                    details: list[dict[str, Any]] = []

                    for idx, example in enumerate(dataset.examples):
                        rendered = render_prompt(prompt_ver.template, example.input)
                        start = time.perf_counter()
                        try:
                            out = await executor(
                                model,
                                prompt_ver.system_prompt,
                                rendered,
                                run.generation_settings,
                            )
                            latency = out.latency_ms or (time.perf_counter() - start) * 1000.0
                            is_correct = score_output(
                                example.expected_output, out.output, dataset.criteria
                            )
                            success_count += 1
                            if is_correct:
                                correct += 1
                            total_latency += latency
                            total_cost += Decimal(str(out.cost_inr))
                            details.append(
                                {
                                    "index": idx,
                                    "passed": is_correct,
                                    "expected": example.expected_output,
                                    "actual": out.output,
                                    "latency_ms": round(latency, 2),
                                    "cost_inr": out.cost_inr,
                                }
                            )
                        except Exception as exc:  # noqa: BLE001
                            failure_count += 1
                            details.append(
                                {
                                    "index": idx,
                                    "passed": False,
                                    "error": str(exc),
                                }
                            )

                    total = len(dataset.examples) or 1
                    result = EvalResultRecord(
                        id=str(uuid4()),
                        run_id=run.id,
                        prompt_version=pv,
                        model=model,
                        accuracy=round(correct / total, 4),
                        avg_latency_ms=round(total_latency / max(success_count, 1), 2),
                        total_cost_inr=float(
                            total_cost.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
                        ),
                        success_count=success_count,
                        failure_count=failure_count,
                        success_rate=round(success_count / total, 4),
                        failure_rate=round(failure_count / total, 4),
                        details=details,
                    )
                    self._results[run.id].append(result)

            run.status = "completed"
            run.completed_at = datetime.now(timezone.utc)
        except Exception as exc:  # noqa: BLE001
            run.status = "failed"
            run.error_message = str(exc)
            run.completed_at = datetime.now(timezone.utc)


_default_eval_runner = EvalRunnerService()


def get_eval_runner() -> EvalRunnerService:
    """Return the active EvalRunnerService."""
    return _default_eval_runner
