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

    def _process_distress_signals(self, hour: int) -> None:
        from zonesim.world.sector import get_distance

        for group in self.state.human_groups.values():
            members = active_members(self.state,  group)
            if not members:
                continue
            if hour - getattr(group, "last_distress_hour", -100) < 24:
                continue
            avg_health = sum(m.health_share for m in members) / len(members)
            if avg_health > 0.3 or self.state.rng.random() >= 0.5:
                continue
            group.last_distress_hour = hour
            npcs = {npc.id: npc for npc in self.state.humans}
            faction = npcs[group.leader_id].faction if group.leader_id in npcs else ""
            for npc in self.state.humans:
                if npc.status in (EntityStatus.DEAD, EntityStatus.EXILED):
                    continue
                distance = get_distance(self.state.sectors, npc.sector_id, group.sector_id)
                if distance is None or distance > 3:
                    continue
                kb = self.state.knowledge_bases.setdefault(npc.id, KnowledgeBase())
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
            self.state.news_manager.create_event(
                hour=hour, minute=5, sector_id=group.sector_id,
                event_type="distress_signal",
                participants=[m.id for m in members], result="sent", importance=45,
                summary=f"Группа {group.id} подаёт сигнал бедствия",
                details={"group_id": group.id, "sector_id": group.sector_id},
            )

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

    def _aid_distress_group(
        self, group: HumanGroup, members: list[HumanNPC], distress: dict, hour: int,
    ) -> None:
        """Помощь прибывшей группы: передать заряд аптечки самому раненому."""
        target_group = self.state.human_groups.get(distress["group_id"])
        if target_group is None:
            return
        victims = [m for m in active_members(self.state,  target_group) if m.health_share < 0.95]
        if not victims:
            return
        patient = min(victims, key=lambda npc: npc.health_share)
        medkits = [
            self.state.items[item_id]
            for npc in members for item_id in npc.inventory
            if item_id in self.state.items
            and self.state.items[item_id].type is ItemType.MEDICINE
            and self.state.items[item_id].properties.get("charges", 0) > 0
        ]
        if not medkits:
            return
        patient.health = min(
            patient.max_health,
            patient.health + medkits[0].properties.get("heal_amount", 30),
        )
        use_medkit_charge(self.state,  medkits[0], members)
        self.state.news_manager.create_event(
            hour=hour, minute=50, sector_id=group.sector_id,
            event_type="distress_aid",
            participants=[m.id for m in members] + [patient.id],
            result="aided", importance=30,
            summary=f"Группа {group.id} помогла группе {target_group.id}",
            details={"group_id": target_group.id, "patient_id": patient.id},
        )
        # сигнал считается отработанным
        for kb in self.state.knowledge_bases.values():
            kb.facts = [
                f for f in kb.facts
                if not (
                    f.fact_type == KnowledgeType.EVENT
                    and f.payload.get("type") == "distress"
                    and f.payload.get("group_id") == target_group.id
                )
            ]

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

    def _phase4_monster_intentions(self, hour: int) -> None:
        entities = {
            entity.id: entity
            for entity in self.state.humans + self.state.stationary_humans + self.state.monsters
        }
        for group in self.state.monster_groups.values():
            members = monster_group_members(self.state, group)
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
                for corpse in self.state.corpses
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

    def _check_monster_anomaly_contacts(self, hour: int, is_night: bool) -> None:
        for monster in self.state.monsters:
            if monster.id not in self._moved_monster_ids or monster.status != EntityStatus.ACTIVE:
                continue
            anomalies = [
                anomaly for anomaly in self.state.anomalies.values()
                if anomaly.sector_id == monster.sector_id and anomaly.status == AnomalyStatus.ACTIVE
            ]
            if not anomalies:
                continue
            anomaly = self.state.rng.choice(anomalies)
            group = self.state.monster_groups.get(monster.group_id)
            group_size = group.member_count if group else 1
            # Местные виды чувствуют аномалии; крупные мигранты — нет (§12.2)
            native_bonus = (
                0 if species_value(monster) == "large_migrator" else MONSTER_NATIVE_ANOMALY_BONUS
            )
            contact = check_anomaly_contact(
                entity_sector=monster.sector_id,
                anomaly=anomaly,
                rng_func=self.state.rng.random,
                attentiveness=max(1, monster.attentiveness - 2 * (group_size - 1)),
                known_bonus=native_bonus,
                is_night=is_night,
            )
            if contact["result"] != "hit":
                continue
            result = apply_anomaly_damage(
                monster.health, monster.max_health, anomaly, self.state.rng.random()
            )
            monster.health = result["new_health"]
            if monster.health <= 0:
                monster.status = EntityStatus.DEAD
                from zonesim.combat.loot import create_corpse
                create_corpse(self.state, monster, hour)
            self.state.news_manager.create_event(
                hour=hour, minute=5, sector_id=monster.sector_id,
                event_type="anomaly_hit", participants=[monster.id],
                result="dead" if monster.status == EntityStatus.DEAD else "hit",
                importance=60 if monster.status == EntityStatus.DEAD else 30,
                summary=f"Монстр {monster.id} попал в аномалию {anomaly.id}",
                details={"damage": result["damage"], "anomaly_id": anomaly.id},
            )

    # --- Вспомогательные методы намерений ---

    def _sleep_tick(self, npc: HumanNPC) -> None:
        """Сон: восстановление выносливости по §14.1 (комфорт 4 ч / иначе 6 ч)."""
        group = HumanGroup(id=-(npc.id + 1), members=[npc.id], sector_id=npc.sector_id)
        human_sleep_recover(
            group,
            sector_humans(self.state.humans, self.state.stationary_humans, npc.sector_id),
            self.state.time,
            self.state.rng,
            stationary={n.id: n for n in self.state.stationary_humans},
            shelters=self.state.shelters,
            temp_shelters=self.state.temp_shelters,
            sectors=self.state.sectors,
            faction=npc.faction,
        )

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

    def _rest_tick(self, npc: HumanNPC) -> None:
        """Отдых: ½ темпа комфортного сна при комфорте; на базе своей
        группировки — платное лечение до полного здоровья за 2 часа. (§14.3)"""
        group = self.state.human_groups.get(npc.group_id)
        member_ids = set(group.members) if group else set()
        # Комфорт отдыха — посторонний активный NPC в секторе (персонал базы,
        # другая группа); собственное присутствие группы комфортом не считается.
        comfort = any(
            other.status == EntityStatus.ACTIVE
            and other.sector_id == npc.sector_id
            and other.id not in member_ids
            for other in self.state.humans + self.state.stationary_humans
        )
        if comfort:
            max_st = npc.max_stamina
            npc.stamina = min(max_st, npc.stamina + max_st * 0.5 / HUMAN_COMFORT_HOURS)
        self._base_heal_tick(npc)

    def _base_heal_tick(self, npc: HumanNPC) -> None:
        """Лечение на базе своей группировки: курс 2 часа до полного
        здоровья, оплата — половина цены аптечки за курс."""
        home = home_sector_id(self.state.sectors, npc.faction, self._home_cache)
        if home is None or npc.sector_id != home or npc.health >= npc.max_health:
            return
        hour = self.state.time.hour
        heal_until = getattr(npc, "base_heal_until", -100)
        if hour >= heal_until:
            course_cost = round(trade_price(self.state, self.catalog, "gear.medkit.sanitar2") / 2, 1)
            if npc.money < course_cost:
                return  # не хватает денег — база не лечит
            npc.money -= course_cost
            npc.base_heal_until = hour + 2
        npc.health = min(npc.max_health, npc.health + npc.max_health / 2)

    def _research_tick(self, npc: HumanNPC, hour: int) -> None:
        """Исследование известной аномалии — основное действие часа (§12.3)."""
        kb = self.state.knowledge_bases.setdefault(npc.id, KnowledgeBase())
        known = [f for f in kb.get_facts(KnowledgeType.ANOMALY)
                 if f.payload.get("sector_id") == npc.sector_id]
        known_ids = {f.subject_id for f in known}

        target = next(
            (a for a in self.state.anomalies.values()
             if a.id in known_ids and a.sector_id == npc.sector_id
             and a.status == AnomalyStatus.ACTIVE),
            None,
        )
        if target is None:
            return

        update_stamina(npc, STAMINA_COST_RESEARCH, "research", self.state.time)
        outcome = research_anomaly(
            npc, target, hour,
            rng_value=self.state.rng.random(),
            prior_anomaly_knowledge=True,
        )
        result = outcome.get("result", "no_new_info")

        if result == "position_type_found":
            kb.add_manual(npc.id, KnowledgeType.ANOMALY, target.id, {
                "sector_id": npc.sector_id,
                "anomaly_type": target.anomaly_type.value,
                "concealment": target.concealment,
                "stability": target.stability,
                "researched": True,
                "has_artifact": True,  # артефакт обнаружен при исследовании
            }, hour)
            # Сформировавшийся артефакт извлекается (§12.3)
            give_artifact(self.state, npc, target, hour)
        elif result == "safe_path_found":
            kb.add_manual(npc.id, KnowledgeType.SAFE_PATH, target.id, {
                "sector_id": npc.sector_id, "active": True,
            }, hour)
        elif result == "artifact_found":
            kb.add_manual(npc.id, KnowledgeType.ANOMALY, target.id, {
                "sector_id": npc.sector_id, "has_artifact": True,
            }, hour)
            give_artifact(self.state, npc, target, hour)
        elif result == "damage_taken":
            start = npc.health
            npc.health = max(0, npc.health - outcome.get("damage", 0))
            if npc.health <= 0:
                set_unconscious_or_dead(self.state,  npc, start, hour, cause="research")

        if result != "no_new_info":
            self.state.news_manager.create_event(
                hour=hour, minute=30, sector_id=npc.sector_id,
                event_type="research", participants=[npc.id], result=result,
                importance=25, summary=f"NPC {npc.id} исследует аномалию {target.id}: {result}",
                details={"anomaly_id": target.id, "outcome": result},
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

    def _exit_tick(self, npc: HumanNPC, hour: int) -> None:
        """Попытка покинуть Зону с внешней границы (§14.6)."""
        border_ids = {s.id for s in self.state.sectors.values() if s.is_border}
        if npc.sector_id not in border_ids:
            return
        success, result = self.state.exile_manager.process_exile_attempt(
            npc, npc.sector_id, border_ids, self.state.rng,
        )
        if success:
            self.state.news_manager.create_event(
                hour=hour, minute=0, sector_id=npc.sector_id,
                event_type="exile", participants=[npc.id], result="exiled",
                importance=50, summary=f"NPC {npc.id} покинул Зону",
                details={"result": result},
            )
    def _process_corpse_action(self, group: HumanGroup, hour: int) -> dict | None:
        npcs = {npc.id: npc for npc in self.state.humans}
        members = [
            npcs[member_id] for member_id in group.members
            if member_id in npcs and npcs[member_id].status == EntityStatus.ACTIVE
        ]
        if not members or any(npc.id in self._combat_human_ids for npc in members):
            return None
        leader = npcs.get(group.leader_id)
        if leader not in members:
            leader = members[0]
        corpses = sorted(
            (
                corpse for corpse in self.state.corpses
                if corpse.sector_id == group.sector_id and corpse.status == "available"
                and (corpse.items or corpse.money > 0 or corpse.monster_parts)
            ),
            key=lambda corpse: corpse.id,
        )
        if not corpses:
            return None
        corpse = corpses[0]
        if corpse.items or corpse.money > 0:
            result = LootManager.loot_corpse(corpse, leader, members, self.state.items)
            action = "loot"
        else:
            result = LootManager.harvest_monster_parts(
                corpse, leader, self.state.items, self.state.next_item_id
            )
            self.state.next_item_id = result.get("next_item_id", self.state.next_item_id)
            action = "harvest"
        if not result["success"]:
            return None
        self.state.news_manager.create_event(
            hour=hour, minute=40, sector_id=group.sector_id,
            event_type=action, participants=[npc.id for npc in members], result="success",
            importance=15,
            summary=f"Группа {group.id} обработала труп {corpse.id} ({action})",
            details=result,
        )
        return result

    def _process_monster_feeding(self, hour: int) -> set[int]:
        fed_groups = set()
        for group_id, corpse_id in self._feeding_claims.items():
            group = self.state.monster_groups.get(group_id)
            corpse = next((item for item in self.state.corpses if item.id == corpse_id), None)
            if group is None or corpse is None or corpse.status != "available":
                continue
            members = monster_group_members(self.state, group)
            if not members or any(monster.id in self._combat_monster_ids for monster in members):
                continue  # группа не кормится частично: любой бой отменяет кормление всей группы
            result = self._feed_manager.consume(corpse, members[0], hour, self.state.items)
            if not result["success"]:
                continue
            for monster in members[1:]:
                monster.stamina = min(monster.max_stamina, monster.stamina + 30)
            fed_groups.add(group_id)
            self.state.news_manager.create_event(
                hour=hour, minute=45, sector_id=group.sector_id,
                event_type="feeding", participants=[monster.id for monster in members],
                result="consumed", importance=15,
                summary=f"Группа монстров {group.id} съела труп {corpse.id}",
                details=result,
            )
        return fed_groups

    def _process_monster_rest(self, fed_groups: set[int], is_night: bool) -> None:
        for group in self.state.monster_groups.values():
            # Регенерация здоровья: пассивная, усиленная в час отдыха (§14.3)
            for monster in monster_group_members(self.state, group, active_only=False):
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
            members = monster_group_members(self.state, group, active_only=False)
            if not members or any(monster.id in self._combat_monster_ids for monster in members):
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
            if active and is_night and self.state.rng.random() < 0.3:
                for monster in active:
                    monster.status = EntityStatus.SLEEPING
                    monster.stamina = min(monster.max_stamina, monster.stamina + 50)
            elif sleeping and self.state.rng.random() < 0.5:
                for monster in sleeping:
                    monster.status = EntityStatus.ACTIVE
                    monster.stamina = min(monster.max_stamina, monster.stamina + 50)

    def _process_destroy_anomaly(
        self, group: HumanGroup, hour: int, is_night: bool,
    ) -> bool:
        """Разрушение аномалии комплектом — основное действие часа (§12.4)."""
        members = active_members(self.state,  group)
        if not members or any(npc.id in self._combat_human_ids for npc in members):
            return False
        anomaly = next(
            (
                a for a in self.state.anomalies.values()
                if a.sector_id == group.sector_id and a.status == AnomalyStatus.ACTIVE
            ),
            None,
        )
        if anomaly is None:
            return False
        _, kit = group_kit(self.state, 
            members, ItemType.DESTROY_KIT,
            lambda item: item.properties.get("target_anomaly_type") == anomaly.anomaly_type.value,
        )
        if kit is None:
            return False
        leader = group_leader(group, members)
        attentiveness = round(sum(npc.attentiveness for npc in members) / len(members))
        result = attempt_destroy_anomaly(
            anomaly,
            base_damage=kit.properties["stability_damage"],
            kit_condition=kit.condition,
            quality=kit.properties.get("quality", 1.0),
            group_attentiveness=attentiveness,
            participants_count=len(members),
        )
        kit.condition = result["kit_new_condition"]
        if kit.condition <= 0:
            consume_item(self.state, kit, members)
        for member in members:
            update_stamina(member, STAMINA_COST_RESEARCH, "destroy", self.state.time)

        # Каждая попытка сопровождается проверкой воздействия аномалии (§12.4)
        contact = check_anomaly_contact(
            entity_sector=group.sector_id,
            anomaly=anomaly,
            rng_func=self.state.rng.random,
            attentiveness=attentiveness,
            is_night=is_night,
        )
        if contact["result"] == "hit":
            victim = self.state.rng.choice(members)
            start = victim.health
            damage_result = apply_anomaly_damage(
                victim.health, victim.max_health, anomaly, self.state.rng.random(),
            )
            victim.health = damage_result.get("new_health", victim.health)
            if victim.health <= 0:
                set_unconscious_or_dead(self.state,  victim, start, hour, cause="anomaly")

        if result["destroyed"]:
            parts = get_anomaly_parts_after_destruction(anomaly)
            for _ in range(parts["quantity"]):
                create_item(self.state, 
                    ItemType.ANOMALY_PART, "Часть аномалии", 40.0, leader.id,
                    properties={
                        "anomaly_type": anomaly.anomaly_type.value,
                        "source_anomaly_id": anomaly.id,
                    },
                )
            # уже сформировавшийся артефакт может быть извлечён (§12.4)
            give_artifact(self.state, leader, anomaly, hour)
            self.state.news_manager.create_event(
                hour=hour, minute=40, sector_id=group.sector_id,
                event_type="anomaly_destroyed",
                participants=[npc.id for npc in members],
                result="destroyed", importance=50,
                summary=f"Группа {group.id} разрушила аномалию {anomaly.id}",
                details={"anomaly_id": anomaly.id, "damage_dealt": result["damage_dealt"]},
            )
        else:
            self.state.news_manager.create_event(
                hour=hour, minute=40, sector_id=group.sector_id,
                event_type="anomaly_destroyed",
                participants=[npc.id for npc in members],
                result="damaged", importance=20,
                summary=(
                    f"Группа {group.id} повредила аномалию {anomaly.id}"
                    f" (устойчивость {result['new_stability']})"
                ),
                details={"anomaly_id": anomaly.id, "damage_dealt": result["damage_dealt"]},
            )
        return True

    def _process_capture_monster(self, group: HumanGroup, hour: int) -> bool:
        """Захват живого монстра — основное действие часа (§16.8)."""
        members = active_members(self.state,  group)
        if not members or any(npc.id in self._combat_human_ids for npc in members):
            return False
        target = capture_target(self.state, group)
        if target is None:
            return False
        _, kit = group_kit(self.state, 
            members, ItemType.CAPTURE_KIT,
            lambda item: item.properties.get("target_species") == species_value(target),
        )
        if kit is None:
            return False
        leader = group_leader(group, members)
        chance = CaptureManager.calculate_capture_chance(
            health_share=target.health_share,
            attacker_att=max(npc.attentiveness for npc in members),
            target_att=target.attentiveness,
            num_attackers=min(len(members), 4),
            kit_bonus=kit.properties.get("capture_bonus", 0),
        )
        success = CaptureManager.resolve_capture(self.state.rng.random(), chance)
        species = species_value(target)
        if success:
            rank = kit.properties.get("danger_rank", 1)
            create_item(self.state, 
                ItemType.LIVE_MONSTER, f"Живой монстр ({species})",
                200.0 + 300.0 * rank, leader.id,
                properties={"species": species, "source_monster_id": target.id},
            )
            # монстр выводится из активной популяции, но остаётся в мире
            monster_group = self.state.monster_groups.get(target.group_id)
            if monster_group and target.id in monster_group.members:
                monster_group.members.remove(target.id)
            target.status = EntityStatus.EXILED
            target.group_id = None
            self.state.news_manager.create_event(
                hour=hour, minute=40, sector_id=group.sector_id,
                event_type="monster_captured",
                participants=[npc.id for npc in members] + [target.id],
                result="captured", importance=45,
                summary=f"Группа {group.id} взяла в плен монстра {target.id} ({species})",
                details={
                    "monster_id": target.id, "species": species,
                    "capture_chance": round(chance, 1),
                },
            )
        else:
            wear = self.state.rng.randint(*CaptureManager.get_kit_damage_on_failure())
            kit.condition = max(0, kit.condition - wear)
            if kit.condition <= 0:
                consume_item(self.state, kit, members)
            if self.state.rng.random() < 0.5:
                victim = self.state.rng.choice(members)
                start = victim.health
                victim.health = max(0, victim.health - max(5, round(target.attack * 0.5)))
                if victim.health <= 0:
                    set_unconscious_or_dead(self.state,  victim, start, hour, cause="capture")
                outcome = "counterattack"
            else:
                # монстр уходит: уходит вся его группа, чтобы не разделять состав
                monster_group = self.state.monster_groups.get(target.group_id)
                sector = self.state.sectors.get(target.sector_id)
                if sector and sector.neighbors:
                    flee_sector = self.state.rng.choice(list(sector.neighbors))
                    target.sector_id = flee_sector
                    if monster_group is not None:
                        monster_group.sector_id = flee_sector
                        for member in monster_group_members(self.state, monster_group, active_only=False):
                            member.sector_id = flee_sector
                outcome = "escaped"
            self.state.news_manager.create_event(
                hour=hour, minute=40, sector_id=group.sector_id,
                event_type="monster_captured",
                participants=[npc.id for npc in members] + [target.id],
                result="failed", importance=20,
                summary=f"Группа {group.id} не смогла взять монстра {target.id}: {outcome}",
                details={
                    "monster_id": target.id, "outcome": outcome,
                    "capture_chance": round(chance, 1),
                },
            )
        return True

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
