"""Исполнение боёв. Основано на §11 ТЗ.

Батч 8 (3.9-B8): вынесен из SimulationEngine._execute_battles.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from zonesim.combat import CombatSystem
from zonesim.combat.base import CombatFactory
from zonesim.world.entity import HumanNPC
from zonesim.anomalies.core import AnomalyStatus

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState

BASE_FORTIFICATION_BONUS = 0.7


def execute_battles(
    state: "SimulationState",
    hour: int,
    pending_battles: list[dict],
    combat_human_ids: set[int],
    combat_monster_ids: set[int],
) -> None:
    """Исполняет все бои из очереди (§11).

    Экстракция из SimulationEngine._execute_battles.
    Порядок операторов, циклов и обращений к state.rng — идентичен.
    Комментарии сохранены. Аннотации типов НЕ добавлены.
    """
    from zonesim.world.item import sync_npc_from_items
    from zonesim.world.shelter import shelter_sector_ids
    from zonesim.combat.results import apply_battle_result

    for battle in pending_battles:
        for entity in battle["attackers"] + battle["defenders"]:
            if isinstance(entity, HumanNPC):
                sync_npc_from_items(state, entity)
        attackers = [
            CombatFactory.from_monster(entity) if battle["attacker_is_monster"]
            else CombatFactory.from_human(entity)
            for entity in battle["attackers"]
        ]
        defenders = [
            CombatFactory.from_monster(entity) if battle["defender_is_monster"]
            else CombatFactory.from_human(entity)
            for entity in battle["defenders"]
        ]
        # Отступление не ведёт в сектора с активными аномалиями (§11.7);
        # если обхода нет — маршрут остаётся прежним.
        anomaly_sectors = {
            a.sector_id for a in state.anomalies.values()
            if a.status == AnomalyStatus.ACTIVE
        }
        combat_sectors = {
            sid: replace(
                sector,
                neighbors=[
                    n for n in sector.neighbors if n not in anomaly_sectors
                ] or list(sector.neighbors),
            )
            for sid, sector in state.sectors.items()
        }
        combat = CombatSystem(
            attackers=attackers,
            defenders=defenders,
            sectors=combat_sectors,
            attacker_is_monster=battle["attacker_is_monster"],
            defender_is_monster=battle["defender_is_monster"],
            battle_sector_id=battle["sector_id"],
            relation=battle.get("relation", 0),
            attacker_ambush=battle.get("attacker_ambush", False),
            defender_ambush=battle.get("defender_ambush", False),
            # базы и стационарные укрытия — опорные пункты при обороне (§7.16)
            defender_has_shelter=(
                not battle["defender_is_monster"]
                and battle["sector_id"] in shelter_sector_ids(state)
            ),
            defender_bonus=(
                BASE_FORTIFICATION_BONUS
                if state.sectors[battle["sector_id"]].is_faction_start
                else 0.1
            ),
            # Условие B: бой до исхода — люди не отступают/не сдаются
            force_no_retreat=battle.get("force_no_retreat", False),
        )
        result = combat.fight(state.rng.random)
        apply_battle_result(state, battle, combat, result, hour, combat_human_ids, combat_monster_ids)
