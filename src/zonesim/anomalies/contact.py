"""Контакты монстров с аномалиями. Основано на §12 ТЗ."""

from __future__ import annotations

from zonesim.anomalies.core import AnomalyStatus
from zonesim.monsters.behavior import species_value
from zonesim.world.entity import EntityStatus
from zonesim.world.trails import MONSTER_NATIVE_ANOMALY_BONUS
from zonesim.anomalies.damage import check_anomaly_contact, apply_anomaly_damage


def check_monster_anomaly_contacts(state, hour, is_night, moved_monster_ids):
    for monster in state.monsters:
        if monster.id not in moved_monster_ids or monster.status != EntityStatus.ACTIVE:
            continue
        anomalies = [
            anomaly for anomaly in state.anomalies.values()
            if anomaly.sector_id == monster.sector_id and anomaly.status == AnomalyStatus.ACTIVE
        ]
        if not anomalies:
            continue
        anomaly = state.rng.choice(anomalies)
        group = state.monster_groups.get(monster.group_id)
        group_size = group.member_count if group else 1
        # Местные виды чувствуют аномалии; крупные мигранты — нет (§12.2)
        native_bonus = (
            0 if species_value(monster) == "large_migrator" else MONSTER_NATIVE_ANOMALY_BONUS
        )
        contact = check_anomaly_contact(
            entity_sector=monster.sector_id,
            anomaly=anomaly,
            rng_func=state.rng.random,
            attentiveness=max(1, monster.attentiveness - 2 * (group_size - 1)),
            known_bonus=native_bonus,
            is_night=is_night,
        )
        if contact["result"] != "hit":
            continue
        result = apply_anomaly_damage(
            monster.health, monster.max_health, anomaly, state.rng.random()
        )
        monster.health = result["new_health"]
        if monster.health <= 0:
            monster.status = EntityStatus.DEAD
            from zonesim.combat.loot import create_corpse
            create_corpse(state, monster, hour)
        state.news_manager.create_event(
            hour=hour, minute=5, sector_id=monster.sector_id,
            event_type="anomaly_hit", participants=[monster.id],
            result="dead" if monster.status == EntityStatus.DEAD else "hit",
            importance=60 if monster.status == EntityStatus.DEAD else 30,
            summary=f"Монстр {monster.id} попал в аномалию {anomaly.id}",
            details={"damage": result["damage"], "anomaly_id": anomaly.id},
        )
