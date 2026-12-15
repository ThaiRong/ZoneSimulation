"""Лечение в час отдыха. Основано на §14.3 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zonesim.world.item import ItemType
from zonesim.combat.medkit import use_medkit_charge
from zonesim.world.item import sync_npc_from_items
from zonesim.world.sectors import sector_humans
from zonesim.world.entity import EntityStatus
from zonesim.world.group import HumanGroup
from zonesim.world.faction import home_sector_id
from zonesim.economy.pricing import trade_price
from zonesim.needs.sleep import HUMAN_COMFORT_HOURS


def rest_heal(state, group, members: list[HumanNPC]) -> None:
    """Лечение в час отдыха: заряд на каждого раненого члена группы. (§14.3)"""
    medkits = [
        state.items[item_id]
        for npc in members for item_id in npc.inventory
        if item_id in state.items
        and state.items[item_id].type is ItemType.MEDICINE
        and state.items[item_id].properties.get("charges", 0) > 0
    ]
    if not medkits:
        return
    wounded = sorted(
        (npc for npc in members if npc.health_share < 0.95),
        key=lambda npc: npc.health_share,
    )
    for patient in wounded:
        kit = next(
            (
                entry for entry in medkits
                if entry.properties.get("charges", 0) > 0
            ),
            None,
        )
        if kit is None:
            break
        heal = kit.properties.get("heal_amount", 30)
        patient.health = min(patient.max_health, patient.health + heal)
        use_medkit_charge(state, kit, members)
        sync_npc_from_items(state, patient)


def rest_tick(state, npc, catalog, home_cache: dict | None = None):
    """Отдых: ½ темпа комфортного сна при комфорте; на базе своей
    группировки — платное лечение до полного здоровья за 2 часа. (§14.3)"""
    group = state.human_groups.get(npc.group_id)
    member_ids = set(group.members) if group else set()
    # Комфорт отдыха — посторонний активный NPC в секторе (персонал базы,
    # другая группа); собственное присутствие группы комфортом не считается.
    comfort = any(
        other.status == EntityStatus.ACTIVE
        and other.sector_id == npc.sector_id
        and other.id not in member_ids
        for other in state.humans + state.stationary_humans
    )
    if comfort:
        max_st = npc.max_stamina
        npc.stamina = min(max_st, npc.stamina + max_st * 0.5 / HUMAN_COMFORT_HOURS)
    base_heal_tick(state, npc, catalog, home_cache)


def base_heal_tick(state, npc, catalog, home_cache: dict | None = None):
    """Лечение на базе своей группировки: курс 2 часа до полного
    здоровья, оплата — половина цены аптечки за курс."""
    cache = home_cache if home_cache is not None else {}
    home = home_sector_id(state.sectors, npc.faction, cache)
    if home is None or npc.sector_id != home or npc.health >= npc.max_health:
        return
    hour = state.time.hour
    heal_until = getattr(npc, "base_heal_until", -100)
    if hour >= heal_until:
        course_cost = round(trade_price(state, catalog, "gear.medkit.sanitar2") / 2, 1)
        if npc.money < course_cost:
            return  # не хватает денег — база не лечит
        npc.money -= course_cost
        npc.base_heal_until = hour + 2
    npc.health = min(npc.max_health, npc.health + npc.max_health / 2)
