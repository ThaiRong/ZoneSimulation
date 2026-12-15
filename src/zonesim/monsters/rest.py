"""Отдых монстров. Основано на §14.3 ТЗ."""

from __future__ import annotations

from zonesim.world.entity import EntityStatus
from zonesim.world.groups import monster_group_members

# Регенерация здоровья монстров, доля макс. здоровья в час (§13, §14.3)
MONSTER_HEALTH_REGEN_PASSIVE = 0.02
MONSTER_HEALTH_REGEN_REST = 0.08


def process_monster_rest(state, fed_groups, is_night, combat_monster_ids):
    for group in state.monster_groups.values():
        # Регенерация здоровья: пассивная, усиленная в час отдыха (§14.3)
        for monster in monster_group_members(state, group, active_only=False):
            if monster.status in (EntityStatus.DEAD, EntityStatus.EXILED):
                continue
            regen = MONSTER_HEALTH_REGEN_PASSIVE
            if group.intention == "rest":
                regen += MONSTER_HEALTH_REGEN_REST
            monster.health = min(
                monster.max_health,
                monster.health + monster.max_health * regen,
            )
        if group.id in fed_groups:
            continue
        members = monster_group_members(state, group, active_only=False)
        if not members or any(monster.id in combat_monster_ids for monster in members):
            continue
        if group.intention == "rest":
            for monster in members:
                monster.stamina = min(monster.max_stamina, monster.stamina + 20)
            continue
        active = [monster for monster in members if monster.status == EntityStatus.ACTIVE]
        sleeping = [monster for monster in members if monster.status == EntityStatus.SLEEPING]
        unconscious = [monster for monster in members if monster.status == EntityStatus.UNCONSCIOUS]
        for monster in unconscious:
            monster.stamina = min(monster.max_stamina, monster.stamina + 20)
            if monster.stamina >= 10:
                monster.status = EntityStatus.ACTIVE
        for monster in active:
            if monster.stamina <= 0:
                monster.status = EntityStatus.UNCONSCIOUS
        if active and is_night and state.rng.random() < 0.3:
            for monster in active:
                monster.status = EntityStatus.SLEEPING
                monster.stamina = min(monster.max_stamina, monster.stamina + 50)
        elif sleeping and state.rng.random() < 0.5:
            for monster in sleeping:
                monster.status = EntityStatus.ACTIVE
                monster.stamina = min(monster.max_stamina, monster.stamina + 50)
