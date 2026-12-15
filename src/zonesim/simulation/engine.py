"""Главный движок симуляции. Связывает все модули в почасовой цикл (§8 ТЗ)."""

from __future__ import annotations

from dataclasses import field, replace
from typing import Any

from zonesim.core.time import GameTime, SeededRNG
from zonesim.world.entity import HumanNPC, Monster, MonsterSpecies, EntityStatus
from zonesim.combat.loot import EquipmentManager, LootManager
from zonesim.world.item import Item, ItemType, give_item

from zonesim.core.config import GameConfig, DEFAULT_GUARDS_PER_BASE
from zonesim.generation.worldgen import generate_world
from zonesim.generation.migration import process_migration

from zonesim.combat import CombatSystem
from zonesim.combat.base import Combatant, CombatFactory
from zonesim.combat.unconscious import calculate_unconscious_chance, resolve_unconscious_check

from zonesim.actions.detection import check_anomaly_detection
from zonesim.actions.capture import capture_target

from zonesim.ai import (
    ARTIFACT_SEARCH,
    CAPTURE,
    CREATE_SHELTER,
    DESTROY,
    EXIT,
    EXPLORE,
    HELP,
    RESEARCH,
    REST,
    SHELTER,
    SLEEP,
    IntentionContext,
    choose_explore_target,
    choose_intention,
    edge_cost,
    edge_key,
    known_anomaly_sectors,
    next_step_towards,
)

from zonesim.needs.sleep import (
    HUMAN_COMFORT_HOURS,
    STAMINA_COST_AWAKE,
    STAMINA_COST_MOVEMENT,
    STAMINA_COST_RESEARCH,
    human_sleep_recover,
    update_stamina,
)

from zonesim.anomalies.research import research_anomaly

from zonesim.world.group import HumanGroup, MonsterGroup
from zonesim.world.catalog import ItemCatalog
from zonesim.world.shelter import StormShelter, Shelter, init_shelters
from zonesim.monsters.behavior import choose_group_intention, select_weakest_target, species_value
from zonesim.monsters.feed import FeedManager
from zonesim.monsters.hunt import should_pursue
from zonesim.world.faction import group_faction, home_sector_id, distance_to_border
from zonesim.world.sectors import sector_humans
from zonesim.combat.power import squad_power, monster_group_power

from zonesim.combat.medkit import use_medkit_charge, emergency_medkit
from zonesim.combat.results import resolve_zero_health, set_unconscious_or_dead, apply_battle_result
from zonesim.combat.execution import execute_battles
from zonesim.combat.loot import damage_carried_valuables
from zonesim.combat.guards import base_guards

from zonesim.needs.healing import rest_heal
from zonesim.needs.artifact import give_artifact

from zonesim.economy.trader import (
    sell_loot, conditional_trader_is_active, conditional_trader_can_sleep,
    conditional_trader_base_sector, init_trader_stock, find_trader_for_item,
    schedule_conditional_trader, process_conditional_trader_schedule,
    broadcast_conditional_trader_info, spawn_conditional_trader,
    expire_conditional_trader_if_expired,
    purchase_plan, process_rest_trade,
    process_rest_exchanges, exchange_knowledge, barter_groups,
)
from zonesim.economy.pricing import (
    trade_price, calculate_sell_price, get_type_multiplier, calculate_stock_multiplier,
)
from zonesim.economy.export import process_daily_export
from zonesim.relations.snapshot import save_relation_snapshot
from zonesim.world.groups import group_kit, active_members, group_leader
from zonesim.world.groups import monster_group_members, sync_human_groups, sync_monster_groups
from zonesim.world.shelter import (
    shelter_sector_ids, group_in_shelter, shelter_targets, process_create_shelter,
    free_emptied_shelters, update_shelter_participants,
    process_shelter_occupation, create_shelter_occupied_knowledge,
    process_emission_shelter_assault, stale_shelter_occupied_knowledge,
    group_can_create_shelter,
)
from zonesim.actions.movement import walk
from zonesim.knowledge import group_detector_bonus
from zonesim.knowledge.expiry import expire_findings
from zonesim.world.trails import (
    trail_set, roll_trail_blockage, roll_trail_blockages, init_trails,
)
from zonesim.world.item import create_item, consume_item, sync_npc_from_items, spawn_catalog_item, give_starting_equipment
from zonesim.relations.journal import check_and_journal_relations, log_relation_change
from zonesim.anomalies.emission import (
    emission_safe_sectors, is_group_emission_sheltered, emission_active, emission_known,
    process_emission_schedule, broadcast_emission_warning, mark_group_emission_exposed,
    apply_emission_exposure,
)

from zonesim.economy.contracts import ContractManager
from zonesim.economy.trade import CaptureManager, ImportExportManager, ExportRecord
from zonesim.economy.guards import equip_guard, spawn_guard, process_guard_rotation

from zonesim.anomalies.core import Anomaly as AnomalyEntity, AnomalyType, AnomalyStatus
from zonesim.anomalies.damage import apply_anomaly_damage, check_anomaly_contact
from zonesim.anomalies.artifact import ArtifactManager, Artifact
from zonesim.anomalies.migration import check_anomaly_migration, anomaly_move_candidates, move_all_anomalies
from zonesim.anomalies.destroy import attempt_destroy_anomaly, get_anomaly_parts_after_destruction
from zonesim.anomalies.emission import (
    EMISSION_ARTIFACT_ACCELERATION,
    EMISSION_EXPOSURE_DAMAGE,
    EMISSION_EXPOSURE_KILL_HOUR,
    EMISSION_MONSTER_SHELTER_CHANCE,
    EMISSION_MONSTER_STAY_MAX,
    EMISSION_MONSTER_STAY_MIN,
    EMISSION_TRAIL_BLOCK_CHANCE,
    SHELTER_COUNT,
    is_emission_active,
    is_emission_known,
    roll_duration,
    roll_warning_lead,
    schedule_next_emission,
)

from zonesim.monsters.migration import MonsterMigrationManager
from zonesim.monsters.hunt import calculate_hunt_chance

from zonesim.relations.personal import PersonalRelations
from zonesim.relations.factions import FactionRelations
from zonesim.relations.development import DevelopmentManager, ExileManager, FactionChangeManager
from zonesim.relations.news import NewsManager

from zonesim.knowledge.fact import KnowledgeBase, KnowledgeType
from zonesim.persistence import SaveManager
from zonesim.simulation.invariants import InvariantViolation, assert_world_invariants
from zonesim.simulation.state import SimulationState
from zonesim.simulation.context import SimulationContext
from zonesim.simulation.phases import (
    run_phase0_check,
    run_phase1_scheduled,
    run_phase2_environment,
    run_phase3_knowledge,
    run_phase4_intentions,
    run_phase5_movement,
    run_phase6_detections,
    run_phase7_actions,
    run_phase8_environment,
    run_phase9_consequences,
    run_phase10_report,
)

# Регенерация здоровья монстров, доля макс. здоровья в час (§13, §14.3)
MONSTER_HEALTH_REGEN_PASSIVE = 0.02
MONSTER_HEALTH_REGEN_REST = 0.08
# Передышка между боями для групп, часов (§11.1)
COMBAT_COOLDOWN_HOURS = 6
# Бонус местных видов монстров к обнаружению аномалий (§12.2)
MONSTER_NATIVE_ANOMALY_BONUS = 25
# База — укрепление: бонус защиты обороняющихся (§7.16)
BASE_FORTIFICATION_BONUS = 0.7
# Монстры не атакуют, если конечная сила цели превышает их силу более чем вдвое
MONSTER_ATTACK_POWER_LIMIT = 1.6
# Видовая сила монстров (§11.2), ключи — канонические значения вида
SPECIES_POWER_VALUE = {
    "territorial_predator": 0.33,
    "scavenger_pack": 0.70,
    "large_migrator": 4.00,
}


class SimulationEngine:
    """Главный движок симуляции. Интегрирует все модули."""

    def __init__(self, seed: int = 42, config: dict | None = None, save_directory=None):
        self.state = SimulationState(rng=SeededRNG(seed), config=config or {})
        self.context = SimulationContext(self.state)
        self.context.engine_ref = self
        self.save_manager = SaveManager(save_directory) if save_directory is not None else None
        self.catalog = ItemCatalog.load((self.state.config or {}).get("catalog_path"))
        self._home_cache: dict[str, int | None] = {}
        self._border_dist: dict[int, int] | None = None
        self._pending_battles: list[dict] = []
        self._combat_human_ids: set[int] = set()
        self._combat_monster_ids: set[int] = set()
        self._moved_human_ids: set[int] = set()
        self._moved_monster_ids: set[int] = set()
        self._feeding_claims: dict[int, int] = {}
        self._feed_manager = FeedManager()
        self._generate_world()

    @classmethod
    def from_state(cls, state: SimulationState, save_directory=None) -> SimulationEngine:
        engine = cls.__new__(cls)
        engine.state = state
        engine.context = SimulationContext(state)
        engine.context.engine_ref = engine
        engine.save_manager = SaveManager(save_directory) if save_directory is not None else None
        engine.catalog = ItemCatalog.load((state.config or {}).get("catalog_path"))
        engine._home_cache = {}
        engine._border_dist = None
        engine._pending_battles = []
        engine._combat_human_ids = set()
        engine._combat_monster_ids = set()
        engine._moved_human_ids = set()
        engine._moved_monster_ids = set()
        engine._feeding_claims = {}
        engine._feed_manager = FeedManager()
        return engine

    @classmethod
    def load(cls, slot: str, directory) -> SimulationEngine:
        manager = SaveManager(directory)
        return cls.from_state(manager.load(slot), save_directory=directory)

    def save(self, slot: str):
        if self.save_manager is None:
            raise RuntimeError("Каталог сохранений не настроен")
        return self.save_manager.save(slot, self.state)

    def _generate_world(self) -> None:
        """Генерирует мир по seed и config."""
        cfg = self.state.config
        result = generate_world(
            seed=self.state.rng.randint(1, 999999),
            config=cfg if cfg else None,
        )

        self.state.sectors = result["sectors"]
        self.state.humans = result["humans"]
        self.state.stationary_humans = result["stationary_humans"]
        self.state.human_groups = result["human_groups"]
        self.state.monsters = result["monsters"]
        self.state.anomalies = {a.id: a for a in result["anomalies"]}

        # Инициализация ID
        all_humans = self.state.humans + self.state.stationary_humans
        self.state.next_human_id = max((h.id for h in all_humans), default=-1) + 1
        self.state.next_monster_id = max((m.id for m in self.state.monsters), default=0) + 1
        self.state.next_anomaly_id = max((a.id for a in self.state.anomalies.values()), default=0) + 1
        self.state.next_group_id = max(self.state.human_groups, default=-1) + 1
        for npc in all_humans:
            give_starting_equipment(self.state, npc, self.catalog)
        for npc in self.state.stationary_humans:
            if npc.stationary_role == "guard":
                equip_guard(self.state, npc, self.catalog)
        init_trader_stock(self.state, self.catalog)
        init_trails(self.state)
        init_shelters(self.state, self.state.rng)
        roll_trail_blockages(self.state)
        self.state.next_emission_hour = schedule_next_emission(self.state.rng)
        sync_monster_groups(self.state)

    # --- Выброс (§12.7) — все функции перенесены в anomalies/emission.py

    # --- Находки: срок жизни ~суток (§16.10) ---

    # --- Сигналы бедствия (§16.10) ---

    def _active_distress_for(self, group: HumanGroup, hour: int) -> dict | None:
        """Самый свежий активный сигнал, известный группе."""
        humans = {npc.id: npc for npc in self.state.humans}
        best: dict | None = None
        for member_id in group.members:
            npc = humans.get(member_id)
            if npc is None:
                continue
            kb = self.state.knowledge_bases.get(npc.id)
            if kb is None:
                continue
            for fact in kb.get_facts(KnowledgeType.EVENT):
                payload = fact.payload
                if payload.get("type") != "distress":
                    continue
                if payload.get("group_id") == group.id:
                    continue
                if hour - payload.get("hour", -100) > 24:
                    continue
                if best is None or payload["hour"] > best["hour"]:
                    best = payload
        return best

    # --- Ротация охраны: раненый уходит лечиться, пост занимает резервист ---
    # Расхождение ТЗ/код: ТЗ указывает 2, в коде DEFAULT_GUARDS_PER_BASE = 4
    # (см. config.py). Инвариант #11 проверяет >= DEFAULT_GUARDS_PER_BASE.

    # Наценка торговцев поверх каталога (используется trade_price, остаётся)
    TRADE_MARKUP = 1.2
    # Стартовое количество в запасе по категориям (используется trade_price, остаётся)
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

    # === Инвариант #17: журнал изменений отношений фракций ===

    def simulate_hour(self) -> dict[str, Any]:
        """
        Выполняет один час симуляции. (§8 ТЗ)
        Возвращает сводку по событиям часа.
        """
        hour = self.state.time.hour
        day = self.state.time.day
        phase = self.state.time.current_phase
        is_night = self.state.time.is_night()

        # Контекст текущего часа
        self.context.hour = hour
        self.context.day = day
        self.context.phase = phase
        self.context.is_night = is_night
        self.context.events = []
        self.context.phase_results = {}

        events: list[dict] = []

        # Сохраняем снимок отношений перед шагом (для инварианта #17)
        save_relation_snapshot(self.state)
        # Очищаем intention_knowledge_used — данные не должны смешиваться между часами
        self.state.intention_knowledge_used = {}

        # Фаза 0: Проверка состояния
        run_phase0_check(self.context)

        # Фаза 1: Запланированные события
        run_phase1_scheduled(self.context)

        # Фаза 2: Окружающая среда и торговля
        run_phase2_environment(self.context)

        # Фаза 3: Обнаружение и распространение сведений
        run_phase3_knowledge(self.context)

        # Фаза 4: Выбор намерений
        run_phase4_intentions(self.context)

        # Фаза 5: Перемещение
        run_phase5_movement(self.context)

        # Фаза 6: Обнаружение и встречи
        run_phase6_detections(self.context)

        # Фаза 7: Основные действия
        run_phase7_actions(self.context)

        # Фаза 8: Воздействие окружающей среды
        run_phase8_environment(self.context)

        # Фаза 9: Последствия
        run_phase9_consequences(self.context)

        # Перед проверкой инвариантов — финальная согласованность укрытий (#23)
        free_emptied_shelters(self.state, hour)

        # Проверка инвариантов мира (§22 ТЗ) — ПОСЛЕ шага, на моменте часа
        errors = assert_world_invariants(self.state)
        if errors:
            raise InvariantViolation(
                f"Hour={hour}, Day={day}: " + "; ".join(errors[:10])
            )

        # Фаза 10: сначала фиксируется следующий час, затем выполняется автосохранение
        self.state.time.advance()
        run_phase10_report(self.context)

        # Заполнить events событиями часа из news_manager
        events = [
            e.to_dict()
            for e in self.state.news_manager.events
            if e.hour == hour
        ]

        return {
            "hour": hour,
            "day": day,
            "phase": phase.value,
            "is_night": is_night,
            "events": events,
        }

    # --- Вспомогательные методы намерений ---

    def _unconscious_tick(self, npc: HumanNPC, hour: int) -> None:
        """Бессознательные состояния (§11.10, §14.2)."""
        if getattr(npc, "unconscious_reason", "") == "health_zero":
            # Сначала группа тратит медикаменты на своего бойца (§11.10)
            group = self.state.human_groups.get(npc.group_id)
            member_ids = set(group.members) if group else {npc.id}
            medkit = None
            owner = None
            for other in self.state.humans:
                if other.id not in member_ids or other.id == npc.id:
                    continue
                for item_id in other.inventory:
                    item = self.state.items.get(item_id)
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
                use_medkit_charge(self.state,  medkit, [owner] if owner else [])
                sync_npc_from_items(self.state, owner)
                return
            # Без медицинской помощи бессознательный с здоровьем 0 становится трупом (§11.10)
            if hour - getattr(npc, "unconscious_start_hour", hour) >= 1:
                npc.status = EntityStatus.DEAD
                self.state.news_manager.create_event(
                    hour=hour, minute=0, sector_id=npc.sector_id,
                    event_type="npc_death", participants=[npc.id], result="dead",
                    importance=60, summary=f"NPC {npc.id} умер от ран без помощи",
                    details={"cause": "unconscious_no_aid"},
                )
            return
        # Истощение: минимум час, затем пробуждение с 10% выносливости (§14.2)
        group = HumanGroup(id=-(npc.id + 1), members=[npc.id], sector_id=npc.sector_id)
        human_sleep_recover(
            group, sector_humans(self.state.humans, self.state.stationary_humans, npc.sector_id), self.state.time, self.state.rng,
        )

    def _process_artifact_sales(self, hour: int) -> None:
        """Продажа артефактов торговцу по формулам §16.3.

        Если NPC находится в секторе стационарного торговца и имеет артефакты,
        артефакт автоматически предлагается на продажу по цене:
        SellPrice = BasePrice × StockMultiplier × TypeMultiplier.
        """
        for trader in self.state.stationary_humans:
            if trader.stationary_role != "trader" or trader.status != EntityStatus.ACTIVE:
                continue
            trader_sector = trader.sector_id
            # Ищем мобильных NPC в секторе торговца
            for npc in self.state.humans:
                if npc.status != EntityStatus.ACTIVE or npc.sector_id != trader_sector:
                    continue
                # NPC продает все артефакты
                for art_id in list(npc.artifacts):
                    art = next(
                        (a for a in self.state.artifacts.artifacts if a.id == art_id),
                        None,
                    )
                    if art is None:
                        continue
                    # Рассчитываем цену по формуле §16.3
                    base_price = 200.0  # базовая цена артефакта
                    type_multiplier = 3.0  # TYPE_MULTIPLIERS["artifact"]
                    current_stock = sum(
                        1 for a in self.state.artifacts.artifacts if a.discovered
                    )
                    target_stock = 5
                    stock_mult = calculate_stock_multiplier(current_stock, target_stock)
                    sell_price = round(
                        base_price * stock_mult * type_multiplier, 2
                    )
                    # Проверяем деньги у NPC
                    if npc.money < sell_price:
                        continue
                    # Транзакция
                    npc.money -= int(sell_price)
                    trader.money += int(sell_price)
                    npc.artifacts.remove(art_id)
                    # Удаляем предмет из инвентаря
                    for item_id in list(npc.inventory):
                        item = self.state.items.get(item_id)
                        if item and item.properties.get("artifact_id") == art_id:
                            npc.inventory.remove(item_id)
                            self.state.items.pop(item_id, None)
                            break
                    self.state.news_manager.create_event(
                        hour=hour,
                        minute=0,
                        sector_id=trader_sector,
                        event_type="artifact_sale",
                        participants=[npc.id, trader.id],
                        result="sold",
                        importance=25,
                        summary=f"NPC {npc.id} продал артефакт ({art.rarity}) торговцу {trader.id} за {int(sell_price)}",
                        details={
                            "artifact_id": art_id,
                            "rarity": art.rarity,
                            "price": sell_price,
                        },
                    )
                    # Лимит 1 артефакт в час на торговца- NPC
                    break

    def _process_artifact_formations(self, hour: int) -> None:
        """Формирование артефактов — Фаза 2: Окружающая среда. (§12.5)"""
        # Формирование артефактов; во время выброса — с ускорением (§12.7)
        acceleration = (
            EMISSION_ARTIFACT_ACCELERATION if emission_active(self.state, hour) else 1
        )
        for anomaly in self.state.anomalies.values():
            if anomaly.status == AnomalyStatus.ACTIVE:
                artifact_result = self.state.artifacts.check_artifact_formation(
                    anomaly, hour, rng=self.state.rng, acceleration=acceleration,
                )
                if artifact_result["formed"]:
                    self.state.news_manager.create_event(
                        hour=hour,
                        minute=0,
                        sector_id=anomaly.sector_id,
                        event_type="artifact_form",
                        participants=[],
                        result="formed",
                        importance=40,
                        summary=f"Артефакт {artifact_result['rarity']} сформировался",
                        details=artifact_result,
                    )

    def get_state_summary(self) -> dict[str, Any]:
        """Получает сводку текущего состояния."""
        active_humans = sum(1 for h in self.state.humans if h.status == EntityStatus.ACTIVE)
        active_monsters = sum(1 for m in self.state.monsters if m.status == EntityStatus.ACTIVE)
        active_anomalies = sum(1 for a in self.state.anomalies.values() if a.status == AnomalyStatus.ACTIVE)

        return {
            "hour": self.state.time.hour,
            "day": self.state.time.day,
            "phase": self.state.time.current_phase.value,
            "is_night": self.state.time.is_night(),
            "active_humans": active_humans,
            "stationary_humans": len(self.state.stationary_humans),
            "human_groups": len(self.state.human_groups),
            "active_monsters": active_monsters,
            "active_anomalies": active_anomalies,
            "total_events": self.state.news_manager.get_total_count(),
        }
