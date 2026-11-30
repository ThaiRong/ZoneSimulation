"""Перемещение групп монстров. Основано на §10.4 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zonesim.world.entity import EntityStatus
from zonesim.ai import edge_key

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.world.group import MonsterGroup


def move_monster_groups(
    state,
    hour: int,
    moved_monster_ids: set[int],
) -> None:
    """Перемещение групп монстров. (§10.4)"""
    from zonesim.world.sector import get_distance
    from zonesim.world.trails import trail_set, check_blocked_trails
    from zonesim.world.groups import monster_group_members
    from zonesim.actions.movement import walk
    from zonesim.monsters.behavior import species_value
    from zonesim.ai import edge_cost
    from zonesim.anomalies.emission import EMISSION_MONSTER_STAY_MIN, EMISSION_MONSTER_STAY_MAX

    moved_monster_ids.clear()
    trails = trail_set(state)
    for group in state.monster_groups.values():
        all_members = monster_group_members(state, group, active_only=False)
        members = [monster for monster in all_members if monster.status == EntityStatus.ACTIVE]
        if not members or len(members) != len(all_members):
            continue
        if group.intention in ("feed", "hunt", "rest"):
            continue
        # пункты движения: хищник 2,0, остальные 1,0 (§10.4)
        points = 2.0 if group.species == "territorial_predator" else 1.0
        path: list[int] = []
        if group.intention == "stalk" and group.target_sector_id is not None:
            path = walk(
                state, group.sector_id, {group.target_sector_id}, set(), points,
            )
        elif group.intention == "return_home" and group.home_sector_id is not None:
            path = walk(
                state, group.sector_id, {group.home_sector_id}, set(), points,
            )
        elif group.intention == "roam":
            current = group.sector_id
            while points > 1e-9:
                sector = state.sectors[current]
                candidates = list(sector.neighbors)
                if group.species == "scavenger_pack":
                    corpse_sectors = [
                        sid for sid in candidates
                        if any(
                            corpse.sector_id == sid and corpse.status == "available"
                            for corpse in state.corpses
                        )
                    ]
                    if corpse_sectors:
                        candidates = corpse_sectors
                if group.species == "territorial_predator" and group.home_sector_id is not None:
                    nearby = []
                    for sid in candidates:
                        distance = get_distance(
                            state.sectors, sid, group.home_sector_id
                        )
                        if distance is not None and distance <= 2:
                            nearby.append(sid)
                    if nearby:
                        candidates = nearby
                if not candidates or state.rng.random() >= 0.4:
                    break
                destination = state.rng.choice(candidates)
                cost = edge_cost(trails, current, destination)
                if points + 1e-9 < cost:
                    break
                points -= cost
                current = destination
                path.append(destination)
        if not path:
            continue
        crossed = []
        prev = group.sector_id
        for sector_id in path:
            crossed.append(edge_key(prev, sector_id))
            prev = sector_id
        group.sector_id = path[-1]
        for monster in members:
            monster.sector_id = group.sector_id
            monster.stamina = max(0, monster.stamina - 5 * len(path))
            moved_monster_ids.add(monster.id)
        check_blocked_trails(state, group, members, crossed, hour, is_monster=True)
