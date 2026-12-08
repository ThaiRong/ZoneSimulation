"""Фракционная логика: определение фракции группы, домашние базы, расстояние до границы.

Основано на §7.5, §6.2 ТЗ.
"""

from __future__ import annotations

from typing import Any


def group_faction(group, state) -> str | None:
    """Возвращает фракцию лидера группы (§7.5)."""
    npcs = {npc.id: npc for npc in state.humans}
    leader = npcs.get(group.leader_id)
    return leader.faction if leader is not None else None


def home_sector_id(
    sectors: dict[int, Any],
    faction: str,
    home_cache: dict[str, int | None],
) -> int | None:
    """Домашняя база фракции (§6.2).

    home_cache — обязательный параметр для кэширования результатов.
    """
    if faction not in home_cache:
        home_cache[faction] = next(
            (s.id for s in sectors.values()
             if s.is_faction_start and s.controller_faction == faction),
            None,
        )
    return home_cache[faction]


def distance_to_border(
    sectors: dict[int, Any],
    border_dist: dict[int, int] | None,
) -> dict[int, int]:
    """Расстояние в рёбрах до ближайшего граничного сектора (§6.2).

    Если border_dist is None — вычисляет полный BFS-словарь.
    Если border_dist is not None — возвращает его как кэш.
    Возвращает dict[int, int] (все расстояния). Вызывающий делает .get(sector_id).
    """
    if border_dist is None:
        dist: dict[int, int] = {}
        queue = [sid for sid, s in sectors.items() if s.is_border]
        for sid in queue:
            dist[sid] = 0
        while queue:
            current = queue.pop(0)
            for nid in sectors[current].neighbors:
                if nid not in dist:
                    dist[nid] = dist[current] + 1
                    queue.append(nid)
        return dist
    return border_dist
