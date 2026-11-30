"""Тропы и их блокировки. Основано на §10.5 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zonesim.anomalies.emission import EMISSION_TRAIL_BLOCK_CHANCE
from zonesim.ai import edge_key
from zonesim.anomalies.damage import apply_anomaly_damage, check_anomaly_contact
from zonesim.world.entity import EntityStatus

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.anomalies.core import AnomalyEntity
    from zonesim.world.group import HumanGroup


# Бонус обнаружения аномалий для местных видов монстров (§12.2)
MONSTER_NATIVE_ANOMALY_BONUS = 25


def trail_set(state) -> set[tuple[int, int]]:
    """Множество рёбер троп (edges)."""
    return {edge_key(pair[0], pair[1]) for pair in state.trails}


def roll_trail_blockage(state, anomaly) -> None:
    """Аномалия может перекрыть тропу у своего сектора. (§10.5)"""
    anomaly.blocks_trail = None
    if state.rng.random() >= EMISSION_TRAIL_BLOCK_CHANCE:
        return
    incident = [
        edge for edge in trail_set(state)
        if anomaly.sector_id in edge
        and not any(state.sectors[s].is_faction_start for s in edge)
    ]
    if incident:
        anomaly.blocks_trail = list(state.rng.choice(sorted(incident)))


def roll_trail_blockages(state) -> None:
    """Проходит по всем аномалиям и проверяет блокировки троп."""
    for anomaly in state.anomalies.values():
        roll_trail_blockage(state, anomaly)


def blocked_trail_map(state) -> dict[tuple[int, int], "AnomalyEntity"]:
    """Карта блокированных троп: edge -> аномалия. (§10.5)"""
    from zonesim.anomalies.core import AnomalyStatus

    mapping: dict[tuple[int, int], "AnomalyEntity"] = {}
    for anomaly in state.anomalies.values():
        if anomaly.status == AnomalyStatus.ACTIVE and anomaly.blocks_trail:
            mapping[edge_key(anomaly.blocks_trail[0], anomaly.blocks_trail[1])] = anomaly
    return mapping


def group_has_passage(state, group: "HumanGroup", anomaly) -> bool:
    """Проверяет, имеет ли группа проход через блокированную аномалию. (§10.5)"""
    from zonesim.knowledge.fact import KnowledgeType

    edge = list(anomaly.blocks_trail)
    humans = {npc.id: npc for npc in state.humans}
    for member_id in group.members:
        npc = humans.get(member_id)
        if npc is None:
            continue
        kb = state.knowledge_bases.get(npc.id)
        if kb is None:
            continue
        for fact in kb.get_facts(KnowledgeType.SAFE_PATH, subject_id=anomaly.id):
            if fact.payload.get("edge") == edge:
                return True
    return False


def init_trails(state) -> None:
    """Тропы: около 40% рёбер графа. (§10.4)"""
    edges = {
        edge_key(sid, nid)
        for sid, sector in state.sectors.items()
        for nid in sector.neighbors
    }
    trails = [list(edge) for edge in sorted(edges) if state.rng.random() < 0.4]
    state.trails = trails


def check_blocked_trails(
    state,
    group,
    members: list,
    crossed: list[tuple[int, int]],
    hour: int,
    is_monster: bool,
) -> None:
    """Перекрытые тропы: одна проверка на группу при переходе. (§10.5)"""
    from zonesim.monsters.behavior import species_value
    from zonesim.knowledge import group_detector_bonus
    from zonesim.combat.loot import create_corpse
    from zonesim.combat.results import set_unconscious_or_dead
    from zonesim.world.entity import Monster

    if not crossed:
        return
    blocked = blocked_trail_map(state)
    is_night = state.time.is_night()
    for edge in crossed:
        anomaly = blocked.get(edge)
        if anomaly is None:
            continue
        if not is_monster and group_has_passage(state, group, anomaly):
            continue  # держатели прохода пересекают без проверки
        attentiveness = max(member.attentiveness for member in members)
        if is_monster:
            bonus = (
                0 if species_value(members[0]) == "large_migrator"
                else MONSTER_NATIVE_ANOMALY_BONUS
            )
        else:
            bonus = group_detector_bonus(state).get(group.id, 0)
        contact = check_anomaly_contact(
            entity_sector=members[0].sector_id,
            anomaly=anomaly,
            rng_func=state.rng.random,
            attentiveness=attentiveness,
            known_bonus=bonus,
            is_night=is_night,
        )
        if contact["result"] != "hit":
            continue
        victim = state.rng.choice(members)
        is_monster = isinstance(victim, Monster)
        start = victim.health
        result = apply_anomaly_damage(
            victim.health, victim.max_health, anomaly, state.rng.random(),
        )
        victim.health = result["new_health"]
        if is_monster:
            if victim.health <= 0:
                victim.status = EntityStatus.DEAD
                create_corpse(state, victim, hour)
        elif victim.health <= 0:
            set_unconscious_or_dead(state, victim, start, hour, cause="anomaly")
        state.news_manager.create_event(
            hour=hour, minute=10, sector_id=victim.sector_id,
            event_type="trail_block_hit",
            participants=[victim.id], result="hit", importance=20,
            summary=(
                f"{'Монстр' if is_monster else 'NPC'} {victim.id} прошёл"
                f" через блокированную тропу аномалии {anomaly.id}"
            ),
            details={"anomaly_id": anomaly.id, "edge": list(edge)},
        )
