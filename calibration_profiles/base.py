from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Criterion:
    criterion_id: str
    description: str
    rule: str
    severity: str  # critical or coaching
    conditional: str | None = None


@dataclass(frozen=True)
class Profile:
    program: str
    source_name: str
    version: str
    criteria: tuple[Criterion, ...]


def critical(cid: str, description: str, rule: str, conditional: str | None = None) -> Criterion:
    return Criterion(cid, description, rule, "critical", conditional)


def coaching(cid: str, description: str, rule: str, conditional: str | None = None) -> Criterion:
    return Criterion(cid, description, rule, "coaching", conditional)

