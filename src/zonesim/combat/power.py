"""Боевая сила отрядов и групп монстров. Основано на §11.2 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from zonesim.monsters.behavior import species_value
from zonesim.world.entity import Monster

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState

# Монстровые видовые силы (§11.2)
_SPECIES_POWER_VALUE = {
    "territorial_predator": 0.33,
    "scavenger_pack": 0.70,
    "large_migrator": 4.00,
}

# База — укрепление: бонус защиты обороняющихся (§7.16)
BASE_FORTIFICATION_BONUS = 0.7
# Монстры не атакуют, если конечная сила цели превышает их силу более чем вдвое
MONSTER_ATTACK_POWER_LIMIT = 1.6


def squad_power(members: list, items: dict[int, Any]) -> float:
    """Конечная боевая сила отряда: характеристики, снаряжение,
    состояние (§11.2)."""
    total = 0.0
    for member in members:
        if isinstance(member, Monster):
            sp = _SPECIES_POWER_VALUE.get(species_value(member), 0.33)
            bp = sp * (0.5 + member.attack / 100.0)
        else:
            weapon = items.get(member.equipped_weapon_id)
            damage = (
                weapon.properties.get("base_damage", member.weapon_damage)
                if weapon else member.weapon_damage
            )
            weapon_factor = max(damage / 20.0, 0.25)
            condition_factor = max(0.25, (weapon.condition if weapon else 50) / 100.0)
            bp = 1.0 * (0.5 + member.attack / 100.0) * weapon_factor * condition_factor
        h = 0.35 + 0.65 * member.health_share
        s = 0.5 + 0.5 * member.stamina_share
        total += bp * h * s
    return total


def monster_group_power(members: list[Monster]) -> float:
    """Сила группы монстров с бонусом за численность (§11.2)."""
    total = 0.0
    for monster in members:
        health = 0.35 + 0.65 * monster.health_share
        stamina = 0.5 + 0.5 * monster.stamina_share
        total += monster.species_params.get("species_power", 0.33) * (
            0.5 + monster.attack / 100
        ) * health * stamina
    return total * min(1.15, 1 + 0.03 * (len(members) - 1))


def monsters_attack(
    state: "SimulationState",
    monsters: list["Monster"],
    prey: list,
    is_night: bool,
) -> bool:
    """Решают ли монстры атаковать жертву. (§11.2)

    Решение по конечной силе отряда, а не только по здоровью и численности.
    """
    from zonesim.monsters.hunt import calculate_hunt_chance

    predator = monsters[0]
    species = species_value(predator)
    health_share = sum(target.health_share for target in prey) / len(prey)
    predator_health = sum(monster.health_share for monster in monsters) / len(monsters)
    prey_is_monster = isinstance(prey[0], Monster)
    if predator_health <= 0.35:
        return False
    if species == "territorial_predator" and len(monsters) == 1 and health_share > 0.8:
        return False
    if species == "scavenger_pack" and health_share > 0.6 and len(monsters) <= len(prey):
        return False
    if not prey_is_monster and health_share > 0.6 and len(monsters) < len(prey):
        return False  # здоровая группа людей численно сильнее — не атаковать
    # решение по конечной силе отряда, а не только по здоровью и численности
    prey_power = squad_power(prey, state.items)
    if not prey_is_monster:
        sector = state.sectors.get(prey[0].sector_id)
        if sector is not None and sector.is_faction_start:
            prey_power *= 1.0 + BASE_FORTIFICATION_BONUS  # укрепление базы
    predator_power = squad_power(monsters, state.items)
    if predator_power <= 0:
        return False
    if prey_power > predator_power * MONSTER_ATTACK_POWER_LIMIT:
        return False
    chance = calculate_hunt_chance(
        predator=predator,
        prey_health_share=health_share,
        prey_is_monster=prey_is_monster,
        distance=0,
        is_night=is_night,
        group_advantage=len(monsters) - len(prey),
    )
    return state.rng.random() * 100 < chance
