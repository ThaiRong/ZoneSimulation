"""Уничтожение аномалий группами. Основано на §15 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zonesim.world.item import ItemType
from zonesim.anomalies.core import AnomalyStatus
from zonesim.world.item import consume_item, create_item
from zonesim.world.groups import active_members, group_kit, group_leader, monster_group_members
from zonesim.needs.sleep import update_stamina, STAMINA_COST_RESEARCH
from zonesim.anomalies.damage import apply_anomaly_damage, check_anomaly_contact
from zonesim.anomalies.destroy import attempt_destroy_anomaly, get_anomaly_parts_after_destruction
from zonesim.needs.artifact import give_artifact
from zonesim.world.entity import EntityStatus
from zonesim.economy.trade import CaptureManager

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.world.group import HumanGroup


def group_can_destroy(state, group: HumanGroup, members) -> bool:
    """Проверяет возможность уничтожения аномалии группой. (§15)"""
    from zonesim.world.groups import group_kit

    anomaly = next(
        (
            a for a in state.anomalies.values()
            if a.sector_id == group.sector_id and a.status == AnomalyStatus.ACTIVE
        ),
        None,
    )
    if anomaly is None:
        return False
    _, kit = group_kit(
        state,
        members, ItemType.DESTROY_KIT,
        lambda item: item.properties.get("target_anomaly_type") == anomaly.anomaly_type.value,
    )
    return kit is not None


def process_destroy_anomaly(state, group, hour, is_night, combat_human_ids):
    """Разрушение аномалии комплектом — основное действие часа (§12.4)."""
    members = active_members(state,  group)
    if not members or any(npc.id in combat_human_ids for npc in members):
        return False
    anomaly = next(
        (
            a for a in state.anomalies.values()
            if a.sector_id == group.sector_id and a.status == AnomalyStatus.ACTIVE
        ),
        None,
    )
    if anomaly is None:
        return False
    _, kit = group_kit(state,
        members, ItemType.DESTROY_KIT,
        lambda item: item.properties.get("target_anomaly_type") == anomaly.anomaly_type.value,
    )
    if kit is None:
        return False
    leader = group_leader(group, members)
    attentiveness = round(sum(npc.attentiveness for npc in members) / len(members))
    result = attempt_destroy_anomaly(
        anomaly,
        base_damage=kit.properties["stability_damage"],
        kit_condition=kit.condition,
        quality=kit.properties.get("quality", 1.0),
        group_attentiveness=attentiveness,
        participants_count=len(members),
    )
    kit.condition = result["kit_new_condition"]
    if kit.condition <= 0:
        consume_item(state, kit, members)
    for member in members:
        update_stamina(member, STAMINA_COST_RESEARCH, "destroy", state.time)

    # Каждая попытка сопровождается проверкой воздействия аномалии (§12.4)
    contact = check_anomaly_contact(
        entity_sector=group.sector_id,
        anomaly=anomaly,
        rng_func=state.rng.random,
        attentiveness=attentiveness,
        is_night=is_night,
    )
    if contact["result"] == "hit":
        victim = state.rng.choice(members)
        start = victim.health
        damage_result = apply_anomaly_damage(
            victim.health, victim.max_health, anomaly, state.rng.random(),
        )
        victim.health = damage_result.get("new_health", victim.health)
        if victim.health <= 0:
            set_unconscious_or_dead(state,  victim, start, hour, cause="anomaly")

    if result["destroyed"]:
        parts = get_anomaly_parts_after_destruction(anomaly)
        for _ in range(parts["quantity"]):
            create_item(state,
                ItemType.ANOMALY_PART, "Часть аномалии", 40.0, leader.id,
                properties={
                    "anomaly_type": anomaly.anomaly_type.value,
                    "source_anomaly_id": anomaly.id,
                },
            )
        # уже сформировавшийся артефакт может быть извлечён (§12.4)
        give_artifact(state, leader, anomaly, hour)
        state.news_manager.create_event(
            hour=hour, minute=40, sector_id=group.sector_id,
            event_type="anomaly_destroyed",
            participants=[npc.id for npc in members],
            result="destroyed", importance=50,
            summary=f"Группа {group.id} разрушила аномалию {anomaly.id}",
            details={"anomaly_id": anomaly.id, "damage_dealt": result["damage_dealt"]},
        )
    else:
        state.news_manager.create_event(
            hour=hour, minute=40, sector_id=group.sector_id,
            event_type="anomaly_destroyed",
            participants=[npc.id for npc in members],
            result="damaged", importance=20,
            summary=(
                f"Группа {group.id} повредила аномалию {anomaly.id}"
                f" (устойчивость {result['new_stability']})"
            ),
            details={"anomaly_id": anomaly.id, "damage_dealt": result["damage_dealt"]},
        )
    return True
