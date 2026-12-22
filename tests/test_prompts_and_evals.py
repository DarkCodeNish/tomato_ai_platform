"""Unit tests for the versioned prompt registry and background evaluation runner."""

import pytest

from services.eval_runner.app.runner import (
    DatasetExample,
    EvalModelOutput,
    EvalRunnerService,
)
from shared.prompt_registry import PromptRegistryService, render_prompt


def test_prompt_creation_versioning_rendering_promotion_and_rollback() -> None:
    registry = PromptRegistryService()
    prompt = registry.create_prompt(name="refund-reply", description="Customer refund reply")

    v1 = registry.create_version(
        prompt.id,
        template="Hello {{name}}, status is {{status}}.",
        system_prompt="Be polite.",
    )
    assert v1.version == 1
    assert v1.variables == ["name", "status"]
    assert registry.get_active_version(prompt.id).version == 1  # type: ignore[union-attr]

    rendered = render_prompt(v1.template, {"name": "Asha", "status": "approved"})
    assert rendered == "Hello Asha, status is approved."

    with pytest.raises(ValueError):
        render_prompt(v1.template, {"name": "Asha"})

    v2 = registry.create_version(
        prompt.id,
        template="Hi {{name}}! Your refund is {{status}}.",
        system_prompt="Be concise.",
    )
    assert v2.version == 2
    assert len(registry.list_versions(prompt.id)) == 2

    # Promote v2 without redeployment
    promoted = registry.promote(prompt.id, 2)
    assert promoted.active_version == 2
    assert promoted.previous_version == 1

    # Rollback to v1
    rolled_back = registry.rollback(prompt.id)
    assert rolled_back.active_version == 1
    assert rolled_back.previous_version == 2


async def test_background_eval_compares_prompt_versions_and_models() -> None:
    registry = PromptRegistryService()
    prompt = registry.create_prompt(name="capital-quiz")
    registry.create_version(prompt.id, template="v1: Capital of {{country}}?")
    registry.create_version(prompt.id, template="v2: Answer with city only. Capital of {{country}}?")

    runner = EvalRunnerService(prompt_registry=registry)

    async def fake_executor(model: str, _sys: str | None, rendered: str, _cfg: dict) -> EvalModelOutput:
        # Simulate v2 + model-b being most accurate
        if rendered.startswith("v2:") and model == "model-b":
            return EvalModelOutput(output="Paris", latency_ms=120.0, cost_inr=0.05)
        if rendered.startswith("v2:"):
            return EvalModelOutput(output="Paris", latency_ms=200.0, cost_inr=0.10)
        return EvalModelOutput(output="Unknown", latency_ms=150.0, cost_inr=0.02)

    runner.set_executor(fake_executor)

    ds = runner.create_dataset(
        name="capitals",
        version=3,
        criteria={"match": "exact"},
        examples=[
            DatasetExample(
                input={"country": "France"},
                expected_output="Paris",
                reference_answer="Paris, France",
            )
        ],
    )

    run = runner.start_run(
        name="compare-v1-v2",
        dataset_id=ds.id,
        prompt_id=prompt.id,
        prompt_versions=[1, 2],
        models=["model-a", "model-b"],
        generation_settings={"temperature": 0.0, "max_tokens": 32},
    )
    completed = await runner.wait_for_run(run.id)
    assert completed.status == "completed"
    assert completed.dataset_version == 3
    assert completed.generation_settings == {"temperature": 0.0, "max_tokens": 32}

    results = runner.get_results(run.id)
    assert len(results) == 4  # (v1, v2) × (model-a, model-b)

    comparison = runner.compare_results(run.id)
    assert comparison["best_combination"]["prompt_version"] == 2
    assert comparison["best_combination"]["model"] == "model-b"
    assert comparison["best_combination"]["accuracy"] == 1.0
