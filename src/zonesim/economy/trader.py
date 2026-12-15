"""Торговцы и типы торговцев. Основано на §7.13 и §16 ТЗ."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

from zonesim.world.item import ItemType, consume_item
from zonesim.world.entity import EntityStatus, HumanNPC
from zonesim.world.item import give_starting_equipment
from zonesim.knowledge.fact import KnowledgeBase, KnowledgeType
from zonesim.anomalies.core import AnomalyStatus
from zonesim.monsters.behavior import species_value
from zonesim.world.faction import group_faction
from zonesim.relations.journal import log_relation_change
from zonesim.world.groups import active_members
from zonesim.combat.medkit import use_medkit_charge
from zonesim.combat.results import set_unconscious_or_dead

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState
    from zonesim.world.entity import HumanNPC
    from zonesim.world.group import HumanGroup


class TraderType(str, Enum):
    """Типы торговцев (§7.13)."""
    ROGUES_PERSISTENT = "rogues_persistent"       # постоянный торговец «Бродяг»
    HOUNDS_PERSISTENT = "hounds_persistent"        # постоянный торговец «Борзых»
    GREY_LIGUE_PERSISTENT = "grey_ligue_persistent"  # постоянный торговец «Серой лиги»
    GREY_LIGUE_CONDITIONAL = "grey_ligue_conditional"  # ситуативный «Серая лига»


class TraderStatus(str, Enum):
    ACTIVE = "active"
    DEPARTED = "departed"
    NONE = "none"


@dataclass
class TradeOffer:
    """Торговое предложение."""
    item_type: str
    quantity: int
    price_per_unit: float
    is_buy_offer: bool  # продаёт ли торговец или покупает у NPC


@dataclass
class ItemSnapshot:
    """Снимок предмета в запасе торговца."""
    item_id: int
    name: str
    item_type: str
    condition: int
    value: float
    quantity: int = 1


@dataclass
class Trader:
    """Торговец. (§7.13)"""
    id: int
    trader_type: TraderType
    faction: str  # «Бродяги», «Борзые», «Серая лига»
    sector_id: int
    status: TraderStatus = TraderStatus.ACTIVE
    money: float = 500.0  # стартовые деньги
    target_money: float = 1000.0

    # Товарный запас: item_type -> ItemSnapshot
    inventory: dict[str, ItemSnapshot] = field(default_factory=dict)
    # Целевые запасы по категориям
    target_inventory: dict[str, int] = field(default_factory=dict)

    # Для ситуативного торговца
    appearance_hour: int = 0
    departure_hour: int = 0
    known_appearance_sector: int = -1
    known_appearance_duration: int = 3

    # Активные заказы (ссылки по ID)
    active_contract_ids: list[int] = field(default_factory=list)

    # Текущие запасы по категориям
    stock_levels: dict[str, int] = field(default_factory=dict)

    @property
    def is_conditional(self) -> bool:
        return self.trader_type == TraderType.GREY_LIGUE_CONDITIONAL

    @property
    def is_persistent(self) -> bool:
        return self.trader_type != TraderType.GREY_LIGUE_CONDITIONAL

    @property
    def is_available(self) -> bool:
        if not self.is_conditional:
            return self.status == TraderStatus.ACTIVE

        return (self.status == TraderStatus.ACTIVE and
                self.known_appearance_sector >= 0 and
                0 <= self._current_hour - self.appearance_hour < self.known_appearance_duration)

    def set_schedule(self, hour: int, sector: int, duration: int = 6) -> None:
        """Задаёт расписание для ситуативного торговца (§16.6)."""
        self.appearance_hour = hour
        self.known_appearance_sector = sector
        self.known_appearance_duration = duration
        self.departure_hour = hour + duration
        self.status = TraderStatus.ACTIVE

    def add_to_stock(self, item_type: str, amount: int) -> None:
        """Добавляет предмет в запас."""
        if item_type not in self.stock_levels:
            self.stock_levels[item_type] = 0
        self.stock_levels[item_type] += amount

    def remove_from_stock(self, item_type: str, amount: int) -> int:
        """Удаляет из запаса. Возвращает фактическое количество."""
        current = self.stock_levels.get(item_type, 0)
        removed = min(amount, current)
        self.stock_levels[item_type] = current - removed
        return removed

    def get_stock(self, item_type: str) -> int:
        return self.stock_levels.get(item_type, 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "trader_type": self.trader_type.value,
            "faction": self.faction,
            "sector_id": self.sector_id,
            "status": self.status.value,
            "money": self.money,
            "stock_levels": self.stock_levels.copy(),
            "is_conditional": self.is_conditional,
        }


SELL_PRICE_SHARE = 0.6  # класс константа SimulationEngine.SELL_PRICE_SHARE


TRADER_START_QTY = {
    "weapon": 2,
    "body_armor": 2,
    "head_armor": 1,
    "outer_layer": 1,
    "medical": 4,
    "optics": 1,
    "detector": 2,
    "capture_kit": 2,
    "anomaly_destruction_kit": 2,
}
TRADER_AMMO_QTY = {"ammo.pistol": 40, "ammo.rifle": 60, "ammo.heavy": 20}


def init_trader_stock(state, catalog) -> None:
    """Стартовый запас торговцев: импортные позиции каталога. (§16)"""
    for trader in state.stationary_humans:
        if trader.stationary_role != "trader":
            continue
        stock: dict[str, int] = {}
        for entry in catalog.entries():
            if not entry.get("import_required"):
                continue
            qty = TRADER_AMMO_QTY.get(
                entry["id"], TRADER_START_QTY.get(entry["category"], 1),
            )
            if qty > 0:
                stock[entry["id"]] = qty
        state.trader_stock[trader.id] = stock


def conditional_trader_is_active(state) -> bool:
    """Проверяет, что ситуативный торговец ещё работает."""
    if state.conditional_trader_id is None:
        return False
    current_hour = state.time.hour
    return (
        state.conditional_trader_start_hour <= current_hour
        and current_hour < state.conditional_trader_end_hour
    )


def conditional_trader_can_sleep(state) -> bool:
    """Временная база: отдых (REST) можно, но спать (SLEEP) нельзя."""
    return conditional_trader_is_active(state)


def conditional_trader_base_sector(state) -> int | None:
    """Возвращает ID сектора временной базы или None."""
    if conditional_trader_is_active(state):
        return state.conditional_trader_sector
    return None


def sell_loot(state, leader: HumanNPC, trader: HumanNPC, sell_price_share: float = SELL_PRICE_SHARE) -> float:
    """Скупка ценностей у лидера группы. (§16.3)"""
    sellable = (
        ItemType.ARTIFACT, ItemType.MONSTER_PART,
        ItemType.ANOMALY_PART, ItemType.LIVE_MONSTER,
    )
    total = 0.0
    for item_id in list(leader.inventory):
        item = state.items.get(item_id)
        if item is None or item.type not in sellable:
            continue
        price = round(item.base_value * sell_price_share, 1)
        leader.money += price
        total += price
        consume_item(state, item, [leader])
    if total > 0:
        trader.money = getattr(trader, "money", 0.0) - total
    return total


# Константы ситуативного торговца (§16.6)
CONDITIONAL_TRADER_DURATION = 12          # часов работы
CONDITIONAL_TRADER_KNOWLEDGE_LEAD = 3     # часа за 2-4 до появления


def find_trader_for_item(state, item_ref: str) -> int | None:
    """Находит ID торговца для данного предмета. (§16)

    Для MVP: использует первого активного торговца.
    """
    for npc in state.stationary_humans:
        if npc.stationary_role == "trader" and npc.status == EntityStatus.ACTIVE:
            return npc.id
    return None


def schedule_conditional_trader(state: SimulationState, hour: int) -> None:
    """Запланировать следующий появление ситуативного торговца. (§16.6)"""
    if state.next_conditional_spawn_hour >= 0:
        return  # уже запланирован

    # Интервал 48-96 часов
    state.next_conditional_spawn_hour = hour + state.rng.randint(48, 96)


def process_conditional_trader_schedule(state: SimulationState, hour: int,
                                        schedule_fn, broadcast_fn, spawn_fn) -> None:
    """Проверяет и создаёт ситуативного торговца. (§16.6)"""

    # Планируем если не запланирован
    if state.next_conditional_spawn_hour < 0:
        schedule_fn(state, hour)

    # Рассылаем знания лиге за 2-4 часа до появления
    if (
        state.next_conditional_spawn_hour >= 0
        and state.conditional_trader_knowledge_hour < 0
        and hour >= state.next_conditional_spawn_hour - CONDITIONAL_TRADER_KNOWLEDGE_LEAD
    ):
        state.conditional_trader_knowledge_hour = hour
        broadcast_fn(state, hour)

    # Создаём торговца
    if (
        state.next_conditional_spawn_hour >= 0
        and state.conditional_trader_id is None
        and hour >= state.next_conditional_spawn_hour
    ):
        spawn_fn(state, hour)


def broadcast_conditional_trader_info(state: SimulationState, hour: int) -> None:
    """Рассылает знания о ситуативном торговце NPC «Серой лиги». (§16.6)"""
    # Сектор выбирается случайно
    sector_ids = list(state.sectors.keys())
    sector = state.rng.choice(sector_ids)
    state.conditional_trader_sector = sector

    for npc in state.humans:
        if npc.faction != "Серая лига":
            continue
        if npc.status in (EntityStatus.DEAD, EntityStatus.EXILED):
            continue
        kb = state.knowledge_bases.setdefault(npc.id, KnowledgeBase())
        kb.add_manual(
            npc.id,
            KnowledgeType.TRADER,
            subject_id=state.next_conditional_spawn_hour,
            payload={
                "type": "conditional_trader",
                "sector_id": sector,
                "start_hour": state.next_conditional_spawn_hour,
                "end_hour": state.next_conditional_spawn_hour + CONDITIONAL_TRADER_DURATION,
            },
            hour=hour,
        )

    state.news_manager.create_event(
        hour=hour, minute=0, sector_id=0,
        event_type="conditional_trader_schedule",
        participants=[],
        result="scheduled",
        importance=40,
        summary=f"«Серая лига» получила расписание ситуативного торговца: сектор {sector}, начало к часу {state.next_conditional_spawn_hour}",
        details={"sector_id": sector, "start_hour": state.next_conditional_spawn_hour},
    )


def spawn_conditional_trader(state: SimulationState, hour: int, catalog) -> None:
    """Создаёт ситуативного торговца. (§16.6)"""

    # Создаём NPC-торговца
    trader = HumanNPC(
        id=state.next_human_id,
        sector_id=state.conditional_trader_sector,
        faction="Серая лига",
        name="Ситуативный торговец",
        attack=40, defense=40, attentiveness=60, bravery=50,
        is_stationary=False,  # мобильный
        stationary_role=None,
        money=1000,
    )
    state.next_human_id += 1
    state.humans.append(trader)
    state.conditional_trader_id = trader.id

    # Устанавливаем время работы: 12 часов
    state.conditional_trader_start_hour = hour
    state.conditional_trader_end_hour = hour + CONDITIONAL_TRADER_DURATION

    # Даем стартовое снаряжение
    give_starting_equipment(state, trader, catalog)

    state.news_manager.create_event(
        hour=hour, minute=0, sector_id=state.conditional_trader_sector,
        event_type="conditional_trader_appear",
        participants=[trader.id],
        result="appeared",
        importance=60,
        summary=f"Ситуативный торговец «Серой лиги» появился в секторе {state.conditional_trader_sector}",
        details={"trader_id": trader.id, "sector_id": state.conditional_trader_sector},
    )


def expire_conditional_trader_if_expired(state: SimulationState, hour: int,
                                         schedule_fn) -> None:
    """Удаляет ситуативного торговца через 12 часов. (§16.6)"""

    if state.conditional_trader_id is None:
        return

    if hour >= state.conditional_trader_end_hour:
        # Торговец уходит
        trader_id = state.conditional_trader_id
        sector = state.conditional_trader_sector

        # Находим NPC и помечаем как EXILED
        for npc in state.humans:
            if npc.id == trader_id:
                npc.status = EntityStatus.EXILED
                break

        state.news_manager.create_event(
            hour=hour, minute=0, sector_id=sector,
            event_type="conditional_trader_depart",
            participants=[trader_id],
            result="departed",
            importance=30,
            summary=f"Ситуативный торговец покинул сектор {sector} (истекло 12 часов)",
            details={"trader_id": trader_id},
        )

        # Сбрасываем состояние
        state.conditional_trader_id = None
        state.conditional_trader_sector = -1
        state.conditional_trader_start_hour = -1
        state.conditional_trader_end_hour = -1
        state.conditional_trader_knowledge_hour = -1

        # Планируем следующее появление
        schedule_fn(state, hour)


# Константы для purchase_plan (§16)
CAPTURE_KIT_REF = {
    "territorial_predator": "capture.kit.predator",
    "scavenger_pack": "capture.kit.scavenger",
    "large_migrator": "capture.kit.migrator",
}

# Проактивные комплекты для закупки (§16)
PROACTIVE_KITS = (
    (ItemType.DETECTOR, "gear.detector.radar1"),
    (ItemType.CAPTURE_KIT, "capture.kit.predator"),
    (ItemType.DESTROY_KIT, "anomaly.kit.subtle"),
)


def purchase_plan(state, catalog, group: HumanGroup, members: list[HumanNPC],
                  stock: dict[str, int], capture_target_fn,
                  leader_money, group_leader_fn) -> list[tuple[str, int]]:
    """Приоритетный список покупок группы у торговца. (§16)"""
    from zonesim.economy.pricing import trade_price as _trade_price
    plan: list[tuple[str, int]] = []
    spent = 0.0
    has_medkit = any(
        state.items[item_id].type is ItemType.MEDICINE
        for npc in members for item_id in npc.inventory
        if item_id in state.items
    )
    if not has_medkit and stock.get("gear.medkit.sanitar2", 0) > 0:
        ref = "gear.medkit.sanitar2"
        price = _trade_price(state, catalog, ref)
        if spent + price <= leader_money:
            spent += price
            plan.append((ref, 1))
    anomaly = next(
        (
            a for a in state.anomalies.values()
            if a.sector_id == group.sector_id and a.status == AnomalyStatus.ACTIVE
        ),
        None,
    )
    if anomaly is not None:
        kit_ref = f"anomaly.kit.{anomaly.anomaly_type.value}"
        owned = any(
            item.properties.get("target_anomaly_type") == anomaly.anomaly_type.value
            for npc in members for item_id in npc.inventory
            if (item := state.items.get(item_id)) is not None
            and item.type is ItemType.DESTROY_KIT and item.condition > 0
        )
        if not owned and stock.get(kit_ref, 0) > 0:
            price = _trade_price(state, catalog, kit_ref)
            if spent + price <= leader_money:
                spent += price
                plan.append((kit_ref, 1))
    target = capture_target_fn(state, group)
    if target is not None:
        kit_ref = CAPTURE_KIT_REF.get(species_value(target))
        owned = any(
            item.properties.get("target_species") == species_value(target)
            for npc in members for item_id in npc.inventory
            if (item := state.items.get(item_id)) is not None
            and item.type is ItemType.CAPTURE_KIT and item.condition > 0
        )
        if kit_ref and not owned and stock.get(kit_ref, 0) > 0:
            price = _trade_price(state, catalog, kit_ref)
            if spent + price <= leader_money:
                spent += price
                plan.append((kit_ref, 1))
    leader = group_leader_fn(group, members)
    weapon = state.items.get(leader.equipped_weapon_id)
    ammo_ref = weapon.properties.get("ammo_type") if weapon else None
    if ammo_ref:
        total_ammo = sum(
            state.items[item_id].quantity
            for npc in members for item_id in npc.inventory
            if item_id in state.items
            and state.items[item_id].type is ItemType.AMMO
        )
        if total_ammo < 6 and stock.get(ammo_ref, 0) >= 12:
            price = _trade_price(state, catalog, ammo_ref, 12)
            if spent + price <= leader_money:
                spent += price
                plan.append((ammo_ref, 12))
    # проактивная закупка комплектов только если не купили essentials
    if not plan:
        for kit_type, default_ref in PROACTIVE_KITS:
            owned_any = any(
                state.items[item_id].type is kit_type and state.items[item_id].condition > 0
                for npc in members for item_id in npc.inventory
                if item_id in state.items
            )
            if owned_any or stock.get(default_ref, 0) <= 0:
                continue
            price = _trade_price(state, catalog, default_ref)
            if spent + price <= leader_money:
                spent += price
                plan.append((default_ref, 1))
    return plan


def process_rest_trade(state, catalog, hour: int, resting_groups: list[HumanGroup],
                       purchase_plan_fn, rest_heal_fn, sell_loot_fn,
                       active_members_fn, group_leader_fn, sync_items_fn,
                       give_item_fn, combat_human_ids) -> None:
    """Торговля как час отдыха у торговца: сначала продажа, потом закупка. (§16)"""
    from zonesim.economy.pricing import trade_price as _trade_price
    traders = [
        npc for npc in state.stationary_humans
        if npc.stationary_role == "trader" and npc.status == EntityStatus.ACTIVE
    ]
    for group in resting_groups:
        members = active_members_fn(state, group)
        if not members or any(npc.id in combat_human_ids for npc in members):
            continue
        rest_heal_fn(state, group, members)
        if not traders:
            continue
        trader = next(
            (t for t in traders if t.sector_id == group.sector_id), None,
        )
        if trader is None:
            continue
        leader = group_leader_fn(group, members)
        stock = state.trader_stock.setdefault(trader.id, {})
        # сначала продажа добычи — освобождает деньги для закупки
        initial_money = leader.money
        sell_loot_fn(state, leader, trader)
        # buyer money = initial + proceeds from sell
        buyer_money = leader.money
        for item_ref, quantity in purchase_plan_fn(
            state, catalog, group, members, stock, buyer_money
        ):
            price = _trade_price(state, catalog, item_ref, quantity)
            if leader.money < price or stock.get(item_ref, 0) < quantity:
                continue
            stock[item_ref] -= quantity
            leader.money -= price
            trader.money = getattr(trader, "money", 0) + price
            item = catalog.create_item(
                state.next_item_id, item_ref, quantity=quantity,
            )
            state.next_item_id += 1
            state.items[item.id] = item
            give_item_fn(item, leader.id, leader.inventory)
            sync_items_fn(state, leader)


# Константы для process_rest_exchanges (§14.3)
REST_EXCHANGE_RELATION = 20   # обмен информацией
REST_TRADE_RELATION = 40      # меновая торговля ценностями
REST_TRADE_PRICE_SHARE = 0.8  # цена меновой сделки от базовой стоимости


def exchange_knowledge(group_a: HumanGroup, group_b: HumanGroup, state, hour: int) -> None:
    """Обмен сведениями между лидерами отдыхающих групп. (§17)"""
    npcs = {npc.id: npc for npc in state.humans}
    leader_a = npcs.get(group_a.leader_id)
    leader_b = npcs.get(group_b.leader_id)
    if leader_a is None or leader_b is None:
        return
    kb_a = state.knowledge_bases.get(leader_a.id)
    kb_b = state.knowledge_bases.get(leader_b.id)
    if kb_a is None or kb_b is None:
        return
    for source, target, owner in ((kb_a, kb_b, leader_b), (kb_b, kb_a, leader_a)):
        existing = {(f.fact_type, f.subject_id) for f in target.facts}
        for fact in source.facts:
            if (fact.fact_type, fact.subject_id) in existing:
                continue
            target.add_manual(
                owner.id, fact.fact_type, fact.subject_id,
                dict(fact.payload), hour, source="conversation",
            )


def barter_groups(group_a: HumanGroup, group_b: HumanGroup, sector_id: int,
                  state, hour: int, give_item_fn) -> None:
    """Меновая торговля ценностью между отдыхающими группами. (§14.3)"""
    npcs = {npc.id: npc for npc in state.humans}
    leader_a = npcs.get(group_a.leader_id)
    leader_b = npcs.get(group_b.leader_id)
    if leader_a is None or leader_b is None:
        return
    sellable = (
        ItemType.ARTIFACT, ItemType.MONSTER_PART,
        ItemType.ANOMALY_PART, ItemType.LIVE_MONSTER,
    )
    seller, buyer = (leader_a, leader_b) if leader_a.money <= leader_b.money else (leader_b, leader_a)
    goods = [
        state.items[item_id] for item_id in seller.inventory
        if item_id in state.items
        and state.items[item_id].type in sellable
    ]
    if not goods:
        return
    item = max(goods, key=lambda entry: entry.base_value)
    price = round(item.base_value * REST_TRADE_PRICE_SHARE, 1)
    if buyer.money < price:
        return
    seller.inventory.remove(item.id)
    give_item_fn(item, buyer.id, buyer.inventory)
    seller.money += price
    buyer.money -= price
    state.news_manager.create_event(
        hour=hour, minute=50, sector_id=sector_id,
        event_type="rest_trade",
        participants=[seller.id, buyer.id],
        result="barter", importance=10,
        summary=f"NPC {buyer.id} купил «{item.name}» у NPC {seller.id} за {price}",
        details={"item_id": item.id, "price": price},
    )


def process_rest_exchanges(state, hour: int, resting_groups: list[HumanGroup],
                           exchange_fn, barter_fn) -> None:
    """Обмен информацией и ценностями между отдыхающими группами. (§14.3)"""
    by_sector: dict[int, list[HumanGroup]] = {}
    for group in resting_groups:
        by_sector.setdefault(group.sector_id, []).append(group)
    for sector_id, groups in by_sector.items():
        for index, first in enumerate(groups):
            for second in groups[index + 1:]:
                first_faction = group_faction(first, state)
                second_faction = group_faction(second, state)
                if first_faction is None or second_faction is None:
                    continue
                relation = state.faction_relations.get(first_faction, second_faction)
                if relation >= REST_EXCHANGE_RELATION:
                    exchange_fn(first, second, state, hour)
                if relation >= REST_TRADE_RELATION:
                    barter_fn(first, second, sector_id, state, hour)
                    # Улучшение отношений при торговле (§15.2, #17 инвариант)
                    delta = 3
                    evt = state.news_manager.create_event(
                        hour=hour, minute=55, sector_id=sector_id,
                        event_type="faction_cooperation",
                        participants=[],
                        result="trade",
                        importance=15,
                        summary=f"Торговля: {first_faction} ↔ {second_faction} +{delta}",
                        details={"delta": delta, "sector_id": sector_id},
                        notified_factions=[first_faction, second_faction],
                    )
                    state.faction_relations.change(first_faction, second_faction, delta)
                    log_relation_change(state, hour, first_faction, second_faction, delta, evt.id)


def process_distress_signals(state, hour: int) -> None:
    from zonesim.world.sector import get_distance

    for group in state.human_groups.values():
        members = active_members(state,  group)
        if not members:
            continue
        if hour - getattr(group, "last_distress_hour", -100) < 24:
            continue
        avg_health = sum(m.health_share for m in members) / len(members)
        if avg_health > 0.3 or state.rng.random() >= 0.5:
            continue
        group.last_distress_hour = hour
        npcs = {npc.id: npc for npc in state.humans}
        faction = npcs[group.leader_id].faction if group.leader_id in npcs else ""
        for npc in state.humans:
            if npc.status in (EntityStatus.DEAD, EntityStatus.EXILED):
                continue
            distance = get_distance(state.sectors, npc.sector_id, group.sector_id)
            if distance is None or distance > 3:
                continue
            kb = state.knowledge_bases.setdefault(npc.id, KnowledgeBase())
            kb.add_manual(
                npc.id, KnowledgeType.EVENT, subject_id=group.id,
                payload={
                    "type": "distress",
                    "sector_id": group.sector_id,
                    "group_id": group.id,
                    "faction": faction,
                    "hour": hour,
                },
                hour=hour,
            )
        state.news_manager.create_event(
            hour=hour, minute=5, sector_id=group.sector_id,
            event_type="distress_signal",
            participants=[m.id for m in members], result="sent", importance=45,
            summary=f"Группа {group.id} подаёт сигнал бедствия",
            details={"group_id": group.id, "sector_id": group.sector_id},
        )


def aid_distress_group(state, group, members, distress, hour):
    """Помощь прибывшей группы: передать заряд аптечки самому раненому."""
    target_group = state.human_groups.get(distress["group_id"])
    if target_group is None:
        return
    victims = [m for m in active_members(state,  target_group) if m.health_share < 0.95]
    if not victims:
        return
    patient = min(victims, key=lambda npc: npc.health_share)
    medkits = [
        state.items[item_id]
        for npc in members for item_id in npc.inventory
        if item_id in state.items
        and state.items[item_id].type is ItemType.MEDICINE
        and state.items[item_id].properties.get("charges", 0) > 0
    ]
    if not medkits:
        return
    patient.health = min(
        patient.max_health,
        patient.health + medkits[0].properties.get("heal_amount", 30),
    )
    use_medkit_charge(state,  medkits[0], members)
    state.news_manager.create_event(
        hour=hour, minute=50, sector_id=group.sector_id,
        event_type="distress_aid",
        participants=[m.id for m in members] + [patient.id],
        result="aided", importance=30,
        summary=f"Группа {group.id} помогла группе {target_group.id}",
        details={"group_id": target_group.id, "patient_id": patient.id},
    )
    # сигнал считается отработанным
    for kb in state.knowledge_bases.values():
        kb.facts = [
            f for f in kb.facts
            if not (
                f.fact_type == KnowledgeType.EVENT
                and f.payload.get("type") == "distress"
                and f.payload.get("group_id") == target_group.id
            )
        ]
