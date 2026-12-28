"""Shared agent contracts, cancellation token, and progress callback types."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pr_sentinel.agents.prompts import build_agent_system_prompt
from pr_sentinel.config import AgentName

AGENT_NAMES: tuple[AgentName, ...] = (
    "security",
    "bug_detection",
    "architecture",
    "performance",
    "test_quality",
)

ProgressCallback = Callable[[dict[str, Any]], None]


class CancellationToken:
    """Cooperative cancellation shared across agent threads and review stages."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout_s: float) -> bool:
        return self._event.wait(timeout_s)


@dataclass(frozen=True)
class AgentSpec:
    """Definition of one specialized review agent."""

    name: AgentName
    title: str
    categories: tuple[str, ...]
    system_prompt: str


_AGENT_TITLES: dict[AgentName, str] = {
    "security": "Security Agent",
    "bug_detection": "Bug Detection Agent",
    "architecture": "Architecture Agent",
    "performance": "Performance Agent",
    "test_quality": "Test Quality Agent",
}

_AGENT_CATEGORIES: dict[AgentName, tuple[str, ...]] = {
    "security": ("security", "secret", "dependency"),
    "bug_detection": ("runtime_bug", "logic_error", "type_null", "race_condition", "error_handling"),
    "architecture": ("architecture", "api_misuse", "regression", "cross_file"),
    "performance": ("performance", "resource_memory"),
    "test_quality": ("test_quality", "maintainability", "regression"),
}


def build_agent_spec(name: AgentName) -> AgentSpec:
    """Return the role prompt and category focus for one agent."""
    return AgentSpec(
        name=name,
        title=_AGENT_TITLES[name],
        categories=_AGENT_CATEGORIES[name],
        system_prompt=build_agent_system_prompt(name),
    )
