"""Фаза 7: Основные действия.

Этап 3, Промпт 3.7: тело перенесено из engine.py в standalone функцию.
Работает с SimulationContext; вспомогательные методы — через ctx.engine_ref.
"""

from __future__ import annotations

from zonesim.ai import (
    ARTIFACT_SEARCH,
    CAPTURE,
    CREATE_SHELTER,
    DESTROY,
    EXIT,
    HELP,
    RESEARCH,
    REST,
    SLEEP,
)
from zonesim.needs.comfort import has_strict_comfort
from zonesim.needs.sleep import (
    STAMINA_COST_AWAKE,
    update_stamina,
)
from zonesim.simulation.context import SimulationContext
from zonesim.world.entity import EntityStatus
from zonesim.world.groups import active_members, group_leader
from zonesim.world.shelter import process_create_shelter
from zonesim.world.item import give_item, sync_npc_from_items
from zonesim.economy.trader import (
    process_rest_exchanges, process_rest_trade,
    exchange_knowledge, barter_groups, purchase_plan,
    sell_loot,
)
from zonesim.economy.pricing import trade_price
from zonesim.needs.healing import rest_heal
from zonesim.world.faction import group_faction
from zonesim.relations.journal import log_relation_change
from zonesim.actions.capture import capture_target, process_capture_monster
from zonesim.actions.destroy import process_destroy_anomaly
from zonesim.combat.execution import execute_battles
from zonesim.combat.loot import process_corpse_action
from zonesim.monsters.behavior import phase4_monster_intentions
from zonesim.monsters.feeding import process_monster_feeding
from zonesim.monsters.rest import process_monster_rest
from zonesim.economy.trader import process_distress_signals, aid_distress_group
from zonesim.relations.distress import active_distress_for
from zonesim.needs.sleep import sleep_tick
from zonesim.needs.healing import rest_tick, base_heal_tick
from zonesim.anomalies.research import research_tick
from zonesim.needs.exit import exit_tick
from zonesim.needs.unconscious import unconscious_tick


def run_phase7_actions(ctx: SimulationContext) -> None:
    """Фаза 7: сначала бои, затем остальные основные действия (§8)."""
    engine = ctx.engine_ref
    state = ctx.state
    hour = ctx.hour
    is_night = ctx.is_night

    execute_battles(state, hour, engine._pending_battles,
                    engine._combat_human_ids, engine._combat_monster_ids)
    fed_monster_groups = process_monster_feeding(state, hour, engine._feeding_claims,
                                                  engine._combat_monster_ids, engine._feed_manager)
    acted_groups = set()
    for group in state.human_groups.values():
        if process_corpse_action(state, group, hour, engine._combat_human_ids) is not None:
            acted_groups.add(group.id)
    for group in state.human_groups.values():
        if group.id in acted_groups or group.intention not in (DESTROY, CAPTURE):
            continue
        if group.intention == DESTROY:
            done = process_destroy_anomaly(state, group, hour, is_night, engine._combat_human_ids)
        else:
            done = process_capture_monster(state, group, hour, engine._combat_human_ids)
        if done:
            acted_groups.add(group.id)

    resting_groups = [
        group for group in state.human_groups.values()
        if group.intention == REST
    ]
    process_rest_exchanges(
        state, hour, resting_groups,
        exchange_fn=exchange_knowledge,
        barter_fn=barter_groups,
    )
    process_rest_trade(
        state, engine.catalog, hour, resting_groups,
        purchase_plan_fn=lambda s, c, g, m, stk, lm: purchase_plan(
            s, c, g, m, stk, capture_target, lm, group_leader,
        ),
        rest_heal_fn=rest_heal,
        sell_loot_fn=sell_loot,
        active_members_fn=active_members,
        group_leader_fn=group_leader,
        sync_items_fn=sync_npc_from_items,
        give_item_fn=give_item,
        combat_human_ids=engine._combat_human_ids,
    )

    # Создание убежищ (§7.10)
    for group in state.human_groups.values():
        if group.intention != CREATE_SHELTER:
            continue
        if process_create_shelter(engine.state, group, hour):
            acted_groups.add(group.id)
            group.intention = REST  # после создания — отдых в убежище
    for group in state.human_groups.values():
        if group.id in acted_groups or group.intention != HELP:
            continue
        distress = active_distress_for(state, group, hour)
        members = active_members(state, group)
        if distress is None or not members:
            continue
        if group.sector_id == distress["sector_id"]:
            aid_distress_group(state, group, members, distress, hour)
            acted_groups.add(group.id)
    # _apply_emission_exposure вызывается в фазе 1 — ДО движения групп
    for npc in state.humans:
        if npc.id in engine._combat_human_ids or npc.group_id in acted_groups:
            continue
        if npc.status == EntityStatus.SLEEPING:
            # Инвариант #13: будим SLEEPING если comfort=True но нет защиты
            group = state.human_groups.get(npc.group_id)
            if group and group.comfort:
                if not has_strict_comfort(
                    group,
                    {m.id: m for m in state.humans},
                    {n.id: n for n in state.stationary_humans},
                    state.shelters,
                    state.temp_shelters,
                    state.sectors,
                    npc.sector_id,
                    npc.faction,
                ):
                    # Разбуживаем ВСЕХ SLEEPING NPC группы
                    group.comfort = False
                    for mid in group.members:
                        for m in state.humans:
                            if m.id == mid and m.status == EntityStatus.SLEEPING:
                                m.status = EntityStatus.ACTIVE
                                m.intention = REST
            if not getattr(npc, "on_treatment", False):
                sleep_tick(state, npc)
            continue
        if npc.status == EntityStatus.UNCONSCIOUS:
            unconscious_tick(state, npc, hour)
            continue
        if npc.status != EntityStatus.ACTIVE:
            continue

        # Базовый расход выносливости за час бодрствования (§14.1)
        update_stamina(npc, STAMINA_COST_AWAKE, "awake", state.time)
        if npc.status != EntityStatus.ACTIVE:
            continue  # истощение → потеря сознания

        if npc.intention == SLEEP:
            # Инвариант #13: SLEEP только при реальных условиях комфорта
            # (проверка в Phase 7, т.к. shelter мог expire между Phase 4 и Phase 7)
            group = state.human_groups.get(npc.group_id)
            if group and group.comfort:
                if not has_strict_comfort(
                    group,
                    {m.id: m for m in state.humans},
                    {n.id: n for n in state.stationary_humans},
                    state.shelters,
                    state.temp_shelters,
                    state.sectors,
                    npc.sector_id,
                    npc.faction,
                ):
                    # Нет комфорта — отменяем сон
                    npc.intention = REST
                    group.comfort = False

            if npc.intention == SLEEP:
                npc.status = EntityStatus.SLEEPING
                npc.intention = SLEEP  # инвариант #5: спящие имеют SLEEP
        elif npc.intention == REST:
            rest_tick(state, npc, engine.catalog, engine._home_cache)
        elif npc.intention in (RESEARCH, ARTIFACT_SEARCH):
            research_tick(state, npc, hour)
        elif npc.intention == EXIT:
            exit_tick(state, npc, hour)

    process_monster_rest(state, fed_monster_groups, is_night, engine._combat_monster_ids)
