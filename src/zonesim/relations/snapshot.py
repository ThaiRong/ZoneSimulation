"""Снимок отношений перед шагом. Основано на §17 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState


def save_relation_snapshot(state: SimulationState) -> None:
    """Сохраняет снимок текущих отношений перед шагом (§17 инвариант)."""
    fr = state.faction_relations
    snap: dict[tuple[str, str], int] = {}
    for (a, b), val in fr._relations.items():
        snap[(a, b)] = val
    state.prev_relation_snapshot = snap
