from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Criterion:
    criterion_id: str
    description: str
    rule: str
    severity: str  # critical or coaching
    conditional: str | None = None
    points: float = 1
    approved_auto_fail: bool = False


@dataclass(frozen=True)
class Profile:
    program: str
    source_name: str
    version: str
    criteria: tuple[Criterion, ...]


def critical(cid: str, description: str, rule: str, conditional: str | None = None,
             points: float = 1, approved_auto_fail: bool = False) -> Criterion:
    return Criterion(cid, description, rule, "critical", conditional, points, approved_auto_fail)


def coaching(cid: str, description: str, rule: str, conditional: str | None = None,
             points: float = 1) -> Criterion:
    return Criterion(cid, description, rule, "coaching", conditional, points, False)
