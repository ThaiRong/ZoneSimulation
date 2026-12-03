"""Боевые результаты: бессознательное состояние, смерть и урон. Основано на §11.10 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zonesim.world.entity import EntityStatus

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.world.entity import HumanNPC, Monster


def resolve_zero_health(state, npc: HumanNPC, start_health: int) -> str:
    """Здоровье 0: бессознательное состояние по шансу §11.10, иначе гибель."""
    from zonesim.combat.unconscious import calculate_unconscious_chance, resolve_unconscious_check

    start_share = start_health / npc.max_health if npc.max_health > 0 else 0.0
    chance = calculate_unconscious_chance(start_share)
    if resolve_unconscious_check(state.rng.random(), chance) == "unconscious":
        npc.status = EntityStatus.UNCONSCIOUS
        npc.unconscious_reason = "health_zero"
        npc.unconscious_start_hour = state.time.hour
        return "unconscious"
    npc.status = EntityStatus.DEAD
    return "dead"


def set_unconscious_or_dead(
    state,
    npc: HumanNPC,
    start_health: int,
    hour: int,
    cause: str,
) -> None:
    """Устанавливает статус NPC (бессознательный/мёртвый) и логирует событие.

    Вызывается когда npc.health <= 0. (§11.10)
    """
    outcome = resolve_zero_health(state, npc, start_health)
    state.news_manager.create_event(
        hour=hour, minute=0, sector_id=npc.sector_id,
        event_type="npc_death" if outcome == "dead" else "npc_unconscious",
        participants=[npc.id], result=outcome,
        importance=60 if outcome == "dead" else 40,
        summary=f"NPC {npc.id}: {outcome} ({cause})",
        details={"cause": cause},
    )


def apply_battle_result(
    state,
    battle: dict,
    combat: "CombatSystem",
    result,
    hour: int,
    combat_human_ids: set[int],
    combat_monster_ids: set[int],
) -> None:
    """Применяет результаты боя ко всем участникам (§11).

    Экстракция из SimulationEngine._apply_battle_result.
    Порядок операторов, ветвлений, циклов и обращений к state.rng — идентичен.
    Комментарии сохранены. Аннотации типов НЕ добавлены.
    """
    from zonesim.combat.loot import create_corpse, damage_carried_valuables
    from zonesim.monsters.behavior import species_value
    from zonesim.anomalies.emission import emission_active, is_group_emission_sheltered
    from zonesim.anomalies.emission import mark_group_emission_exposed
    from zonesim.world.shelter import stale_shelter_occupied_knowledge
    from zonesim.relations.journal import log_relation_change
    from zonesim.world.item import sync_items_from_npc
    from zonesim.world.entity import HumanNPC, Monster

    entities = {
        entity.id: entity
        for entity in state.humans + state.stationary_humans + state.monsters
    }
    for combatant in combat.attackers + combat.defenders:
        entity = entities[combatant.id]
        entity.health = combatant.health
        entity.stamina = combatant.stamina
        for field_name in ("weapon_condition", "armor_condition", "ammo", "medicines"):
            if combatant.is_human:
                setattr(entity, field_name, getattr(combatant, field_name))
        if combatant.is_human:
            sync_items_from_npc(state, entity)
            damage_carried_valuables(state, entity, combat, result)
        if not combatant.is_alive:
            entity.status = EntityStatus.DEAD
        elif combatant.surrendered:
            entity.status = EntityStatus.PRISONER
            if hasattr(entity, 'intention'):
                entity.intention = "sleep"
        elif combatant.unconscious:
            entity.status = EntityStatus.UNCONSCIOUS
            entity.unconscious_reason = "health_zero"
            entity.unconscious_start_hour = hour
        else:
            entity.status = EntityStatus.ACTIVE

    for combatant in combat.attackers + combat.defenders:
        entity = entities[combatant.id]
        if not isinstance(entity, Monster) or species_value(entity) != "large_migrator":
            continue
        attacks = [
            entry for entry in result.battle_log
            if entry.get("defender_id") == entity.id and entry.get("damage", 0) > 0
        ]
        if attacks:
            entity.target_id = max(attacks, key=lambda entry: entry["damage"])["attacker_id"]
            entity.target_memory_hour = hour

    for side, retreat_sector in (
        ("attackers", result.attacker_retreat_sector),
        ("defenders", result.defender_retreat_sector),
    ):
        if retreat_sector is None:
            continue
        for entity in battle[side]:
            if not getattr(entity, "is_stationary", False) and entity.status != EntityStatus.DEAD:
                entity.sector_id = retreat_sector
        group_id = battle["attacker_group_id"] if side == "attackers" else battle["defender_group_id"]
        group = state.human_groups.get(group_id) if group_id is not None else None
        if group:
            group.sector_id = retreat_sector
            for member_id in group.members + group.prisoners:
                if member_id in entities and entities[member_id].status != EntityStatus.DEAD:
                    entities[member_id].sector_id = retreat_sector
            if (
                group.id in state.human_groups
                and emission_active(state, hour)
                and not is_group_emission_sheltered(state,  group)
            ):
                mark_group_emission_exposed(state, group, hour)
        monster_group_key = (
            "attacker_monster_group_id" if side == "attackers" else "defender_monster_group_id"
        )
        monster_group_id = battle.get(monster_group_key)
        monster_group = (
            state.monster_groups.get(monster_group_id)
            if monster_group_id is not None else None
        )
        if monster_group:
            monster_group.sector_id = retreat_sector
            for member_id in monster_group.members:
                if member_id in entities and entities[member_id].status != EntityStatus.DEAD:
                    entities[member_id].sector_id = retreat_sector

    for prisoner_ids, captor_group_id in (
        (result.attacker_prisoners, battle["defender_group_id"]),
        (result.defender_prisoners, battle["attacker_group_id"]),
    ):
        for npc_id in prisoner_ids:
            npc = entities[npc_id]
            old_group = state.human_groups.get(npc.group_id)
            if old_group:
                old_group.remove_member(npc_id)
            npc.group_id = captor_group_id
            captor = state.human_groups.get(captor_group_id) if captor_group_id is not None else None
            if captor and npc_id not in captor.prisoners:
                captor.prisoners.append(npc_id)

    for combatant in combat.attackers + combat.defenders:
        if not combatant.is_alive:
            create_corpse(state, entities[combatant.id], hour)

    participants = [entity.id for entity in battle["attackers"] + battle["defenders"]]
    for group_key in (
        "attacker_group_id", "defender_group_id",
        "attacker_monster_group_id", "defender_monster_group_id",
    ):
        group_id = battle.get(group_key)
        if group_id is None:
            continue
        group = (
            state.human_groups.get(group_id)
            or state.monster_groups.get(group_id)
        )
        if group is not None:
            group.last_combat_hour = hour
    combat_human_ids.update(
        entity.id for entity in battle["attackers"] + battle["defenders"]
        if isinstance(entity, HumanNPC)
    )
    combat_monster_ids.update(
        entity.id for entity in battle["attackers"] + battle["defenders"]
        if not isinstance(entity, HumanNPC)
    )
    state.news_manager.create_event(
        hour=hour,
        minute=15,
        sector_id=battle["sector_id"],
        event_type="combat",
        participants=participants,
        result=result.outcome,
        importance=60 if result.attacker_dead or result.defender_dead else 40,
        summary=f"Бой в секторе {battle['sector_id']}: {result.outcome}",
        details={
            "rounds": result.rounds_fought,
            "attacker_dead": result.attacker_dead,
            "defender_dead": result.defender_dead,
            "attacker_prisoners": result.attacker_prisoners,
            "defender_prisoners": result.defender_prisoners,
            "attacker_retreated": result.attacker_retreated,
            "defender_retreated": result.defender_retreated,
            "feed_corpse_id": battle.get("feed_corpse_id"),
        },
    )

    if (
        not battle["attacker_is_monster"]
        and not battle["defender_is_monster"]
    ):
        attacker_faction = battle["attackers"][0].faction if battle["attackers"] else ""
        defender_faction = battle["defenders"][0].faction if battle["defenders"] else ""
        if attacker_faction and defender_faction and attacker_faction != defender_faction:
            outcome = result.outcome
            if "attacker_wins" in outcome:
                delta = 5
            elif "defender_wins" in outcome:
                delta = -10
            else:
                delta = -5
            evt = state.news_manager.create_event(
                hour=hour, minute=20, sector_id=battle["sector_id"],
                event_type="faction_relation_change",
                participants=participants,
                result=attacker_faction if "ATTACKER" in outcome else defender_faction,
                importance=30,
                summary=f"Отношения {attacker_faction} ↔ {defender_faction}: {delta}",
                details={"delta": delta, "outcome": outcome},
                notified_factions=[attacker_faction, defender_faction],
            )
            state.faction_relations.change(attacker_faction, defender_faction, delta)
            log_relation_change(state, hour, attacker_faction, defender_faction, delta, evt.id)

    if battle.get("emission_shelter_assault") and (
        "attacker_wins" in result.outcome
        or "defender_retreated" in result.outcome
    ):
        shelter_id = battle.get("shelter_id")
        if shelter_id is not None:
            shelter = state.shelters.get(shelter_id)
            if shelter and shelter.is_occupied:
                shelter.occupied_by = None
                shelter.occupied_until = 0
                state.news_manager.create_event(
                    hour=hour, minute=0, sector_id=battle["sector_id"],
                    event_type="shelter", participants=[], result="cleared",
                    importance=35,
                    summary=f"Укрытие {shelter_id} зачищено людьми (монстры изгнаны)",
                    details={"shelter_id": shelter_id},
                )
                for npc in battle["attackers"]:
                    if isinstance(npc, HumanNPC) and npc.status not in (
                        EntityStatus.DEAD, EntityStatus.EXILED
                    ):
                        npc.sector_id = battle["sector_id"]
                for group in state.human_groups.values():
                    if group.sector_id != battle["sector_id"]:
                        group.sector_id = battle["sector_id"]
                    state.emission_exposed.pop(group.id, None)
                stale_shelter_occupied_knowledge(state, shelter_id, hour)
