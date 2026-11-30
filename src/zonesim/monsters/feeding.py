"""Борьба монстров за трупы и кормление. Основано на §11 ТЗ.

Батч 7 (3.9-B7): вынесено из SimulationEngine.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.world.entity import Monster
    from zonesim.world.groups import MonsterGroup


def resolve_feeding_competition(
    state: "SimulationState",
    engaged_monsters: set[int],
    hour: int,
    pending_battles: list[dict],
    feeding_claims: dict[int, int],
) -> None:
    """Решает борьбу монстров за трупы (§11.3).

    Группы с намерением «feed» конкурируют за трупы в своём секторе.
    Сильнейшая получает труп, слабейшая может атаковать сильнейшую
    (если разница сил <= 0.15 и обе группы отдохнули).
    """
    from zonesim.world.groups import monster_group_members
    from zonesim.combat.power import monster_group_power
    from zonesim.combat.encounters import COMBAT_COOLDOWN_HOURS

    claims: dict[int, list[tuple[MonsterGroup, list[Monster]]]] = {}
    for group in state.monster_groups.values():
        if group.intention != "feed":
            continue
        members = monster_group_members(state, group)
        if not members or any(monster.id in engaged_monsters for monster in members):
            continue  # частично вовлечённая в бой группа не участвует в борьбе за труп
        corpse = next(
            (
                corpse for corpse in sorted(state.corpses, key=lambda item: item.id)
                if corpse.sector_id == group.sector_id and corpse.status == "available"
            ),
            None,
        )
        if corpse is not None:
            claims.setdefault(corpse.id, []).append((group, members))

    for corpse_id, competitors in claims.items():
        competitors.sort(key=lambda item: monster_group_power(item[1]), reverse=True)
        strongest = competitors[0]
        if len(competitors) > 1:
            challenger = competitors[1]
            strong_power = monster_group_power(strongest[1])
            weak_power = monster_group_power(challenger[1])
            difference = abs(strong_power - weak_power) / max(strong_power, weak_power, 0.001)
            rested = all(
                hour - getattr(group, "last_combat_hour", -100) >= COMBAT_COOLDOWN_HOURS
                for group in (strongest[0], challenger[0])
            )
            if difference <= 0.15 and rested:
                from zonesim.combat.encounters import schedule_monster_attack
                schedule_monster_attack(
                    state,
                    strongest[0], strongest[1], challenger[1], None,
                    strongest[0].sector_id, True,
                    defender_monster_group_id=challenger[0].id,
                    feed_corpse_id=corpse_id,
                    pending_battles=pending_battles,
                )
                continue
            challenger[0].intention = "roam"
        feeding_claims[strongest[0].id] = corpse_id
