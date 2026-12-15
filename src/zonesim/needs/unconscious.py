"""Бессознательные состояния NPC. Основано на §11.10, §14.2 ТЗ."""

from __future__ import annotations

from zonesim.world.entity import EntityStatus
from zonesim.world.group import HumanGroup
from zonesim.world.item import ItemType
from zonesim.combat.medkit import use_medkit_charge
from zonesim.world.item import sync_npc_from_items
from zonesim.needs.sleep import human_sleep_recover
from zonesim.world.sectors import sector_humans


def unconscious_tick(state, npc, hour):
    """Бессознательные состояния (§11.10, §14.2)."""
    if getattr(npc, "unconscious_reason", "") == "health_zero":
        # Сначала группа тратит медикаменты на своего бойца (§11.10)
        group = state.human_groups.get(npc.group_id)
        member_ids = set(group.members) if group else {npc.id}
        medkit = None
        owner = None
        for other in state.humans:
            if other.id not in member_ids or other.id == npc.id:
                continue
            for item_id in other.inventory:
                item = state.items.get(item_id)
                if (
                    item is not None
                    and item.type is ItemType.MEDICINE
                    and item.quantity > 0
                ):
                    medkit, owner = item, other
                    break
            if medkit is not None:
                break
        if medkit is not None:
            heal = medkit.properties.get("heal_amount", 30)
            # тяжёлое состояние ~15% + лечение, не выше 60% (§11.10)
            npc.health = min(
                int(npc.max_health * 0.6),
                int(npc.max_health * 0.15) + heal,
            )
            npc.status = EntityStatus.ACTIVE  # тяжёлое состояние, но в строю
            use_medkit_charge(state,  medkit, [owner] if owner else [])
            sync_npc_from_items(state, owner)
            return
        # Без медицинской помощи бессознательный с здоровьем 0 становится трупом (§11.10)
        if hour - getattr(npc, "unconscious_start_hour", hour) >= 1:
            npc.status = EntityStatus.DEAD
            state.news_manager.create_event(
                hour=hour, minute=0, sector_id=npc.sector_id,
                event_type="npc_death", participants=[npc.id], result="dead",
                importance=60, summary=f"NPC {npc.id} умер от ран без помощи",
                details={"cause": "unconscious_no_aid"},
            )
        return
    # Истощение: минимум час, затем пробуждение с 10% выносливости (§14.2)
    group = HumanGroup(id=-(npc.id + 1), members=[npc.id], sector_id=npc.sector_id)
    human_sleep_recover(
        group, sector_humans(state.humans, state.stationary_humans, npc.sector_id), state.time, state.rng,
    )
