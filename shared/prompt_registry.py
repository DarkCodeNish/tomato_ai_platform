"""Versioned prompt registry with variable rendering, promotion, and rollback."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
from uuid import uuid4

from pydantic import BaseModel, Field

_VAR_PATTERN = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


def extract_variables(template: str) -> list[str]:
    """Extract sorted unique {{variable}} placeholders from a prompt template."""
    return sorted(set(_VAR_PATTERN.findall(template)))


def render_prompt(template: str, variables: dict[str, str]) -> str:
    """Render {{variable}} placeholders; raises ValueError if any variable is missing."""
    required = extract_variables(template)
    missing = [var for var in required if var not in variables]
    if missing:
        raise ValueError(f"Missing required prompt variables: {', '.join(missing)}")

    def _replace(match: re.Match[str]) -> str:
        return str(variables[match.group(1)])

    return _VAR_PATTERN.sub(_replace, template)


class PromptVersionRecord(BaseModel):
    id: str
    prompt_id: str
    version: int
    template: str
    system_prompt: str | None = None
    variables: list[str] = Field(default_factory=list)
    created_at: datetime


class PromptRecord(BaseModel):
    id: str
    name: str
    description: str = ""
    active_version: int | None = None
    previous_version: int | None = None
    created_at: datetime
    updated_at: datetime


@dataclass
class _PromptState:
    record: PromptRecord
    versions: list[PromptVersionRecord] = field(default_factory=list)


class PromptRegistryService:
    """Manages versioned prompts, active promotions, and instant rollbacks."""

    def __init__(self) -> None:
        self._prompts: dict[str, _PromptState] = {}
        self._names: dict[str, str] = {}

    def create_prompt(self, *, name: str, description: str = "") -> PromptRecord:
        if name in self._names:
            raise ValueError(f"Prompt '{name}' already exists.")
        now = datetime.now(timezone.utc)
        pid = str(uuid4())
        rec = PromptRecord(
            id=pid,
            name=name,
            description=description,
            active_version=None,
            previous_version=None,
            created_at=now,
            updated_at=now,
        )
        self._prompts[pid] = _PromptState(record=rec)
        self._names[name] = pid
        return rec

    def list_prompts(self) -> list[PromptRecord]:
        return [state.record for state in self._prompts.values()]

    def get_prompt(self, prompt_id: str) -> PromptRecord | None:
        state = self._prompts.get(prompt_id)
        return state.record if state else None

    def create_version(
        self,
        prompt_id: str,
        *,
        template: str,
        system_prompt: str | None = None,
        variables: list[str] | None = None,
    ) -> PromptVersionRecord:
        state = self._prompts.get(prompt_id)
        if state is None:
            raise KeyError(f"Prompt '{prompt_id}' not found.")

        next_version = len(state.versions) + 1
        inferred = extract_variables(template)
        if system_prompt:
            inferred = sorted(set(inferred) | set(extract_variables(system_prompt)))
        merged_vars = sorted(set(inferred) | set(variables or []))

        ver = PromptVersionRecord(
            id=str(uuid4()),
            prompt_id=prompt_id,
            version=next_version,
            template=template,
            system_prompt=system_prompt,
            variables=merged_vars,
            created_at=datetime.now(timezone.utc),
        )
        state.versions.append(ver)
        now = datetime.now(timezone.utc)
        if state.record.active_version is None:
            state.record.active_version = next_version
        state.record.updated_at = now
        return ver

    def list_versions(self, prompt_id: str) -> list[PromptVersionRecord]:
        state = self._prompts.get(prompt_id)
        if state is None:
            raise KeyError(f"Prompt '{prompt_id}' not found.")
        return list(state.versions)

    def get_version(self, prompt_id: str, version: int) -> PromptVersionRecord | None:
        state = self._prompts.get(prompt_id)
        if state is None:
            return None
        for ver in state.versions:
            if ver.version == version:
                return ver
        return None

    def get_active_version(self, prompt_id: str) -> PromptVersionRecord | None:
        state = self._prompts.get(prompt_id)
        if state is None or state.record.active_version is None:
            return None
        return self.get_version(prompt_id, state.record.active_version)

    def promote(self, prompt_id: str, version: int) -> PromptRecord:
        state = self._prompts.get(prompt_id)
        if state is None:
            raise KeyError(f"Prompt '{prompt_id}' not found.")
        target = self.get_version(prompt_id, version)
        if target is None:
            raise ValueError(f"Version {version} does not exist for prompt '{prompt_id}'.")

        if state.record.active_version != version:
            state.record.previous_version = state.record.active_version
            state.record.active_version = version
            state.record.updated_at = datetime.now(timezone.utc)
        return state.record

    def rollback(self, prompt_id: str) -> PromptRecord:
        state = self._prompts.get(prompt_id)
        if state is None:
            raise KeyError(f"Prompt '{prompt_id}' not found.")
        if state.record.previous_version is None:
            raise ValueError("No previous prompt version available for rollback.")
        target = state.record.previous_version
        state.record.previous_version = state.record.active_version
        state.record.active_version = target
        state.record.updated_at = datetime.now(timezone.utc)
        return state.record


_default_prompt_registry = PromptRegistryService()


def get_prompt_registry() -> PromptRegistryService:
    """Return the active PromptRegistryService."""
    return _default_prompt_registry
