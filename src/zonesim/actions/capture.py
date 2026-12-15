"""Захват монстров группами. Основано на §16.8 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zonesim.world.entity import EntityStatus
from zonesim.world.item import ItemType, consume_item, create_item
from zonesim.monsters.behavior import species_value
from zonesim.world.groups import active_members, group_kit, group_leader, monster_group_members
from zonesim.needs.sleep import update_stamina, STAMINA_COST_RESEARCH
from zonesim.combat.results import set_unconscious_or_dead
from zonesim.economy.trade import CaptureManager

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.world.group import HumanGroup


def capture_target(state, group: HumanGroup):
    """Ослабленный монстр в секторе группы. (§16.8: здоровье ≤ 35%)"""
    candidates = [
        monster for monster in state.monsters
        if monster.sector_id == group.sector_id
        and monster.status in (EntityStatus.ACTIVE, EntityStatus.UNCONSCIOUS)
        and monster.health_share <= 0.35
    ]
    if not candidates:
        return None
    # активное сопротивление других монстров рядом запрещает захват
    resisting = any(
        monster.status == EntityStatus.ACTIVE
        for monster in state.monsters
        if monster.sector_id == group.sector_id and monster not in candidates
    )
    if resisting:
        return None
    return min(candidates, key=lambda monster: monster.health_share)


def group_can_capture(state, group: HumanGroup, members) -> bool:
    """Проверяет возможность захвата группы. (§16.8)"""
    from zonesim.world.groups import group_kit

    target = capture_target(state, group)
    if target is None:
        return False
    _, kit = group_kit(
        state,
        members, ItemType.CAPTURE_KIT,
        lambda item: item.properties.get("target_species") == species_value(target),
    )
    return kit is not None


def process_capture_monster(state, group, hour, combat_human_ids):
    """Захват живого монстра — основное действие часа (§16.8)."""
    members = active_members(state,  group)
    if not members or any(npc.id in combat_human_ids for npc in members):
        return False
    target = capture_target(state, group)
    if target is None:
        return False
    _, kit = group_kit(state,
        members, ItemType.CAPTURE_KIT,
        lambda item: item.properties.get("target_species") == species_value(target),
    )
    if kit is None:
        return False
    leader = group_leader(group, members)
    chance = CaptureManager.calculate_capture_chance(
        health_share=target.health_share,
        attacker_att=max(npc.attentiveness for npc in members),
        target_att=target.attentiveness,
        num_attackers=min(len(members), 4),
        kit_bonus=kit.properties.get("capture_bonus", 0),
    )
    success = CaptureManager.resolve_capture(state.rng.random(), chance)
    species = species_value(target)
    if success:
        rank = kit.properties.get("danger_rank", 1)
        create_item(state,
            ItemType.LIVE_MONSTER, f"Живой монстр ({species})",
            200.0 + 300.0 * rank, leader.id,
            properties={"species": species, "source_monster_id": target.id},
        )
        # монстр выводится из активной популяции, но остаётся в мире
        monster_group = state.monster_groups.get(target.group_id)
        if monster_group and target.id in monster_group.members:
            monster_group.members.remove(target.id)
        target.status = EntityStatus.EXILED
        target.group_id = None
        state.news_manager.create_event(
            hour=hour, minute=40, sector_id=group.sector_id,
            event_type="monster_captured",
            participants=[npc.id for npc in members] + [target.id],
            result="captured", importance=45,
            summary=f"Группа {group.id} взяла в плен монстра {target.id} ({species})",
            details={
                "monster_id": target.id, "species": species,
                "capture_chance": round(chance, 1),
            },
        )
    else:
        wear = state.rng.randint(*CaptureManager.get_kit_damage_on_failure())
        kit.condition = max(0, kit.condition - wear)
        if kit.condition <= 0:
            consume_item(state, kit, members)
        if state.rng.random() < 0.5:
            victim = state.rng.choice(members)
            start = victim.health
            victim.health = max(0, victim.health - max(5, round(target.attack * 0.5)))
            if victim.health <= 0:
                set_unconscious_or_dead(state,  victim, start, hour, cause="capture")
            outcome = "counterattack"
        else:
            # монстр уходит: уходит вся его группа, чтобы не разделять состав
            monster_group = state.monster_groups.get(target.group_id)
            sector = state.sectors.get(target.sector_id)
            if sector and sector.neighbors:
                flee_sector = state.rng.choice(list(sector.neighbors))
                target.sector_id = flee_sector
                if monster_group is not None:
                    monster_group.sector_id = flee_sector
                    for member in monster_group_members(state, monster_group, active_only=False):
                        member.sector_id = flee_sector
            outcome = "escaped"
        state.news_manager.create_event(
            hour=hour, minute=40, sector_id=group.sector_id,
            event_type="monster_captured",
            participants=[npc.id for npc in members] + [target.id],
            result="failed", importance=20,
            summary=f"Группа {group.id} не смогла взять монстра {target.id}: {outcome}",
            details={
                "monster_id": target.id, "outcome": outcome,
                "capture_chance": round(chance, 1),
            },
        )
    return True
