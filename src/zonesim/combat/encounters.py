"""Планирование боевых встреч и атак монстров. Основано на §11 ТЗ.

Батч 7 (3.9-B7): вынесены из SimulationEngine методы планирования.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.world.entity import HumanNPC, Monster
    from zonesim.world.groups import MonsterGroup

# Пердышка между боями для групп, часов (§11.1)
COMBAT_COOLDOWN_HOURS = 6


def schedule_monster_attack(
    state: "SimulationState",
    attacker_group: "MonsterGroup",
    attackers: list["Monster"],
    defenders: list,
    defender_group_id: int | None,
    sector_id: int,
    defender_is_monster: bool,
    defender_monster_group_id: int | None = None,
    feed_corpse_id: int | None = None,
    pending_battles: list[dict] | None = None,
) -> None:
    """Добавляет монструю атаку в очередь запланированных боёв.

    (§11.2) Атака монстров — ambush для scavenger_pack.
    """
    from zonesim.monsters.behavior import select_weakest_target

    ambush = False
    if attacker_group.species == "scavenger_pack":
        target = select_weakest_target(defenders)
        for monster in attackers:
            monster.target_id = target.id
            monster.target_memory_hour = state.time.hour
        attacker_att = max(monster.attentiveness for monster in attackers)
        defender_att = max(target.attentiveness for target in defenders)
        chance = max(10, min(90, 55 + 0.5 * (attacker_att - defender_att)))
        ambush = state.rng.random() * 100 < chance
    if pending_battles is not None:
        pending_battles.append({
            "sector_id": sector_id,
            "attackers": attackers,
            "defenders": defenders,
            "attacker_is_monster": True,
            "defender_is_monster": defender_is_monster,
            "attacker_group_id": None,
            "defender_group_id": defender_group_id,
            "attacker_monster_group_id": attacker_group.id,
            "defender_monster_group_id": defender_monster_group_id,
            "attacker_ambush": ambush,
            "feed_corpse_id": feed_corpse_id,
        })


def schedule_encounters(
    state: "SimulationState",
    is_night: bool,
    hour: int,
    pending_battles: list[dict],
    combat_human_ids: set[int],
    combat_monster_ids: set[int],
    feeding_claims: dict[int, int],
) -> None:
    """Определяет боевые встречи; сами бои исполняются в фазе 7 (§8)."""
    from zonesim.world.entity import EntityStatus
    from zonesim.world.groups import monster_group_members
    from zonesim.combat.power import monsters_attack
    from zonesim.combat.guards import base_guards
    from zonesim.monsters.feeding import resolve_feeding_competition

    pending_battles.clear()
    combat_human_ids.clear()
    combat_monster_ids.clear()
    feeding_claims.clear()
    humans = {npc.id: npc for npc in state.humans}
    engaged_groups: set[int] = set()
    engaged_monsters: set[int] = set()

    def in_combat_cooldown(*groups: Any) -> bool:
        return any(
            hour - getattr(group, "last_combat_hour", -100) < COMBAT_COOLDOWN_HOURS
            for group in groups
        )

    for sector_id, sector in state.sectors.items():
        groups = []
        for group in state.human_groups.values():
            if group.sector_id != sector_id or group.id in engaged_groups:
                continue
            members = [
                humans[mid] for mid in group.members
                if mid in humans and humans[mid].status == EntityStatus.ACTIVE
            ]
            if members:
                groups.append((group, members))
        ordered = sorted(
            groups,
            key=lambda item: max(npc.attentiveness for npc in item[1])
            + state.rng.uniform(-10, 10),
            reverse=True,
        )
        monster_groups = []
        for group in state.monster_groups.values():
            if group.sector_id != sector_id:
                continue
            members = [
                monster for monster in monster_group_members(state, group)
                if monster.id not in engaged_monsters
            ]
            if members:
                monster_groups.append((group, members))

        for monster_group, monsters in monster_groups:
            if monster_group.intention in ("feed", "rest"):
                continue
            if in_combat_cooldown(monster_group):
                continue  # передышка после недавнего боя (§11.1)
            candidates = [
                (group, members) for group, members in ordered
                if group.id not in engaged_groups
            ]
            if monster_group.target_id is not None:
                preferred = [
                    (group, members) for group, members in candidates
                    if any(npc.id == monster_group.target_id for npc in members)
                ]
                if preferred:
                    candidates = preferred
            if candidates:
                target_group, target_members = min(
                    candidates,
                    key=lambda item: sum(npc.health_share for npc in item[1]) / len(item[1]),
                )
                if monsters_attack(state, monsters, target_members, is_night):
                    guards = base_guards(state, sector_id, target_members[0].faction)
                    schedule_monster_attack(
                        state,
                        monster_group, monsters, target_members + guards,
                        target_group.id, sector_id, False,
                        pending_battles=pending_battles,
                    )
                    engaged_groups.add(target_group.id)
                    engaged_monsters.update(monster.id for monster in monsters)
                    continue
            if not groups:
                guards = [
                    npc for npc in state.stationary_humans
                    if npc.sector_id == sector_id and npc.stationary_role == "guard"
                    and npc.status == EntityStatus.ACTIVE
                ]
                if guards and monsters_attack(state, monsters, guards, is_night):
                    schedule_monster_attack(
                        state,
                        monster_group, monsters, guards, None, sector_id, False,
                        pending_battles=pending_battles,
                    )
                    engaged_monsters.update(monster.id for monster in monsters)

        for index, (first_group, first_members) in enumerate(ordered):
            if first_group.id in engaged_groups:
                continue
            for second_group, second_members in ordered[index + 1:]:
                if second_group.id in engaged_groups:
                    continue
                if in_combat_cooldown(first_group, second_group):
                    continue  # передышка после недавнего боя (§11.1)
                first_faction = first_members[0].faction
                second_faction = second_members[0].faction
                relation = state.faction_relations.get(first_faction, second_faction)
                if first_faction == second_faction or relation > -20:
                    continue
                if state.rng.random() >= 0.25:
                    continue

                attacker_group, attacker_members = first_group, first_members
                defender_group, defender_members = second_group, second_members
                if sector.controller_faction == first_faction != second_faction:
                    defender_group, defender_members = first_group, first_members
                    attacker_group, attacker_members = second_group, second_members
                guards = base_guards(state, sector_id, defender_members[0].faction)
                pending_battles.append({
                    "sector_id": sector_id,
                    "attackers": attacker_members,
                    "defenders": defender_members + guards,
                    "attacker_is_monster": False,
                    "defender_is_monster": False,
                    "attacker_group_id": attacker_group.id,
                    "defender_group_id": defender_group.id,
                    "relation": relation,
                })
                engaged_groups.update((attacker_group.id, defender_group.id))
                break

        for index, (attacker_group, attackers) in enumerate(monster_groups):
            if attacker_group.intention in ("feed", "rest") or any(
                monster.id in engaged_monsters for monster in attackers
            ):
                continue
            for defender_group, defenders in monster_groups[index + 1:]:
                if attacker_group.species == defender_group.species or any(
                    monster.id in engaged_monsters for monster in defenders
                ):
                    continue
                if in_combat_cooldown(attacker_group, defender_group):
                    continue  # передышка после недавнего боя (§11.1)
                if not monsters_attack(state, attackers, defenders, is_night):
                    continue
                schedule_monster_attack(
                    state,
                    attacker_group, attackers, defenders, None, sector_id, True,
                    defender_monster_group_id=defender_group.id,
                    feed_corpse_id=None,
                    pending_battles=pending_battles,
                )
                engaged_monsters.update(
                    monster.id for monster in attackers + defenders
                )
                break

    resolve_feeding_competition(
        state, engaged_monsters, hour, pending_battles, feeding_claims,
    )
