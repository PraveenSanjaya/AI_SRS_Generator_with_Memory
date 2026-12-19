"""Explicit multi-agent interfaces and structured data contracts."""
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class AgentMetadata:
    name: str
    role: str
    responsibilities: tuple[str, ...]


@dataclass
class AgentResult:
    agent: str
    status: str
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
