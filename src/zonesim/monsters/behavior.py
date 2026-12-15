"""Единая модель и видовые решения монстров (§13 ТЗ)."""

from enum import Enum

from zonesim.world.entity import EntityStatus, Monster, MonsterSpecies
from zonesim.world.groups import monster_group_members


class MonsterStatus(str, Enum):
    ACTIVE = "active"
    SLEEPING = "sleeping"
    UNCONSCIOUS = "unconscious"
    DEAD = "dead"


def species_value(monster_or_species) -> str:
    species = getattr(monster_or_species, "species", monster_or_species)
    value = species.value if hasattr(species, "value") else species
    return {
        "TerritorialPredator": "territorial_predator",
        "ScavengerPack": "scavenger_pack",
        "LargeMigrator": "large_migrator",
    }.get(value, value)


def select_weakest_target(targets: list):
    if not targets:
        return None
    return min(targets, key=lambda target: (target.health_share, target.id))


def choose_group_intention(
    members: list[Monster],
    has_accessible_corpse: bool,
    target=None,
    target_in_sector: bool = False,
) -> str:
    if not members:
        return "roam"
    if has_accessible_corpse:
        return "feed"
    weakest = min(members, key=lambda monster: monster.health_share)
    if weakest.health_share <= 0.2:
        return "rest"
    if target is not None:
        return "hunt" if target_in_sector else "stalk"
    return "roam"


__all__ = [
    "Monster", "MonsterSpecies", "MonsterStatus", "species_value",
    "select_weakest_target", "choose_group_intention",
]


def phase4_monster_intentions(state, hour):
    from zonesim.monsters.hunt import should_pursue
    entities = {
        entity.id: entity
        for entity in state.humans + state.stationary_humans + state.monsters
    }
    for group in state.monster_groups.values():
        members = monster_group_members(state, group)
        if not members:
            continue
        target = None
        for monster in members:
            candidate = entities.get(monster.target_id)
            if candidate is None or candidate.status in (EntityStatus.DEAD, EntityStatus.EXILED):
                continue
            age = hour - monster.target_memory_hour
            is_large = species_value(monster) == "large_migrator"
            is_scavenger = species_value(monster) == "scavenger_pack"
            if should_pursue(monster, True, age) or (
                is_scavenger and 0 <= age < 12 and candidate.health_share <= 0.7
            ):
                target = candidate
                break
        has_corpse = any(
            corpse.sector_id == group.sector_id and corpse.status == "available"
            for corpse in state.corpses
        )
        group.intention = choose_group_intention(
            members, has_corpse, target,
            target_in_sector=target is not None and target.sector_id == group.sector_id,
        )
        if (
            group.intention == "roam" and species_value(members[0]) == "territorial_predator"
            and group.home_sector_id is not None and group.sector_id != group.home_sector_id
        ):
            group.intention = "return_home"
        group.target_id = target.id if target is not None else None
        group.target_sector_id = target.sector_id if target is not None else None
        group.target_memory_hour = max(monster.target_memory_hour for monster in members)
