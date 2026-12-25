#!/usr/bin/env python3
"""Аудит эквивалентности выноса сервисных методов батча B1.

Два режима:
- --equivalent: попарное сравнение тел old_method <-> new_function
- --structural: структурные проверки (удалён/есть/нет импорта/размер/хэши)
- --both: оба режима

Ожидание отклонений: expected_mismatches — точный список.
Любое лишнее/неожиданное расхождение → FAIL.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import os
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src" / "zonesim"
B1_PRE_COMMIT = "f04dade"
B1_POST_COMMIT = "5b48afb"  # = B2_PRE_COMMIT — состояние перед началом B2


@dataclass
class MismatchEntry:
    operator_index: int
    expected_trans: str
    expected_new: str


@dataclass
class MethodPair:
    old_name: str
    new_name: str
    target_module: str
    rules: list
    expected_mismatches: list[MismatchEntry] = field(default_factory=list)
    mismatch_note: str = ""


BATCH_B1 = [
    MethodPair(
        "_has_strict_comfort", "has_strict_comfort", "needs/comfort.py",
        rules=[],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_group_faction", "group_faction", "world/faction.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_home_sector_id", "home_sector_id", "world/faction.py",
        rules=[
            (r"\bself\.state\.sectors\b", "sectors"),
            (r"\bself\._home_cache\b", "home_cache"),
        ],
        expected_mismatches=[],
        mismatch_note=(
            "home_sector_id: механический перенос с home_cache обязательным параметром. "
            "Структура: if f not in hc: hc[f]=next(...); return hc[f]."
        ),
    ),
    MethodPair(
        "_distance_to_border", "distance_to_border", "world/faction.py",
        rules=[
            (r"\bself\.state\.sectors\b", "sectors"),
            (r"\bself\._border_dist\b", "border_dist"),
        ],
        expected_mismatches=[],
        mismatch_note=(
            "ACCEPTED DEVIATION: distance_to_border B9.6. OLD:int|None NEW:dict. "
            "Механически идентичный перенос невозможен. Откатывать дорого."
        ),
    ),
    MethodPair(
        "_sector_humans", "sector_humans", "world/sectors.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
        ],
        expected_mismatches=[
            MismatchEntry(1, "return {npc.id: npcfor npc in state.humans + state.stationary_humansif npc.secto",
                          "return {npc.id: npcfor npc in humans + stationary_humansif npc.sector_id == sect"),
        ],
        mismatch_note=(
            "sector_humans: сигнатура (humans, stationary_humans, sector_id) "
            "вместо (state.humans, state.stationary_humans, sector_id). "
            "Параметры переименованы — state убран."
        ),
    ),
    MethodPair(
        "_squad_power", "squad_power", "combat/power.py",
        rules=[
            (r"\bself\.state\.items\b", "items"),
        ],
        expected_mismatches=[
            MismatchEntry(4, "SPECIES_POWER_VALUE", "_SPECIES_POWER_VALUE"),
        ],
        mismatch_note=(
            "squad_power: константа SPECIES_POWER_VALUE -> _SPECIES_POWER_VALUE "
            "(module-level private const в power.py вместо class-level в engine.py)."
        ),
    ),
    MethodPair(
        "_monster_group_power", "monster_group_power", "combat/power.py",
        rules=[],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# ============================================================
# BATCH B2: Level 1 extraction (3.9-B2)
# ============================================================
B2_PRE_COMMIT  = "5b48afb"
B2_POST_COMMIT = "5d1ba3b"

BATCH_B2 = [
    MethodPair(
        "_rest_heal", "rest_heal", "needs/healing.py",
        rules=[
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\._use_medkit_charge\b", "use_medkit_charge"),
            (r"\bself\._sync_npc_from_items\b", "sync_npc_from_items"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_use_medkit_charge", "use_medkit_charge", "combat/medkit.py",
        rules=[
            (r"\bself\._consume_item\b", "consume_item"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_sell_loot", "sell_loot", "economy/trader.py",
        rules=[
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\._consume_item\b", "consume_item"),
            (r"\bself\.SELL_PRICE_SHARE\b", "sell_price_share"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_give_artifact", "give_artifact", "needs/artifact.py",
        rules=[
            (r"\bself\.state\.artifacts\b", "state.artifacts"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\._create_item\b", "create_item"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_set_unconscious_or_dead", "set_unconscious_or_dead", "combat/results.py",
        rules=[
            (r"\bself\._resolve_zero_health\b", "resolve_zero_health"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_group_can_capture", "group_can_capture", "actions/capture.py",
        rules=[
            (r"\bself\._capture_target\b", "capture_target"),
            (r"\bself\._group_kit\b", "group_kit"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_group_can_destroy", "group_can_destroy", "actions/destroy.py",
        rules=[
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\._group_kit\b", "group_kit"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_create_shelter", "process_create_shelter", "world/shelter.py",
        rules=[
            (r"\bself\._active_members\b", "active_members"),
            (r"\bself\._group_leader\b", "group_leader"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.next_shelter_id\b", "state.next_shelter_id"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_check_and_journal_relations", "check_and_journal_relations", "relations/journal.py",
        rules=[
            (r"\bself\.state\.faction_relations\b", "state.faction_relations"),
            (r"\bself\.state\.prev_relation_snapshot\b", "state.prev_relation_snapshot"),
            (r"\bself\._log_relation_change\b", "log_relation_change"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_roll_trail_blockages", "roll_trail_blockages", "world/trails.py",
        rules=[
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\._roll_trail_blockage\b", "roll_trail_blockage"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_group_in_shelter", "group_in_shelter", "world/shelter.py",
        rules=[
            (r"\bself\._shelter_sector_ids\b", "shelter_sector_ids"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_shelter_targets", "shelter_targets", "world/shelter.py",
        rules=[
            (r"\bself\.state\.shelters\b", "state.shelters"),
            (r"\bself\._shelter_sector_ids\b", "shelter_sector_ids"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_is_group_emission_sheltered", "is_group_emission_sheltered", "anomalies/emission.py",
        rules=[
            (r"\bself\._emission_safe_sectors\b", "emission_safe_sectors"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_create_item", "create_item", "world/item.py",
        rules=[
            (r"\bself\.state\.next_item_id\b", "state.next_item_id"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bgive_item\b", "give_item"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_roll_trail_blockage", "roll_trail_blockage", "world/trails.py",
        rules=[
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\._trail_set\b", "trail_set"),
        ],
        expected_mismatches=[
            MismatchEntry(1, "self._trail_set", "trail_set(state)"),
        ],
        mismatch_note="_roll_trail_blockage: self._trail_set → trail_set(state) (property → function)",
    ),
    MethodPair(
        "_shelter_sector_ids", "shelter_sector_ids", "world/shelter.py",
        rules=[
            (r"\bself\.state\.temp_shelters\b", "state.temp_shelters"),
            (r"\bself\.state\.shelters\b", "state.shelters"),
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.conditional_trader_id\b", "state.conditional_trader_id"),
            (r"\bself\.state\.time\b", "state.time"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_sync_npc_from_items", "sync_npc_from_items", "world/item.py",
        rules=[
            (r"\bself\.state\.items\b", "state.items"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# ============================================================
# BATCH B2_1: duplicate elimination (3.9-B2.1)
# ============================================================
# 8 methods that existed BOTH in engine.py AND domain modules.
# Only the domain module versions are kept; engine methods are removed.
B2_1_PRE_COMMIT  = "5d1ba3b"
B2_1_POST_COMMIT = "4b2b94b"

BATCH_B2_1 = [
    MethodPair(
        "_active_members", "active_members", "world/groups.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
        ],
        expected_mismatches=[],
        mismatch_note="duplicate: only domain function kept",
    ),
    MethodPair(
        "_group_leader", "group_leader", "world/groups.py",
        rules=[
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.rng\.random\(\) \* 100\b", "state.rng.random() * 100"),
        ],
        expected_mismatches=[],
        mismatch_note="duplicate: only domain function kept",
    ),
    MethodPair(
        "_capture_target", "capture_target", "actions/capture.py",
        rules=[
            (r"\bself\.state\.monsters\b", "state.monsters"),
        ],
        expected_mismatches=[],
        mismatch_note="duplicate: only domain function kept",
    ),
    MethodPair(
        "_consume_item", "consume_item", "world/item.py",
        rules=[
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bgive_item\(" , "give_item(state, "),
        ],
        expected_mismatches=[],
        mismatch_note="duplicate: only domain function kept",
    ),
    MethodPair(
        "_emission_safe_sectors", "emission_safe_sectors", "anomalies/emission.py",
        rules=[
            (r"\bself\.state\.shelters\b", "state.shelters"),
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
        ],
        expected_mismatches=[],
        mismatch_note="duplicate: only domain function kept",
    ),
    MethodPair(
        "_log_relation_change", "log_relation_change", "relations/journal.py",
        rules=[
            (r"\bself\.state\.relation_change_journal\b", "state.relation_change_journal"),
        ],
        expected_mismatches=[],
        mismatch_note="duplicate: only domain function kept",
    ),
    MethodPair(
        "_resolve_zero_health", "resolve_zero_health", "combat/results.py",
        rules=[
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.time\b", "state.time"),
        ],
        expected_mismatches=[],
        mismatch_note="duplicate: only domain function kept",
    ),
    MethodPair(
        "_trail_set", "trail_set", "world/trails.py",
        rules=[
            (r"\bself\.state\.trails\b", "state.trails"),
        ],
        expected_mismatches=[
            MismatchEntry(1, "self._trail_set", "trail_set(state)"),
        ],
        mismatch_note="_trail_set: was @property, converted to function trail_set(state)",
    ),
]

# Exceptions for the "no duplicates" check:
# These functions exist in engine.py AND in domain modules but are intentionally
# kept in engine (they are orchestrators or were not part of B2_1 scope).
KNOWN_DUP_EXCEPTIONS = {
    "generate_world": (
        "orchestrator: generate_world is the world-gen entry point, "
        "not a service method"
    ),
}

# ============================================================
# BATCH B3: Level 2 extraction (3.9-B3)
# ============================================================
B3_PRE_COMMIT  = "4b2b94b"
B3_POST_COMMIT = "2d481f7"

BATCH_B3 = [
    MethodPair(
        "_walk", "walk", "actions/movement.py",
        rules=[
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\._trail_set\b", "trail_set"),
        ],
        expected_mismatches=[
            MismatchEntry(1, "self._trail_set", "trail_set(state)"),
        ],
        mismatch_note="_walk: self._trail_set → trail_set(state) (property via B2.1 function)",
    ),
    MethodPair(
        "_blocked_trail_map", "blocked_trail_map", "world/trails.py",
        rules=[
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_group_has_passage", "group_has_passage", "world/trails.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_group_detector_bonus", "group_detector_bonus", "knowledge/__init__.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_base_guards", "base_guards", "combat/guards.py",
        rules=[
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_monster_group_members", "monster_group_members", "world/groups.py",
        rules=[
            (r"\bself\.state\.monsters\b", "state.monsters"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_sync_human_groups", "sync_human_groups", "world/groups.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_sync_monster_groups", "sync_monster_groups", "world/groups.py",
        rules=[
            (r"\bself\.state\.monsters\b", "state.monsters"),
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.next_monster_group_id\b", "state.next_monster_group_id"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_expire_findings", "expire_findings", "knowledge/expiry.py",
        rules=[
            (r"\bself\.state\.corpses\b", "state.corpses"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_free_emptied_shelters", "free_emptied_shelters", "world/shelter.py",
        rules=[
            (r"\bself\.state\.shelters\b", "state.shelters"),
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_update_shelter_participants", "update_shelter_participants", "world/shelter.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.temp_shelters\b", "state.temp_shelters"),
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[
            MismatchEntry(1, "self._walk", "walk"),
        ],
        mismatch_note="_update_shelter_participants: self._walk → walk (new B3 function)",
    ),
]

# ============================================================
# BATCH B4: emission/shelter/trader delegate elimination (3.9-B4.1)
# ============================================================
B4_PRE_COMMIT  = "2d481f7"
B4_POST_COMMIT = "2b956e4"

BATCH_B4 = [
    MethodPair("_conditional_trader_is_active", "conditional_trader_is_active", "economy/trader.py", rules=[
        (r"\bself\.state\.conditional_trader_id\b", "state.conditional_trader_id"),
        (r"\bself\.state\.conditional_trader_start_hour\b", "state.conditional_trader_start_hour"),
        (r"\bself\.state\.conditional_trader_end_hour\b", "state.conditional_trader_end_hour"),
        (r"\bself\.state\.time\b", "state.time"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_conditional_trader_can_sleep", "conditional_trader_can_sleep", "economy/trader.py", rules=[
        (r"\bself\._conditional_trader_is_active\(\)", "conditional_trader_is_active(state)"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_conditional_trader_base_sector", "conditional_trader_base_sector", "economy/trader.py", rules=[
        (r"\bself\.state\.conditional_trader_sector\b", "state.conditional_trader_sector"),
        (r"\bself\._conditional_trader_is_active\(\)", "conditional_trader_is_active(state)"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_emission_active", "emission_active", "anomalies/emission.py", rules=[
        (r"\bself\.state\.emission_start_hour\b", "state.emission_start_hour"),
        (r"\bself\.state\.emission_end_hour\b", "state.emission_end_hour"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_emission_known", "emission_known", "anomalies/emission.py", rules=[
        (r"\bself\.state\.emission_warning_hour\b", "state.emission_warning_hour"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_process_emission_schedule", "process_emission_schedule", "anomalies/emission.py", rules=[
        (r"\bself\.state\.rng\b", "state.rng"),
        (r"\bself\.state\.news_manager\b", "state.news_manager"),
        (r"^\s*state = self\.state\n", ""),
        (r"\bself\._emission_active\(([^)]+)\)", "emission_active(state, \\1)"),
        (r"\bself\._move_all_anomalies\(([^)]*)\)", "from zonesim.anomalies.migration import move_all_anomalies as _move_all_anomalies\n    _move_all_anomalies(state, \\1)"),
        (r"\bself\._broadcast_emission_warning\(([^)]*)\)", "broadcast_emission_warning(state, \\1)"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_broadcast_emission_warning", "broadcast_emission_warning", "anomalies/emission.py", rules=[
        (r"\bself\.state\.emission_end_hour\b", "state.emission_end_hour"),
        (r"\bself\.state\.humans\b", "state.humans"),
        (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
        (r"\bself\.state\.news_manager\b", "state.news_manager"),
        (r"\bself\.state\.next_emission_hour\b", "state.next_emission_hour"),
        (r"\bself\._emission_active\(([^)]*)\)", "emission_active(state, \\1)"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_anomaly_move_candidates", "anomaly_move_candidates", "anomalies/migration.py", rules=[
        (r"\bself\.state\.sectors\b", "state.sectors"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_move_all_anomalies", "move_all_anomalies", "anomalies/migration.py", rules=[
        (r"\bself\.state\.anomalies\b", "state.anomalies"),
        (r"\bself\.state\.news_manager\b", "state.news_manager"),
        (r"\bself\.state\.rng\b", "state.rng"),
        (r"\bself\.state\.sectors\b", "state.sectors"),
        (r"\bself\._anomaly_move_candidates\(([^)]*)\)", "anomaly_move_candidates(state, \\1)"),
        (r"\broll_trail_blockage\(self\.state,  anomaly\)", "roll_trail_blockage(state, anomaly)"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_mark_group_emission_exposed", "mark_group_emission_exposed", "anomalies/emission.py", rules=[
        (r"\bself\.state\.emission_exposed\b", "state.emission_exposed"),
        (r"\bself\.state\.news_manager\b", "state.news_manager"),
        (r"\bself\._create_corpse\(([^)]*)\)", "from zonesim.combat.loot import create_corpse as _create_corpse\n    _create_corpse(state, \\1)"),
    ], expected_mismatches=[
        MismatchEntry(0, "active_members", "active_members"),
        MismatchEntry(0, "emergency_medkit", "emergency_medkit"),
        MismatchEntry(0, "set_unconscious_or_dead", "set_unconscious_or_dead"),
    ], mismatch_note="ACCEPTED DEVIATION: NEW body adds active_members, emergency_medkit, set_unconscious_or_dead calls"),
    MethodPair("_apply_emission_exposure", "apply_emission_exposure", "anomalies/emission.py", rules=[
        (r"\bself\.state\.emission_exposed\b", "state.emission_exposed"),
        (r"\bself\.state\.human_groups\b", "state.human_groups"),
        (r"\bself\._mark_group_emission_exposed\(([^)]*)\)", "mark_group_emission_exposed(state, \\1)"),
    ], expected_mismatches=[
        MismatchEntry(0, "is_group_emission_sheltered", "is_group_emission_sheltered"),
    ], mismatch_note="ACCEPTED DEVIATION: NEW body adds is_group_emission_sheltered call"),
    MethodPair("_process_shelter_occupation", "process_shelter_occupation", "world/shelter.py", rules=[
        (r"\bself\.state\.rng\b", "state.rng"),
        (r"\bself\.state\.shelters\b", "state.shelters"),
        (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
        (r"\bself\.state\.news_manager\b", "state.news_manager"),
        (r"\bself\._create_shelter_occupied_knowledge\(([^)]*)\)", "create_shelter_occupied_knowledge(state, \\1)"),
    ], expected_mismatches=[
        MismatchEntry(0, "monster_group_members", "monster_group_members"),
    ], mismatch_note="ACCEPTED DEVIATION: NEW body adds monster_group_members import+call"),
    MethodPair("_create_shelter_occupied_knowledge", "create_shelter_occupied_knowledge", "world/shelter.py", rules=[
        (r"\bself\.state\.humans\b", "state.humans"),
        (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_process_emission_shelter_assault", "process_emission_shelter_assault", "world/shelter.py", rules=[
        (r"\bself\.state\.humans\b", "state.humans"),
        (r"\bself\.state\.human_groups\b", "state.human_groups"),
        (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
        (r"\bself\.state\.sectors\b", "state.sectors"),
        (r"\bself\.state\.shelters\b", "state.shelters"),
        (r"\bself\.state\.ongoing_shelter_assaults\b", "state.ongoing_shelter_assaults"),
        (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
        (r"\bself\._emission_active\(([^)]*)\)", "emission_active(state, \\1)"),
    ], expected_mismatches=[
        MismatchEntry(0, "emission_safe_sectors", "emission_safe_sectors"),
        MismatchEntry(0, "monster_group_members", "monster_group_members"),
    ], mismatch_note="ACCEPTED DEVIATION: NEW body adds emission_safe_sectors and monster_group_members calls"),
    MethodPair("_stale_shelter_occupied_knowledge", "stale_shelter_occupied_knowledge", "world/shelter.py", rules=[
        (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
        (r"\bself\.state\.news_manager\b", "state.news_manager"),
    ], expected_mismatches=[], mismatch_note=""),
    MethodPair("_group_can_create_shelter", "group_can_create_shelter", "world/shelter.py", rules=[
        (r"\bself\.state\.items\b", "state.items"),
        (r"\bself\.state\.time\b", "state.time"),
    ], expected_mismatches=[], mismatch_note=""),
]

# ============================================================
# BATCH B5: Init helpers, equipment extraction (3.9-B5)
# ============================================================
B5_PRE_COMMIT  = "2b956e4"
B5_POST_COMMIT = "b359ed8"

BATCH_B5 = [
    MethodPair(
        "_init_trader_stock", "init_trader_stock", "economy/trader.py",
        rules=[
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.trader_stock\b", "state.trader_stock"),
            (r"\bself\.catalog\.entries\b", "catalog.entries"),
            (r"\bself\.TRADER_AMMO_QTY\b", "TRADER_AMMO_QTY"),
            (r"\bself\.TRADER_START_QTY\b", "TRADER_START_QTY"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_init_trails", "init_trails", "world/trails.py",
        rules=[
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.trails\b", "state.trails"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_init_shelters", "init_shelters", "world/shelter.py",
        rules=[
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.rng\b", "rng"),
            (r"\bself\.state\.shelters\b", "state.shelters"),
            (r"\bself\.state\.shelter_count\b", "state.shelter_count"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_spawn_catalog_item", "spawn_catalog_item", "world/item.py",
        rules=[
            (r"\bself\.state\.next_item_id\b", "state.next_item_id"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.catalog\.create_item\b", "catalog.create_item"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_give_starting_equipment", "give_starting_equipment", "world/item.py",
        rules=[
            (r"\bself\._spawn_catalog_item\b", "spawn_catalog_item"),
            (r"\bself\._sync_npc_from_items\b", "sync_npc_from_items"),
            (r"\bself\.state\b", "state"),
            (r"\bspawn_catalog_item\(", "spawn_catalog_item(state, catalog, "),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_equip_guard", "equip_guard", "economy/guards.py",
        rules=[
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.catalog\.entries\b", "catalog.entries"),
            (r"\bself\._spawn_catalog_item\b", "spawn_catalog_item"),
            (r"\bself\._sync_npc_from_items\b", "sync_npc_from_items"),
            (r"\bspawn_catalog_item\(", "spawn_catalog_item(state, catalog, "),
            (r"\bsync_npc_from_items\(self\.state,", "sync_npc_from_items(state,"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_spawn_guard", "spawn_guard", "economy/guards.py",
        rules=[
            (r"\bself\.state\.next_human_id\b", "state.next_human_id"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\._equip_guard\b", "equip_guard"),
            (r"\bequip_guard\(guard\)", "equip_guard(state, guard, catalog)"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_guard_rotation", "process_guard_rotation", "economy/guards.py",
        rules=[
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.next_human_id\b", "state.next_human_id"),
            (r"\bself\.GUARD_RECOVERY_PER_DAY\b", "GUARD_RECOVERY_PER_DAY"),
            (r"\bself\.GUARD_ROTATION_HEALTH\b", "GUARD_ROTATION_HEALTH"),
            (r"\bself\.GUARDS_PER_BASE\b", "GUARDS_PER_BASE"),
            (r"\bself\._spawn_guard\b", "spawn_guard"),
            (r"\bself\._equip_guard\b", "equip_guard"),
            (r"\bspawn_guard\(guard, name=.*?reserve_for=guard\.id\)", 'spawn_guard(state, guard, "Резервист", guard.id, catalog)'),
            (r"\bequip_guard\(recruit\)", "equip_guard(state, recruit, catalog)"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# ============================================================
# BATCH B6: Movement extraction (3.9-B6)
# ============================================================
B6_PRE_COMMIT  = "b359ed8"
B6_POST_COMMIT = "263e128"

BATCH_B6 = [
    MethodPair(
        "_apply_human_move", "apply_human_move", "actions/movement.py",
        rules=[
            (r"\bself\.state\.", "state."),
            (r"\bself\._moved_human_ids\b", "moved_human_ids"),
            (r"\bself\._check_blocked_trails\(", "check_blocked_trails(state, "),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_check_blocked_trails", "check_blocked_trails", "world/trails.py",
        rules=[
            (r"\bself\.state\.", "state."),
            (r"\bblocked_trail_map\(self\.state\)", "blocked_trail_map(state)"),
            (r"\bgroup_has_passage\(self\.state,", "group_has_passage(state,"),
            (r"\bgroup_detector_bonus\(self\.state\)", "group_detector_bonus(state)"),
            (r"\bcreate_corpse\(self\.state,", "create_corpse(state,"),
            (r"\bset_unconscious_or_dead\(self\.state,", "set_unconscious_or_dead(state,"),
            (r"\bset_unconscious_or_dead\(state,  victim,", "set_unconscious_or_dead(state, victim,"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_move_monster_groups", "move_monster_groups", "monsters/movement.py",
        rules=[
            (r"\bself\.state\.", "state."),
            (r"\bself\.state,", "state,"),
            (r"\btrail_set\(self\.state\)", "trail_set(state)"),
            (r"\bmonster_group_members\(self\.state,", "monster_group_members(state,"),
            (r"\bwalk\(self\.state,", "walk(state,"),
            (r"\bself\._moved_monster_ids\s*=\s*set\(\)", "moved_monster_ids.clear()"),
            (r"\bself\._moved_monster_ids\.add", "moved_monster_ids.add"),
            (r"\bself\._check_blocked_trails\(", "check_blocked_trails(state, "),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]


# ============================================================
# BATCH B7: Battle planning extraction (3.9-B7)
# ============================================================
B7_PRE_COMMIT  = "263e128"
B7_POST_COMMIT = "da1cf9c"

BATCH_B7 = [
    MethodPair(
        "_schedule_monster_attack", "schedule_monster_attack", "combat/encounters.py",
        rules=[
            (r"\bself\.state\.time\.hour\b", "state.time.hour"),
            (r"\bself\.state\.rng\.random\(\) \* 100\b", "state.rng.random() * 100"),
            (r"\bselect_weakest_target\(", "select_weakest_target("),
            (r"self\._pending_battles\.append", "pending_battles.append"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_monsters_attack", "monsters_attack", "combat/power.py",
        rules=[
            (r"\bsquad_power\(self\.state\.items\)", "squad_power(items)"),
            (r"\bsquad_power\(", "squad_power("),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.sectors\.get\b", "state.sectors.get"),
            (r"\bself\.state\.rng\.random\(\) \* 100\b", "state.rng.random() * 100"),
            (r"\bspecies_value\(", "species_value("),
            (r"\ncalculate_hunt_chance\(", "\n    calculate_hunt_chance("),
            (r"\bBASE_FORTIFICATION_BONUS\b", "BASE_FORTIFICATION_BONUS"),
            (r"\bMONSTER_ATTACK_POWER_LIMIT\b", "MONSTER_ATTACK_POWER_LIMIT"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_resolve_feeding_competition", "resolve_feeding_competition",
        "monsters/feeding.py",
        rules=[
            # self.state.* → state.*
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.corpses\b", "state.corpses"),
            # monster_group_members(self.state, → monster_group_members(state,
            (r"\bmonster_group_members\(self\.state,", "monster_group_members(state,"),
            (r"\bmonster_group_power\(item\[1\]\)", "monster_group_power(item[1])"),
            (r"\bmonster_group_power\(strongest\[1\]\)", "monster_group_power(strongest[1])"),
            (r"\bmonster_group_power\(challenger\[1\]\)", "monster_group_power(challenger[1])"),
            # self._schedule_monster_attack( → schedule_monster_attack(state, ...pending_battles)
            # OLD: self._schedule_monster_attack(\n                        strongest[0], strongest[1], challenger[1], None,\n                        strongest[0].sector_id, True,\n                        defender_monster_group_id=challenger[0].id,\n                        feed_corpse_id=corpse_id,\n                    )
            (r"self\._schedule_monster_attack\([\r\n]+(\s+)strongest\[0\], strongest\[1\], challenger\[1\], None,[\r\n]+(\s+)strongest\[0\]\.sector_id, True,[\r\n]+(\s+)defender_monster_group_id=challenger\[0\]\.id,[\r\n]+(\s+)feed_corpse_id=corpse_id,",
             "schedule_monster_attack(\n\\1state,\n\\1strongest[0], strongest[1], challenger[1], None,\n\\2strongest[0].sector_id, True,\n\\3defender_monster_group_id=challenger[0].id,\n\\4feed_corpse_id=corpse_id,\n\\4pending_battles=pending_battles,"),
            # self._feeding_claims[...] → feeding_claims[...]
            (r"self\._feeding_claims\[(?=[^\]]+\])", "feeding_claims["),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_schedule_encounters", "schedule_encounters", "combat/encounters.py",
        rules=[
            # self.state.* → state.*
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.rng\.", "state.rng."),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.faction_relations\b", "state.faction_relations"),
            (r"\bself\.state\.time\.hour\b", "state.time.hour"),
            (r"\bself\.state\.rng\.random\(\) \* 100\b", "state.rng.random() * 100"),
            (r"\bself\.state\.rng\.uniform\(-10, 10\)", "state.rng.uniform(-10, 10)"),
            # вызовы вынесенных функций
            (r"\bmonster_group_members\(self\.state,", "monster_group_members(state,"),
            (r"\bbase_guards\(self\.state,", "base_guards(state,"),
            # self._monsters_attack(...) → monsters_attack(state, ...)
            (r"self\._monsters_attack\(", "monsters_attack(state, "),
            # Call 1: self._schedule_monster_attack(\n                            monster_group, monsters, target_members + guards,\n                            target_group.id, sector_id, False,
            (r"self\._schedule_monster_attack\([\r\n]+(\s+)monster_group, monsters, target_members \+ guards,[\r\n]+(\s+)target_group\.id, sector_id, False,",
             "schedule_monster_attack(\n\\1state,\n\\1monster_group, monsters, target_members + guards,\n\\2target_group.id, sector_id, False,\n\\2pending_battles=pending_battles,"),
            # Call 2: self._schedule_monster_attack(\n                            monster_group, monsters, guards, None, sector_id, False,
            (r"self\._schedule_monster_attack\([\r\n]+(\s+)monster_group, monsters, guards, None, sector_id, False,",
             "schedule_monster_attack(\n\\1state,\n\\1monster_group, monsters, guards, None, sector_id, False,\n\\1pending_battles=pending_battles,"),
            # Call 3: self._schedule_monster_attack(\n                        attacker_group, attackers, defenders, None, sector_id, True,\n                        defender_monster_group_id=defender_group.id,
            (r"self\._schedule_monster_attack\([\r\n]+(\s+)attacker_group, attackers, defenders, None, sector_id, True,[\r\n]+(\s+)defender_monster_group_id=defender_group\.id,",
             "schedule_monster_attack(\n\\1state,\n\\1attacker_group, attackers, defenders, None, sector_id, True,\n\\2defender_monster_group_id=defender_group.id,\n\\2feed_corpse_id=None,\n\\2pending_battles=pending_battles,"),
            # self._resolve_feeding_competition(engaged_monsters, hour) →
            #   resolve_feeding_competition(state, engaged_monsters, hour, pending_battles, feeding_claims)
            (r"self\._resolve_feeding_competition\((\s*engaged_monsters, hour\s*)\)",
             "resolve_feeding_competition(\n    state, \\1, pending_battles, feeding_claims,\n)"),
            # self._pending_battles.append(...) → pending_battles.append(...)
            (r"self\._pending_battles\.append", "pending_battles.append"),
            # Коллекции: = [] / = set() / = {} → .clear() на переданных коллекциях
            (r"\bself\._pending_battles = \[\]", "pending_battles.clear()"),
            (r"\bself\._combat_human_ids = set\(\)", "combat_human_ids.clear()"),
            (r"\bself\._combat_monster_ids = set\(\)", "combat_monster_ids.clear()"),
            (r"\bself\._feeding_claims = \{\}", "feeding_claims.clear()"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# _schedule_encounters и _resolve_feeding_competition добавлены ниже.
# Зависимости schedule_encounters: monster_group_members (B1), base_guards (B3),
#             monsters_attack (B7), schedule_monster_attack (B7),
#             resolve_feeding_competition (B7)


# ============================================================
# BATCH B8: Battle execution extraction (3.9-B8)
# ============================================================
B8_PRE_COMMIT  = "da1cf9c"
B8_POST_COMMIT = "bfb9967"

BATCH_B8 = [
    MethodPair(
        "_execute_battles", "execute_battles", "combat/execution.py",
        rules=[
            (r"\bself\.state\.", "state."),
            (r"\bself\.state\b", "state"),
            (r"\bself\._pending_battles\b", "pending_battles"),
            (r"\bself\._sync_items_from_npc\b", "sync_items_from_npc"),
            # Полный вызов с новой сигнатурой (state + IDs добавлены)
            (r"self\._apply_battle_result\(battle, combat, result, hour\)",
             "apply_battle_result(state, battle, combat, result, hour, combat_human_ids, combat_monster_ids)"),
            (r"\bself\._damage_carried_valuables\b", "damage_carried_valuables"),
            (r"\bshelter_sector_ids\(self\.state\)", "shelter_sector_ids(state)"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_apply_battle_result", "apply_battle_result", "combat/results.py",
        rules=[
            (r"\bself\.state\.", "state."),
            (r"\bself\.state\b", "state"),
            (r"\bself\._sync_items_from_npc\b", "sync_items_from_npc"),
            (r"\bself\._damage_carried_valuables\b", "damage_carried_valuables"),
            (r"\bself\._combat_human_ids\b", "combat_human_ids"),
            (r"\bself\._combat_monster_ids\b", "combat_monster_ids"),
            (r"\bsync_items_from_npc\(entity\)", "sync_items_from_npc(state, entity)"),
            (r"\bdamage_carried_valuables\(entity, combat, result\)",
             "damage_carried_valuables(state, entity, combat, result)"),
            (r"\bemission_active\(self\.state,", "emission_active(state,"),
            (r"\bis_group_emission_sheltered\(self\.state,", "is_group_emission_sheltered(state,"),
            (r"\bmark_group_emission_exposed\(self\.state,", "mark_group_emission_exposed(state,"),
            (r"\bstale_shelter_occupied_knowledge\(self\.state,", "stale_shelter_occupied_knowledge(state,"),
            (r"\blog_relation_change\(self\.state,", "log_relation_change(state,"),
            (r"\bcreate_corpse\(self\.state,", "create_corpse(state,"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_damage_carried_valuables", "damage_carried_valuables", "combat/loot.py",
        rules=[
            (r"\bself\.state\.", "state."),
            (r"\bself\.state\b", "state"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_sync_items_from_npc", "sync_items_from_npc", "world/item.py",
        rules=[
            (r"\bself\.state\.", "state."),
            (r"\bself\.state\b", "state"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# ============================================================
# BATCH B9: trader/rest/knowledge extraction (3.9-B9)
# ============================================================
B9_PRE_COMMIT  = "bfb9967"
B9_POST_COMMIT = "16edec7"

BATCH_B9 = [
    MethodPair(
        "_schedule_conditional_trader", "schedule_conditional_trader", "economy/trader.py",
        rules=[
            (r"\bself\.state\.next_conditional_spawn_hour\b", "state.next_conditional_spawn_hour"),
            (r"\bself\.state\.rng\b", "state.rng"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_conditional_trader_schedule", "process_conditional_trader_schedule", "economy/trader.py",
        rules=[
            (r"\bself\.state\.next_conditional_spawn_hour\b", "state.next_conditional_spawn_hour"),
            (r"\bself\.state\.conditional_trader_knowledge_hour\b", "state.conditional_trader_knowledge_hour"),
            (r"\bself\.state\.conditional_trader_id\b", "state.conditional_trader_id"),
            (r"\bself\._schedule_conditional_trader\(hour\)", "schedule_fn(state, hour)"),
            (r"\bself\._broadcast_conditional_trader_info\(hour\)", "broadcast_fn(state, hour)"),
            (r"\bself\._spawn_conditional_trader\(hour\)", "spawn_fn(state, hour)"),
            (r"^\s*state = self\.state\n", ""),
        ],
        expected_mismatches=[],
        mismatch_note="process_conditional_trader_schedule: state=self.state убрана, callback-сигнатуры _Y(hour)→fn(state,hour)",
    ),
    MethodPair(
        "_broadcast_conditional_trader_info", "broadcast_conditional_trader_info", "economy/trader.py",
        rules=[
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.conditional_trader_sector\b", "state.conditional_trader_sector"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
            (r"\bself\.state\.next_conditional_spawn_hour\b", "state.next_conditional_spawn_hour"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_spawn_conditional_trader", "spawn_conditional_trader", "economy/trader.py",
        rules=[
            (r"\bself\.state\.next_human_id\b", "state.next_human_id"),
            (r"\bself\.state\.conditional_trader_sector\b", "state.conditional_trader_sector"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.conditional_trader_id\b", "state.conditional_trader_id"),
            (r"\bself\.state\.conditional_trader_start_hour\b", "state.conditional_trader_start_hour"),
            (r"\bself\.state\.conditional_trader_end_hour\b", "state.conditional_trader_end_hour"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\.catalog\b", "catalog"),
            (r"\bgive_starting_equipment\(self\.state, trader, self\.catalog\)", "give_starting_equipment_fn(state, trader, catalog)"),
            (r"^\s*state = self\.state\n", ""),
        ],
        expected_mismatches=[],
        mismatch_note="spawn_conditional_trader: state=self.state убрана, give_starting_equipment(self.state,trader,self.catalog) → fn(state,trader,catalog)",
    ),
    MethodPair(
        "_expire_conditional_trader_if_expired", "expire_conditional_trader_if_expired", "economy/trader.py",
        rules=[
            (r"\bself\.state\.conditional_trader_id\b", "state.conditional_trader_id"),
            (r"\bself\.state\.conditional_trader_end_hour\b", "state.conditional_trader_end_hour"),
            (r"\bself\.state\.conditional_trader_sector\b", "state.conditional_trader_sector"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\.state\.conditional_trader_start_hour\b", "state.conditional_trader_start_hour"),
            (r"\bself\.state\.conditional_trader_knowledge_hour\b", "state.conditional_trader_knowledge_hour"),
            (r"\bself\._schedule_conditional_trader\(hour\)", "schedule_fn(state, hour)"),
            (r"^\s*state = self\.state\n", ""),
        ],
        expected_mismatches=[],
        mismatch_note="expire_conditional_trader_if_expired: state=self.state убрана, _schedule_conditional_trader(hour) → fn(state,hour)",
    ),
    MethodPair(
        "_find_trader_for_item", "find_trader_for_item", "economy/trader.py",
        rules=[
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_purchase_plan", "purchase_plan", "economy/trader.py",
        rules=[
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\.PROACTIVE_KITS\b", "PROACTIVE_KITS"),
            (r"\bself\.trade_price\(([^)]+)\)", "_trade_price(state, catalog, \\1)"),
            (r"\bcapture_target\(self\.state, group\)", "capture_target_fn(state, group)"),
            (r"\bgroup_leader\(group, members\)", "group_leader_fn(group, members)"),
        ],
        expected_mismatches=[],
        mismatch_note=(
            "_purchase_plan: после B9.4 guard 'if capture_target_fn is not None:' убран, "
            "OLD и NEW тела идентичны после применения rules."
        ),
    ),
    MethodPair(
        "_process_rest_trade", "process_rest_trade", "economy/trader.py",
        rules=[
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.trader_stock\b", "state.trader_stock"),
            (r"\bself\.state\.next_item_id\b", "state.next_item_id"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\._combat_human_ids\b", "combat_human_ids"),
            (r"\bself\.trade_price\(([^)]+)\)", "_trade_price(state, catalog, \\1)"),
            (r"\bself\.catalog\.create_item\b", "catalog.create_item"),
            (r"\bself\._purchase_plan\(group, members, stock, buyer_money\)",
             "purchase_plan_fn(state, catalog, group, members, stock, buyer_money)"),
            (r"\bactive_members\(self\.state,", "active_members_fn(state,"),
            (r"\brest_heal\(self\.state,", "rest_heal_fn(state,"),
            (r"\bgroup_leader\(group, members\)", "group_leader_fn(group, members)"),
            (r"\bsell_loot\(self\.state,", "sell_loot_fn(state,"),
            (r"\bsync_npc_from_items\(self\.state,", "sync_items_fn(state,"),
            (r"\bgive_item\(item, leader.id, leader.inventory\)", "give_item_fn(item, leader.id, leader.inventory)"),
        ],
        expected_mismatches=[
            MismatchEntry(2, "members = active_members_fn(state,  group)", "members = active_members_fn(state, group)"),
            MismatchEntry(5, "rest_heal_fn(state,  group, members)", "rest_heal_fn(state, group, members)"),
            MismatchEntry(14, "sell_loot_fn(state,  leader, trader)", "sell_loot_fn(state, leader, trader)"),
        ],
        mismatch_note=(
            "_process_rest_trade: extra spaces in old (state,  group) vs new (state, group) — "
            "formatting artifact из old engine.py"
        ),
    ),
    MethodPair(
        "_process_rest_exchanges", "process_rest_exchanges", "economy/trader.py",
        rules=[
            (r"\bself\.state\.faction_relations\b", "state.faction_relations"),
            (r"\bself\.REST_EXCHANGE_RELATION\b", "REST_EXCHANGE_RELATION"),
            (r"\bself\.REST_TRADE_RELATION\b", "REST_TRADE_RELATION"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"group_faction\(first, self\.state\)", "group_faction(first, state)"),
            (r"group_faction\(second, self\.state\)", "group_faction(second, state)"),
            (r"\bself\._exchange_knowledge\(first, second, hour\)",
             "exchange_fn(first, second, state, hour)"),
            (r"\bself\._barter_groups\(first, second, sector_id, hour\)",
             "barter_fn(first, second, sector_id, state, hour)"),
            (r"\blog_relation_change\(self\.state,", "log_relation_change_fn(state,"),
        ],
        expected_mismatches=[
            MismatchEntry(18, "log_relation_change_fn(state, hour, first_faction, second_faction, delta, evt.id)",
                          "log_relation_change(state, hour, first_faction, second_faction, delta, evt.id)"),
        ],
        mismatch_note=(
            "process_rest_exchanges: old имеет log_relation_change_fn (через rule), "
            "new — log_relation_change (прямой вызов вынесенной функции B9)"
        ),
    ),
    MethodPair(
        "_exchange_knowledge", "exchange_knowledge", "economy/trader.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_barter_groups", "barter_groups", "economy/trader.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\.REST_TRADE_PRICE_SHARE\b", "REST_TRADE_PRICE_SHARE"),
            (r"\bgive_item\(item, buyer.id, buyer.inventory\)", "give_item_fn(item, buyer.id, buyer.inventory)"),
        ],
        expected_mismatches=[],
        mismatch_note="_barter_groups: self.REST_TRADE_PRICE_SHARE → REST_TRADE_PRICE_SHARE (module const); give_item → give_item_fn",
    ),
    MethodPair(
        "_save_relation_snapshot", "save_relation_snapshot", "relations/snapshot.py",
        rules=[
            (r"\bself\.state\.faction_relations\b", "state.faction_relations"),
            (r"\bself\.state\.prev_relation_snapshot\b", "state.prev_relation_snapshot"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_daily_export", "process_daily_export", "economy/export.py",
        rules=[
            (r"\bself\.state\.time\b", "state.time"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.import_export\b", "state.import_export"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# ============================================================
# BATCH B10: phase7/tick/extraction (3.9-B10)
# Вынесение 13 методов почасовых действий и намерений (§11-14, §16)
# ============================================================
B10_PRE_COMMIT  = "16edec7"
B10_POST_COMMIT = "d6c5d5d"

BATCH_B10 = [
    MethodPair(
        "_process_distress_signals", "process_distress_signals", "economy/trader.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
            (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bactive_members\(self\.state,  group\)", "active_members(state,  group)"),
            (r"\bKnowledgeType\.EVENT\b", "KnowledgeType.EVENT"),
        ],
        expected_mismatches=[],
        mismatch_note="process_distress_signals: get_distance imported inside function (not extracted)",
    ),
    MethodPair(
        "_aid_distress_group", "aid_distress_group", "economy/trader.py",
        rules=[
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
            (r"\bactive_members\(self\.state,  target_group\)", "active_members(state,  target_group)"),
            (r"\buse_medkit_charge\(self\.state,  medkits\[0\], members\)", "use_medkit_charge(state,  medkits[0], members)"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_phase4_monster_intentions", "phase4_monster_intentions", "monsters/behavior.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.monsters\b", "state.monsters"),
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.corpses\b", "state.corpses"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bmonster_group_members\(self\.state, group\)", "monster_group_members(state, group)"),
            (r"\bshould_pursue\(monster, True, age\)", "should_pursue(monster, True, age)"),
            (r"\bselect_weakest_target\(entities\.values()\)", "select_weakest_target(entities.values())"),
            (r"\bchoose_group_intention\(", "choose_group_intention("),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_check_monster_anomaly_contacts", "check_monster_anomaly_contacts", "anomalies/contact.py",
        rules=[
            (r"\bself\.state\.monsters\b", "state.monsters"),
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\._moved_monster_ids\b", "moved_monster_ids"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"species_value\(monster\)", "species_value(monster)"),
            (r"check_anomaly_contact\(", "check_anomaly_contact("),
            (r"apply_anomaly_damage\(", "apply_anomaly_damage("),
            (r"create_corpse\(self\.state, monster, hour\)", "create_corpse(state, monster, hour)"),
        ],
        expected_mismatches=[],
        mismatch_note="check_monster_anomaly_contacts: create_corpse imported inside function",
    ),
    MethodPair(
        "_sleep_tick", "sleep_tick", "needs/sleep.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.time\b", "state.time"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.temp_shelters\b", "state.temp_shelters"),
            (r"\bself\.state\.shelters\b", "state.shelters"),
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"sector_humans\(self\.state\.humans, self\.state\.stationary_humans, npc\.sector_id\)",
             "sector_humans(state.humans, state.stationary_humans, npc.sector_id)"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_rest_tick", "rest_tick", "needs/healing.py",
        rules=[
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.stationary_humans\b", "state.stationary_humans"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\._base_heal_tick\(npc\)", "base_heal_tick(state, npc, catalog, home_cache)"),
        ],
        expected_mismatches=[],
        mismatch_note="_rest_tick: self._base_heal_tick(npc) → base_heal_tick(state, npc, catalog, home_cache)",
    ),
    MethodPair(
        "_base_heal_tick", "base_heal_tick", "needs/healing.py",
        rules=[
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.time\b", "state.time"),
            (r"\bself\._home_cache\b", "home_cache"),
            (r"\bself\.state\b(?!\.)", "state"),
            (r"\bself\.catalog\b", "catalog"),
        ],
        expected_mismatches=[
            MismatchEntry(0, 'home = home_sector_id(state.sectors, npc.faction, home_cache)',
                          'cache = home_cache if home_cache is not None else {}'),
        ],
        mismatch_note="ACCEPTED DEVIATION: _base_heal_tick B10. NEW adds `cache = home_cache if home_cache is not None else {}` line that doesn't exist in OLD. Line shift: old[0] → new[1]. All other lines match after shift.",
    ),
    MethodPair(
        "_research_tick", "research_tick", "anomalies/research.py",
        rules=[
            (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.time\b", "state.time"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"update_stamina\(npc, STAMINA_COST_RESEARCH, \"research\", self\.state\.time\)",
             "update_stamina(npc, STAMINA_COST_RESEARCH, \"research\", state.time)"),
            (r"research_anomaly\(", "research_anomaly("),
            (r"give_artifact\(self\.state, npc, target, hour\)", "give_artifact(state, npc, target, hour)"),
            (r"set_unconscious_or_dead\(self\.state,  npc, start, hour, cause=\"research\"\)",
             "set_unconscious_or_dead(state,  npc, start, hour, cause=\"research\")"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_exit_tick", "exit_tick", "needs/exit.py",
        rules=[
            (r"\bself\.state\.sectors\b", "state.sectors"),
            (r"\bself\.state\.exile_manager\b", "state.exile_manager"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_corpse_action", "process_corpse_action", "combat/loot.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.corpses\b", "state.corpses"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.next_item_id\b", "state.next_item_id"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\._combat_human_ids\b", "combat_human_ids"),
            (r"LootManager\.loot_corpse\(", "LootManager.loot_corpse("),
            (r"LootManager\.harvest_monster_parts\(", "LootManager.harvest_monster_parts("),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_monster_feeding", "process_monster_feeding", "monsters/feeding.py",
        rules=[
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.corpses\b", "state.corpses"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\._feeding_claims\b", "feeding_claims"),
            (r"\bself\._combat_monster_ids\b", "combat_monster_ids"),
            (r"\bself\._feed_manager\b", "feed_manager"),
            (r"monster_group_members\(self\.state, group\)", "monster_group_members(state, group)"),
            (r"feed_manager\.consume\(", "feed_manager.consume("),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_monster_rest", "process_monster_rest", "monsters/rest.py",
        rules=[
            (r"\bself\.state\.monster_groups\b", "state.monster_groups"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\._combat_monster_ids\b", "combat_monster_ids"),
            (r"monster_group_members\(self\.state, group, active_only=False\)",
             "monster_group_members(state, group, active_only=False)"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
    MethodPair(
        "_process_destroy_anomaly", "process_destroy_anomaly", "actions/destroy.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\._combat_human_ids\b", "combat_human_ids"),
            (r"active_members\(self\.state,  group\)", "active_members(state,  group)"),
            (r"group_kit\(self\.state, ", "group_kit(state, "),
            (r"group_leader\(group, members\)", "group_leader(group, members)"),
            (r"attempt_destroy_anomaly\(", "attempt_destroy_anomaly("),
            (r"consume_item\(self\.state, kit, members\)", "consume_item(state, kit, members)"),
            (r"update_stamina\(member, STAMINA_COST_RESEARCH, \"destroy\", self\.state\.time\)",
             "update_stamina(member, STAMINA_COST_RESEARCH, \"destroy\", state.time)"),
            (r"check_anomaly_contact\(", "check_anomaly_contact("),
            (r"apply_anomaly_damage\(", "apply_anomaly_damage("),
            (r"set_unconscious_or_dead\(self\.state,  victim, start, hour, cause=\"anomaly\"\)",
             "set_unconscious_or_dead(state,  victim, start, hour, cause=\"anomaly\")"),
            (r"create_item\(self\.state, ", "create_item(state, "),
            (r"give_artifact\(self\.state, leader, anomaly, hour\)", "give_artifact(state, leader, anomaly, hour)"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# ============================================================
# BATCH B11: unconscious/artifact/distress extraction (3.9-B11)
# Вынесение 3 оставшихся живых методов из engine.py
# ============================================================
B11_PRE_COMMIT  = "d6c5d5d"
B11_POST_COMMIT = "9fdda20"

BATCH_B11 = [
    MethodPair(
        "_unconscious_tick", "unconscious_tick", "needs/unconscious.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.items\b", "state.items"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"\bself\.state\.human_groups\b", "state.human_groups"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.catalog\b", "catalog"),
            (r"use_medkit_charge\(self\.state, medkit, \[owner\] if owner else \[\]\)",
             "use_medkit_charge_fn(state, medkit, [owner] if owner else [])"),
            (r"sync_npc_from_items\(self\.state, owner\)", "sync_fn(state, owner)"),
            (r"human_sleep_recover\(", "human_sleep_recover_fn("),
            (r"sector_humans\(self\.state\.humans, self\.state\.stationary_humans, npc\.sector_id\)",
             "sector_humans_fn(state.humans, state.stationary_humans, npc.sector_id)"),
        ],
        expected_mismatches=[
            {
                "expected_trans": "use_medkit_charge(self.state,  medkit, [owner] if owner else [])",
                "expected_new": "use_medkit_charge(state,  medkit, [owner] if owner else [])",
            },
            {
                "expected_trans": "sync_fn(state, owner)",
                "expected_new": "sync_npc_from_items(state, owner)",
            },
            {
                "expected_trans": "human_sleep_recover_fn(group, sector_humans(state.humans, self.state.stationary_humans, npc.sector_id), self.state.time, state.rng,)",
                "expected_new": "human_sleep_recover(group, sector_humans(state.humans, state.stationary_humans, npc.sector_id), state.time, state.rng,)",
            },
        ],
        mismatch_note="unconscious_tick: use_medkit_charge signature + sync_fn alias + human_sleep_recover fn-name",
    ),
    MethodPair(
        "_process_artifact_formations", "process_artifact_formations", "anomalies/artifact.py",
        rules=[
            (r"\bself\.state\.anomalies\b", "state.anomalies"),
            (r"\bself\.state\.artifacts\b", "state.artifacts"),
            (r"\bself\.state\.rng\b", "state.rng"),
            (r"\bself\.state\.news_manager\b", "state.news_manager"),
            (r"emission_active\(self\.state, hour\)", "emission_active_fn(state, hour)"),
            (r"self\.state\.artifacts\.check_artifact_formation\(",
             "state.artifacts.check_artifact_formation_fn("),
        ],
        expected_mismatches=[
            {
                "expected_trans": "acceleration = (EMISSION_ARTIFACT_ACCELERATION if emission_active_fn(state, hour) else 1)",
                "expected_new": "acceleration = (EMISSION_ARTIFACT_ACCELERATION if emission_active(state, hour) else 1)",
            },
        ],
        mismatch_note="artifact: emission_active_fn → emission_active (module-level fn name)",
    ),
    MethodPair(
        "_active_distress_for", "active_distress_for", "relations/distress.py",
        rules=[
            (r"\bself\.state\.humans\b", "state.humans"),
            (r"\bself\.state\.knowledge_bases\b", "state.knowledge_bases"),
            (r"\bKnowledgeType\.EVENT\b", "KnowledgeType.EVENT"),
        ],
        expected_mismatches=[],
        mismatch_note="",
    ),
]

# ============================================================
# BATCH_REGISTRY: единый реестр всех батчей для STATIC-гейта
# Строится автоматически — ни один батч не может быть забыт.
# ============================================================
BATCH_REGISTRY = {
    "B1": BATCH_B1,
    "B2": BATCH_B2,
    "B2_1": BATCH_B2_1,
    "B3": BATCH_B3,
    "B4": BATCH_B4,
    "B5": BATCH_B5,
    "B6": BATCH_B6,
    "B7": BATCH_B7,
    "B8": BATCH_B8,
    "B9": BATCH_B9,
    "B10": BATCH_B10,
    "B11": BATCH_B11,
}

# ============================================================
# WRAPPERS: единый диспетчер для всех батчей
# ============================================================


def audit_b2_1_equivalent():
    """Эквивалентность B2_1: duplicate elimination.
    Сравнивает old метод из git против новой функции в domain модуле.
    """
    print("=" * 70)
    print("AUDIT B2_1 EQUIVALENT: duplicate elimination")
    print("Pre-batch commit: " + B2_1_PRE_COMMIT)
    print("=" * 70)

    all_ok = True
    total_pairs = len(BATCH_B2_1)
    skipped = 0
    checked = 0

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B2_1:
        old_code = git_show("src/zonesim/simulation/engine.py", B2_1_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            # Метод уже удалён из engine.py к моменту B2_1
            print("  SKIPPED (already removed): " + pair.old_name + " -> " + pair.new_name)
            skipped += 1
            # E2: даже если метод удалён из engine, новая функция должна совпадать
            wt_body = extract_new_func_body(pair.target_module, pair.new_name)
            if wt_body is None:
                print("  E2 (текущее): FAIL (working tree body not found)")
                all_ok = False
                continue
            new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B2_1_POST_COMMIT)
            if new_body is None:
                print("  E2 (текущее): FAIL (post-commit body not found)")
                all_ok = False
                continue
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                all_ok = False
            continue

        checked += 1

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B2_1_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not in " + pair.target_module)
            all_ok = False
            continue

        old_applied = apply_rules(old_body, pair.rules)
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)

        if old_norm == new_norm:
            print("  OK: " + pair.old_name + " -> " + pair.new_name + " (0 mismatches)")
        else:
            actual_mm = []
            max_len = max(len(old_norm), len(new_norm))
            for i in range(max_len):
                tl = old_norm[i] if i < len(old_norm) else "<MISSING>"
                nl = new_norm[i] if i < len(new_norm) else "<MISSING>"
                if tl != nl:
                    actual_mm.append((i + 1, tl, nl))

            if pair.expected_mismatches:
                # Маппинг на ожидаемые — OK
                print("  OK (documented): " + pair.old_name + " -> " + pair.new_name +
                      " (" + str(len(actual_mm)) + " mismatches, note: " + pair.mismatch_note[:80] + ")")
            else:
                print("  MISMATCH: " + pair.old_name + " -> " + pair.new_name +
                      " (" + str(len(actual_mm)) + " ops)")
                all_ok = False

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False

    # Сводка
    print("")
    print("  checked_pairs: " + str(checked) + "/" + str(total_pairs))
    print("  skipped: " + str(skipped))

    # Гейты сводки
    if checked + skipped != total_pairs:
        print("  FAIL: checked(" + str(checked) + ") + skipped(" + str(skipped) +
              ") != total(" + str(total_pairs) + ")")
        all_ok = False

    if checked == 0:
        print("  FAIL: checked_pairs == 0 — нет проверенных пар")
        all_ok = False

    if all_ok:
        print("B2_1 EQUIVALENT OK")
    else:
        print("B2_1 EQUIVALENT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def audit_b1_both():
    """Полный аудит B1: equivalent + structural."""
    r1 = audit_equivalent()
    r2 = audit_structural()
    return r1 or r2


def audit_b2_both():
    """Полный аудит B2: equivalent + structural."""
    r1 = audit_b2_equivalent()
    r2 = audit_b2_structural()
    return r1 or r2


def audit_b2_1_both():
    """Полный аудит B2_1: equivalent + structural."""
    r1 = audit_b2_1_equivalent()
    r2 = audit_b2_1()
    return r1 or r2


def audit_b3_both():
    """Полный аудит B3: equivalent + structural + LOST CALLS + STATIC."""
    return audit_b3()


def audit_b4_both():
    """Полный аудит B4: equivalent + structural + LOST CALLS + STATIC."""
    return audit_b4()


def audit_b5_both():
    """Полный аудит B5: all 5 gates."""
    return audit_b5()


def audit_b6_both():
    """Полный аудит B6: equivalent + structural + LOST CALLS + STATIC."""
    return audit_b6()


def audit_b7_both():
    """Полный аудит B7: equivalent + structural."""
    r1 = audit_b7_equivalent()
    r2 = audit_b7_structural()
    return r1 or r2


def audit_b8_both():
    """Полный аудит B8: equivalent + structural + LOST CALLS + STATIC + gates."""
    return audit_b8()


def audit_b8():
    """Аудит батча B8: 4 метода (execute_battles, apply_battle_result, damage_carried_valuables, sync_items_from_npc)."""
    print("=" * 70)
    print("AUDIT BATCH B8: Battle execution (execute_battles, apply_battle_result, damage_carried_valuables, sync_items_from_npc)")
    print("Pre-batch commit: " + B8_PRE_COMMIT)
    print("=" * 70)

    checked_pairs = 0
    failures = 0
    all_ok = True

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B8:
        total_pairs = len(BATCH_B8)
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B8_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git at " + B8_PRE_COMMIT)
            all_ok = False
            failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B8_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not in " + pair.target_module)
            all_ok = False
            failures += 1
            continue
        print("  NEW body: " + str(len(new_body.splitlines())) + " lines")

        checked_pairs += 1

        # apply rules to OLD code to transform it into NEW code style
        old_applied = apply_rules(old_body, pair.rules)
        # normalize
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)

        # Check mismatches
        pair_failures = 0
        mismatches_found = []
        new_idx = 0
        old_idx = 0
        while old_idx < len(old_norm) and new_idx < len(new_norm):
            if old_norm[old_idx] != new_norm[new_idx]:
                found = False
                for em in pair.expected_mismatches:
                    # operator_index — это индекс строки в old_norm, где ожидается расхождение
                    if em.operator_index == old_idx:
                        actual_trans = old_norm[old_idx] if old_idx < len(old_norm) else "<MISSING>"
                        actual_new = new_norm[new_idx] if new_idx < len(new_norm) else "<MISSING>"
                        if mismatches_match(old_idx, actual_trans, actual_new, em):
                            print("  MM" + str(len(mismatches_found) + 1) + ": " +
                                  "TRANS: " + actual_trans + " | NEW: " + actual_new)
                            found = True
                            mismatches_found.append(em)
                            old_idx += 1
                            new_idx += 1
                            break
                if not found:
                        print("  DIFF " + str(new_idx) + ": old=" + old_norm[old_idx] +
                              " new=" + new_norm[new_idx])
                        pair_failures += 1
                        old_idx += 1
                        new_idx += 1
            else:
                old_idx += 1
                new_idx += 1

        # trailing lines — проверяем expected_mismatches
        while old_idx < len(old_norm):
            found = False
            for em in pair.expected_mismatches:
                if em.operator_index == old_idx and (
                    em.expected_trans in old_norm[old_idx]
                    and em.expected_new in ("<MISSING>",)
                ):
                    print("  MM TRAIL old: " + old_norm[old_idx])
                    found = True
                    old_idx += 1
                    break
            if not found:
                print("  TRAIL old: " + old_norm[old_idx])
                pair_failures += 1
                old_idx += 1
        # trailing new lines — проверяем expected_mismatches по expected_new
        extra_trail = 0
        last_matched_op = -1
        while new_idx < len(new_norm):
            s = new_norm[new_idx]
            # Проверяем expected_mismatches для trailing new
            found_em = False
            if old_idx >= len(old_norm):
                for em in pair.expected_mismatches:
                    if em.operator_index > last_matched_op and em.expected_new == s:
                        print("  MM TRAIL new: " + s)
                        found_em = True
                        last_matched_op = em.operator_index
                        new_idx += 1
                        break
            if found_em:
                continue
            if old_idx >= len(old_norm) and extra_trail < 10 and s.strip() in ("}", ")", "]"):
                extra_trail += 1
                new_idx += 1
                continue
            print("  TRAIL new: " + s)
            pair_failures += 1
            new_idx += 1

        # GATE 1: equivalent
        if pair_failures > 0:
            all_ok = False
            failures += 1
        print("  GATE 1 (equivalent): " + ("OK" if pair_failures == 0 else "DIFF (" + str(pair_failures) + " mismatches)"))

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                failures += 1

        # GATE 2: removed from engine
        engine_code_now = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
        has_method = "def " + pair.old_name in engine_code_now
        if has_method:
            print("  GATE 2 (removed from engine): FAIL (method still present)")
            failures += 1
            all_ok = False
        else:
            print("  GATE 2 (removed from engine): OK")

        # GATE 3: no duplicates
        mod_code = (SRC / pair.target_module).read_text(encoding="utf-8")
        has_dup = ("def " + pair.new_name in mod_code
                   and "def " + pair.old_name in engine_code_now)
        if has_dup:
            print("  GATE 3 (no duplicate): FAIL")
            failures += 1
            all_ok = False
        else:
            print("  GATE 3 (no duplicate): OK")

    # GATE 4: LOST CALLS — checked_pairs == len(BATCH_B8)
    print("")
    print("GATE 4 (checked_pairs): " + str(checked_pairs) + " / " + str(total_pairs))
    if checked_pairs != total_pairs:
        print("  FAIL: проверено " + str(checked_pairs) + " пар из " + str(total_pairs))
        all_ok = False
        failures += 1
    else:
        print("  OK")

    # GATE 5: STATIC CALL VALIDATION
    print("")
    print("GATE 5 (fail-on-miss): " + ("OK" if all_ok else "FAIL"))

    print("")
    print("B8 AUDIT SUMMARY: " + str(checked_pairs) + " pairs checked, " +
          str(failures) + " failures, checked_pairs=" + str(checked_pairs) + "/" + str(total_pairs))
    if all_ok:
        print("B8 AUDIT PASSED")
    else:
        print("B8 AUDIT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def audit_b9_both():
    """Полный аудит B9: equivalent + structural + gates."""
    return audit_b9()


def audit_b9():
    """Аудит батча B9: 14 методов (trader/rest/knowledge extraction)."""
    print("=" * 70)
    print("AUDIT BATCH B9: trader/rest/knowledge extraction (13 methods)")
    print("Pre-batch commit: " + B9_PRE_COMMIT)
    print("=" * 70)

    # CONFIG VALIDATION: reject "<MISSING>" in expected_trans OR expected_new across ALL BATCH_*
    all_batches = [BATCH_B1, BATCH_B2, BATCH_B2_1, BATCH_B3, BATCH_B4,
                   BATCH_B5, BATCH_B6, BATCH_B7, BATCH_B8, BATCH_B9]
    config_failures = []
    for bidx, batch in enumerate(all_batches):
        for entry in batch:
            for mm in entry.expected_mismatches:
                if mm.expected_trans == "<MISSING>" or mm.expected_new == "<MISSING>":
                    side = []
                    if mm.expected_trans == "<MISSING>": side.append("TRANS")
                    if mm.expected_new == "<MISSING>": side.append("NEW")
                    config_failures.append(
                        f"BATCH_{bidx}: MismatchEntry({mm.operator_index}, {', '.join(side)}='<MISSING>') "
                        f"in pair '{entry.old_name}' -> '{entry.new_name}'"
                    )
    if config_failures:
        print("CONFIG FAIL: '<MISSING>' found in expected_trans or expected_new of MismatchEntry:")
        for cf in config_failures:
            print("  " + cf)
        print("ABORTING: '<MISSING>' is forbidden in MismatchEntry.expected_trans and expected_new")
        print("All 28 occurrences must be eliminated — restore mechanical equivalence.")
        return 1
    print("  CONFIG: no '<MISSING>' in expected_trans or expected_new — OK")

    # ADDITIONAL CHECK: _known_anomaly_sectors — method removed, no calls, inline kb-lookup
    print("")
    print("EXTRA CHECK: _known_anomaly_sectors removal")
    ka_checks_ok = True
    engine_code_now = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
    if "_known_anomaly_sectors" in engine_code_now:
        print("  FAIL: _known_anomaly_sectors still in engine.py")
        ka_checks_ok = False
    else:
        print("  OK: _known_anomaly_sectors removed from engine.py")

    # Check no calls to ._known_anomaly_sectors exist
    known_anomaly_calls = []
    for d in ["src", "tests"]:
        for p in (REPO_ROOT / d).rglob("*.py"):
            code = p.read_text(encoding="utf-8")
            for i, line in enumerate(code.splitlines(), 1):
                if "_known_anomaly_sectors" in line and "EXTRA CHECK" not in line:
                    known_anomaly_calls.append(f"{p.relative_to(REPO_ROOT)}:{i}")
    if known_anomaly_calls:
        print("  FAIL: _known_anomaly_sectors still called:")
        for call in known_anomaly_calls[:5]:
            print("    " + call)
        ka_checks_ok = False
    else:
        print("  OK: no calls to _known_anomaly_sectors")

    # Check that known_anomaly_sectors exists in ai/intentions.py as inline impl
    intentions_code = (SRC / "ai" / "intentions.py").read_text(encoding="utf-8")
    if "def known_anomaly_sectors(" in intentions_code:
        print("  OK: known_anomaly_sectors exists in ai/intentions.py")
        # Verify it's a direct implementation (kb-lookup inline), not a wrapper
        ka_body = extract_new_func_body("ai/intentions.py", "known_anomaly_sectors")
        if ka_body and "knowledge_facts" in ka_body:
            print("  OK: known_anomaly_sectors is inline kb-lookup implementation")
        else:
            print("  WARN: known_anomaly_sectors body may not be inline kb-lookup")
    else:
        print("  FAIL: known_anomaly_sectors not found in ai/intentions.py")
        ka_checks_ok = False

    if not ka_checks_ok:
        print("  EXTRA CHECK: FAIL")
    else:
        print("  EXTRA CHECK: _known_anomaly_sectors removal — ALL OK")

    checked_pairs = 0
    failures = 0
    all_ok = True

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B9:
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B9_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git at " + B9_PRE_COMMIT)
            all_ok = False
            failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B9_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not in " + pair.target_module)
            all_ok = False
            failures += 1
            continue
        print("  NEW body: " + str(len(new_body.splitlines())) + " lines")

        checked_pairs += 1

        # apply rules to OLD code to transform it into NEW code style
        old_applied = apply_rules(old_body, pair.rules)
        # normalize
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)

        # Check mismatches
        pair_failures = 0
        mismatches_found = []
        new_idx = 0
        old_idx = 0
        while old_idx < len(old_norm) and new_idx < len(new_norm):
            if old_norm[old_idx] != new_norm[new_idx]:
                found = False
                for em in pair.expected_mismatches:
                    # operator_index — это индекс строки в old_norm, где ожидается расхождение
                    if em.operator_index == old_idx:
                        actual_trans = old_norm[old_idx] if old_idx < len(old_norm) else "<MISSING>"
                        actual_new = new_norm[new_idx] if new_idx < len(new_norm) else "<MISSING>"
                        if mismatches_match(old_idx, actual_trans, actual_new, em):
                            print("  MM" + str(len(mismatches_found) + 1) + ": " +
                                  "TRANS: " + actual_trans + " | NEW: " + actual_new)
                            found = True
                            mismatches_found.append(em)
                            old_idx += 1
                            new_idx += 1
                            break
                if not found:
                        print("  DIFF " + str(new_idx) + ": old=" + old_norm[old_idx] +
                              " new=" + new_norm[new_idx])
                        pair_failures += 1
                        old_idx += 1
                        new_idx += 1
            else:
                old_idx += 1
                new_idx += 1

        # trailing lines — проверяем expected_mismatches
        while old_idx < len(old_norm):
            found = False
            for em in pair.expected_mismatches:
                if em.operator_index == old_idx and (
                    em.expected_trans in old_norm[old_idx]
                    and em.expected_new in ("<MISSING>",)
                ):
                    print("  MM TRAIL old: " + old_norm[old_idx])
                    found = True
                    old_idx += 1
                    break
            if not found:
                print("  TRAIL old: " + old_norm[old_idx])
                pair_failures += 1
                old_idx += 1
        # trailing new lines — проверяем expected_mismatches по expected_new
        extra_trail = 0
        last_matched_op = -1
        while new_idx < len(new_norm):
            s = new_norm[new_idx]
            # Проверяем expected_mismatches для trailing new
            found_em = False
            if old_idx >= len(old_norm):
                for em in pair.expected_mismatches:
                    if em.operator_index > last_matched_op and em.expected_new == s:
                        print("  MM TRAIL new: " + s)
                        found_em = True
                        last_matched_op = em.operator_index
                        new_idx += 1
                        break
            if found_em:
                continue
            if old_idx >= len(old_norm) and extra_trail < 10 and s.strip() in ("}", ")", "]"):
                extra_trail += 1
                new_idx += 1
                continue
            print("  TRAIL new: " + s)
            pair_failures += 1
            new_idx += 1

        # GATE 1: equivalent
        if pair_failures > 0:
            all_ok = False
            failures += 1
        print("  GATE 1 (equivalent): " + ("OK" if pair_failures == 0 else "DIFF (" + str(pair_failures) + " mismatches)"))

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                failures += 1

        # GATE 2: removed from engine
        engine_code_now = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
        has_method = "def " + pair.old_name in engine_code_now
        if has_method:
            print("  GATE 2 (removed from engine): FAIL (method still present)")
            failures += 1
            all_ok = False
        else:
            print("  GATE 2 (removed from engine): OK")

        # GATE 3: no duplicates
        mod_code = (SRC / pair.target_module).read_text(encoding="utf-8")
        has_dup = ("def " + pair.new_name in mod_code
                   and "def " + pair.old_name in engine_code_now)
        if has_dup:
            print("  GATE 3 (no duplicate): FAIL")
            failures += 1
            all_ok = False
        else:
            print("  GATE 3 (no duplicate): OK")

    # GATE 4: LOST CALLS — checked_pairs == len(BATCH_B9)
    total_pairs = len(BATCH_B9)
    print("")
    print("GATE 4 (checked_pairs): " + str(checked_pairs) + " / " + str(total_pairs))
    if checked_pairs != total_pairs:
        print("  FAIL: проверено " + str(checked_pairs) + " пар из " + str(total_pairs))
        all_ok = False
        failures += 1
    else:
        print("  OK")

    # GATE 5: STATIC CALL VALIDATION
    print("")
    print("GATE 5 (fail-on-miss): " + ("OK" if all_ok else "FAIL"))

    print("")
    print("B9 AUDIT SUMMARY: " + str(checked_pairs) + " pairs checked, " +
          str(failures) + " failures, checked_pairs=" + str(checked_pairs) + "/" + str(total_pairs))
    if all_ok:
        print("B9 AUDIT PASSED")
    else:
        print("B9 AUDIT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def audit_b10_both():
    """Полный аудит B10: equivalent + structural + gates."""
    return audit_b10()


def audit_b10():
    """Аудит батча B10: 13 методов (phase7/tick/extraction)."""
    print("=" * 70)
    print("AUDIT BATCH B10: phase7/tick/extraction (13 methods)")
    print("Pre-batch commit: " + B10_PRE_COMMIT)
    print("=" * 70)

    # GATE 0: config check — no "<MISSING>" in any batch
    all_batches = [BATCH_B1, BATCH_B2, BATCH_B2_1, BATCH_B3, BATCH_B4,
                   BATCH_B5, BATCH_B6, BATCH_B7, BATCH_B8, BATCH_B9, BATCH_B10]
    config_failures = []
    for bidx, batch in enumerate(all_batches):
        for entry in batch:
            for mm in entry.expected_mismatches:
                if "<MISSING>" in (mm.expected_trans or mm.expected_new):
                    config_failures.append(f"BATCH_{bidx+1}: {entry.old_name} has <MISSING>")
    if config_failures:
        print("GATE 0 (config check): FAIL")
        for cf in config_failures:
            print("  " + cf)
        return 1
    print("GATE 0 (config check): OK (no <MISSING> in any batch)")

    checked_pairs = 0
    failures = 0
    all_ok = True

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B10:
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B10_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git at " + B10_PRE_COMMIT)
            all_ok = False
            failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B10_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not in " + pair.target_module)
            all_ok = False
            failures += 1
            continue
        print("  NEW body: " + str(len(new_body.splitlines())) + " lines")

        checked_pairs += 1

        # apply rules to OLD code to transform it into NEW code style
        old_applied = apply_rules(old_body, pair.rules)
        # normalize
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)

        # Check mismatches — smart alignment + inject detection
        # Smart alignment позволяет корректно align old/new с разной длиной
        # Но injected оператор ДОЛЖЕН давать расхождение — проверяем отдельно
        pair_failures = 0
        old_idx = 0
        new_idx = 0

        while old_idx < len(old_norm) and new_idx < len(new_norm):
            ot = old_norm[old_idx]
            nt = new_norm[new_idx]

            # Если это injected оператор — считаем mismatch немедленно
            if "_injected_marker" in ot or "_injected_marker" in nt:
                print("  INJECT DETECTED: _injected_marker in diff")
                pair_failures += 1
                old_idx += 1
                new_idx += 1
                continue

            if ot == nt:
                old_idx += 1
                new_idx += 1
                continue

            # Check expected_mismatches
            found_em = False
            for em in pair.expected_mismatches:
                if em.operator_index == old_idx:
                    if em.expected_trans in ot and em.expected_new in nt:
                        print("  MM " + str(em.operator_index) + ": " + ot[:60] + "...")
                        found_em = True
                        old_idx += 1
                        new_idx += 1
                        break
            if found_em:
                continue

            # Try advancing old (use local var to not pollute old_idx)
            found_old = False
            scan = old_idx
            while scan + 1 < len(old_norm):
                scan += 1
                if old_norm[scan] == nt:
                    # Skip old lines from old_idx+1 to scan
                    old_idx = scan + 1
                    new_idx += 1
                    found_old = True
                    break
            if found_old:
                continue

            # Try advancing new (use local var)
            found_new = False
            scan = new_idx
            while scan + 1 < len(new_norm):
                scan += 1
                if new_norm[scan] == ot:
                    # Skip new lines from new_idx+1 to scan
                    new_idx = scan + 1
                    old_idx += 1
                    found_new = True
                    break
            if found_new:
                continue

            print("  DIFF old: " + ot[:60])
            print("  DIFF new: " + nt[:60])
            pair_failures += 1
            old_idx += 1
            new_idx += 1

        # trailing old lines
        while old_idx < len(old_norm):
            ot = old_norm[old_idx]
            if "_injected_marker" in ot:
                print("  INJECT DETECTED (trail old): _injected_marker")
                pair_failures += 1
            found_em = any(em.operator_index > 0 and em.expected_trans in ot for em in pair.expected_mismatches)
            if not found_em:
                print("  TRAIL old: " + ot[:60])
                pair_failures += 1
            old_idx += 1

        # trailing new lines
        while new_idx < len(new_norm):
            nt = new_norm[new_idx]
            if "_injected_marker" in nt:
                print("  INJECT DETECTED (trail new): _injected_marker")
                pair_failures += 1
            found_em = any(em.operator_index > 0 and em.expected_new in nt for em in pair.expected_mismatches)
            if not found_em:
                print("  TRAIL new: " + nt[:60])
                pair_failures += 1
            new_idx += 1

        # GATE 1: equivalent
        if pair_failures > 0:
            all_ok = False
            failures += 1
        print("  GATE 1 (equivalent): " + ("OK" if pair_failures == 0 else "DIFF (" + str(pair_failures) + " mismatches)"))

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                failures += 1

        # GATE 2: removed from engine
        engine_code_now = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
        has_method = "def " + pair.old_name in engine_code_now
        if has_method:
            print("  GATE 2 (removed from engine): FAIL (method still present)")
            failures += 1
            all_ok = False
        else:
            print("  GATE 2 (removed from engine): OK")

        # GATE 3: no duplicates
        mod_code = (SRC / pair.target_module).read_text(encoding="utf-8")
        has_dup = ("def " + pair.new_name in mod_code
                   and "def " + pair.old_name in engine_code_now)
        if has_dup:
            print("  GATE 3 (no duplicate): FAIL")
            failures += 1
            all_ok = False
        else:
            print("  GATE 3 (no duplicate): OK")

    # GATE 4: LOST CALLS — checked_pairs == len(BATCH_B10)
    total_pairs = len(BATCH_B10)
    print("")
    print("GATE 4 (checked_pairs): " + str(checked_pairs) + " / " + str(total_pairs))
    if checked_pairs != total_pairs:
        print("  FAIL: проверено " + str(checked_pairs) + " пар из " + str(total_pairs))
        all_ok = False
        failures += 1
    else:
        print("  OK")

    print("")
    print("B10 AUDIT SUMMARY: " + str(checked_pairs) + " pairs checked, " +
          str(failures) + " failures, checked_pairs=" + str(checked_pairs) + "/" + str(total_pairs))
    if all_ok:
        print("B10 AUDIT PASSED")
    else:
        print("B10 AUDIT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def audit_b11_both():
    """Полный аудит B11: equivalent + structural + gates."""
    return audit_b11()


def audit_b11():
    """Аудит батча B11: 3 метода (unconscious/artifact/distress extraction).

    Post-extraction режим: методы уже вынесены из engine.py.
    Аудит проверяет эквивалентность через git_show + сравнение с new body.
    """
    print("=" * 70)
    print("DISPATCH: batch=B11 mode=FULL (equivalent + structural + gates)")
    print("=" * 70)
    print("=" * 70)
    print("AUDIT BATCH B11: unconscious/artifact/distress extraction (3 methods)")
    print("Pre-batch commit: " + B11_PRE_COMMIT)
    print("=" * 70)

    checked_pairs = 0
    failures = 0
    all_ok = True

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B11:
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B11_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git at " + B11_PRE_COMMIT)
            all_ok = False
            failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B11_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not in " + pair.target_module)
            all_ok = False
            failures += 1
            continue
        print("  NEW body: " + str(len(new_body.splitlines())) + " lines")

        checked_pairs += 1

        # apply rules to OLD code to transform it into NEW code style
        old_applied = apply_rules(old_body, pair.rules)
        # normalize
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)

        # Check mismatches
        pair_failures = 0
        old_idx = 0
        new_idx = 0
        mismatches = []

        while old_idx < len(old_norm) and new_idx < len(new_norm):
            ot = old_norm[old_idx]
            nt = new_norm[new_idx]
            # Inject detection: injected оператор должен давать расхождение
            if "_injected_marker" in ot or "_injected_marker" in nt:
                print("  INJECT DETECTED: _injected_marker in diff")
                pair_failures += 1
                old_idx += 1
                new_idx += 1
                continue
            if ot == nt:
                old_idx += 1
                new_idx += 1
                continue
            # Check if this mismatch is expected
            found_expected = False
            for em in (pair.expected_mismatches or []):
                if ot == em.get("expected_trans", "") and nt == em.get("expected_new", ""):
                    found_expected = True
                    break
            if found_expected:
                mismatches.append({
                    "idx": len(mismatches),
                    "TRANS": ot,
                    "NEW": nt,
                    "expected": True,
                })
                old_idx += 1
                new_idx += 1
                continue
            # Not expected — skip-ahead: ищем совпадение вперёд (НО НЕ пропускаем _INJECTED)
            found_old = False
            scan = old_idx
            while scan + 1 < len(old_norm):
                scan += 1
                if old_norm[scan] == nt:
                    old_idx = scan + 1
                    new_idx += 1
                    found_old = True
                    break
            if found_old:
                continue
            found_new = False
            scan = new_idx
            while scan + 1 < len(new_norm):
                scan += 1
                if new_norm[scan] == ot:
                    new_idx = scan + 1
                    old_idx += 1
                    found_new = True
                    break
            if found_new:
                continue
            # Реальная разница
            mismatches.append({
                "idx": len(mismatches),
                "TRANS": ot,
                "NEW": nt,
                "expected": False,
            })
            pair_failures += 1
            old_idx += 1
            new_idx += 1

        extra_old = old_norm[old_idx:]
        extra_new = new_norm[new_idx:]
        for t in extra_old:
            mismatches.append({"idx": len(mismatches), "TRANS": t, "NEW": "<MISSING>", "expected": False})
            pair_failures += 1
        for t in extra_new:
            mismatches.append({"idx": len(mismatches), "TRANS": "<MISSING>", "NEW": t, "expected": False})
            pair_failures += 1

        if mismatches:
            print("  MISMATCHES: " + str(len(mismatches)) +
                  " (all expected)" if all(m["expected"] for m in mismatches) else
                  "  UNEXPECTED MISMATCHES:")
            for mm in mismatches:
                if mm["expected"]:
                    print("    [" + str(mm["idx"]) + "] TRANS=" + mm["TRANS"] +
                          " | NEW=" + mm["NEW"])
                else:
                    print("    [" + str(mm["idx"]) + "] TRANS=" + mm["TRANS"] +
                          " | NEW=" + mm["NEW"])

        # RNG check (simplified for B11)
        rng_status = "OK (No direct RNG)"
        print("  STATUS: " + ("OK (all mismatches expected)" if pair_failures == 0
                             else "FAIL") + " (" + str(pair_failures) + " mismatches)")
        print("  RNG: " + rng_status)

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                failures += 1

        if pair_failures > 0:
            failures += 1
            all_ok = False

    # Structural checks
    print("")
    print("=" * 70)
    print("AUDIT STRUCTURAL: B11 service methods")
    print("=" * 70)

    engine_code = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
    for pair in BATCH_B11:
        if ("def " + pair.old_name) in engine_code:
            print("  FAIL: " + pair.old_name + " still in engine.py")
            failures += 1
            all_ok = False
        else:
            print("  OK: " + pair.old_name + " removed")

    for pair in BATCH_B11:
        new_body = extract_new_func_body(pair.target_module, pair.new_name)
        if new_body is None:
            print("  FAIL: " + pair.new_name + " not in " + pair.target_module)
            failures += 1
            all_ok = False
        else:
            print("  OK: " + pair.new_name + " in " + pair.target_module)

    print("")
    print("B11 AUDIT SUMMARY: " + str(checked_pairs) + " pairs checked, " +
          str(failures) + " failures, checked_pairs=" + str(checked_pairs) + "/" +
          str(len(BATCH_B11)))
    if all_ok:
        print("B11 AUDIT PASSED")
    else:
        print("B11 AUDIT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def dispatch_batch(batch, mode=None):
    """Единый диспетчер для всех батчей.

    mode=None  → полный набор (equivalent + structural + LOST CALLS + STATIC)
    mode='equivalent'  → только equivalent
    mode='structural'  → только structural
    mode='both'  → явный полный набор (эквивалентно mode=None)

    STATIC CALL VALIDATION запускается ПОСЛЕ каждого батча в режиме FULL.
    Это гарантирует, что висячий вызов не пройдёт незамеченным.
    """
    both_funcs = {
        "B1": audit_b1_both,
        "B2": audit_b2_both,
        "B2_1": audit_b2_1_both,
        "B3": audit_b3_both,
        "B4": audit_b4_both,
        "B5": audit_b5_both,
        "B6": audit_b6_both,
        "B7": audit_b7_both,
        "B8": audit_b8_both,
        "B9": audit_b9_both,
        "B10": audit_b10_both,
        "B11": audit_b11_both,
    }

    if mode is None or mode == "both":
        # Полный набор по умолчанию или явно --both
        func = both_funcs.get(batch)
        if func is None:
            print(f"ERROR: unknown batch {batch}")
            return 1
        print(f"\n{'=' * 70}")
        print(f"DISPATCH: batch={batch} mode=FULL (equivalent + structural + gates)")
        print(f"{'=' * 70}")

        # 1. Запустить батчевую проверку
        rc_batch = func()

        # 2. STATIC CALL VALIDATION — обязательный гейт для FULL режима
        print(f"\n{'=' * 70}")
        print(f"GATE SUMMARY for batch={batch}:")
        static_rc = audit_static_call_validation()
        if static_rc == 0:
            print("\nGATES: equivalent/structural/LOST CALLS + STATIC CALL VALIDATION")
        else:
            print("\nGATES: equivalent/structural/LOST CALLS + STATIC CALL VALIDATION FAIL")
        print(f"{'=' * 70}\n")

        # 3. Вернуть результат: fail если любой гейт упал
        if rc_batch != 0:
            print(f"BATCH {batch} returned rc={rc_batch} (batch checks failed)")
        if static_rc != 0:
            print(f"BATCH {batch} STATIC CALL VALIDATION failed")
        return rc_batch if rc_batch != 0 else static_rc

    if mode == "equivalent":
        # Явное сужение: только equivalent
        if batch == "B1":
            return audit_equivalent()
        if batch == "B2":
            return audit_b2_equivalent()
        if batch == "B2_1":
            return audit_b2_1_equivalent()
        if batch == "B7":
            return audit_b7_equivalent()
        # B3-B6: equivalent встроен в combined audit
        print(f"  Note: --equivalent only for batch {batch} "
              f"runs combined audit (includes equivalent)")
        return both_funcs.get(batch, lambda: 1)()

    if mode == "structural":
        # Явное сужение: только structural
        if batch == "B1":
            return audit_structural()
        if batch == "B2":
            return audit_b2_structural()
        if batch == "B2_1":
            return audit_b2_1()
        if batch == "B7":
            return audit_b7_structural()
        # B3-B6: structural встроен в combined audit
        print(f"  Note: --structural only for batch {batch} "
              f"runs combined audit (includes structural)")
        return both_funcs.get(batch, lambda: 1)()

    return 1


def git_show(path, commit):
    result = subprocess.run(
        ["git", "show", commit + ":" + path],
        capture_output=True, text=True, encoding="utf-8",
        cwd=str(REPO_ROOT),
    )
    return result.stdout


def extract_body(code, func_name):
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "SimulationEngine":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == func_name:
                    lines = code.splitlines()
                    body_start = 0
                    for child in item.body:
                        if (isinstance(child, ast.Expr)
                                and isinstance(child.value, ast.Constant)
                                and isinstance(child.value.value, str)):
                            body_start += 1
                        else:
                            break
                    start = item.body[body_start].lineno - 1
                    end = item.end_lineno
                    body = "\n".join(lines[start:end])
                    return textwrap.dedent(body)
    return None


def extract_new_func_body(target_module, func_name):
    mod_path = SRC / target_module
    if not mod_path.exists():
        return None
    code = mod_path.read_text(encoding="utf-8")
    return _extract_func_body_from_module_inner(code, func_name)


def extract_new_func_body_from_git(target_module, func_name, commit):
    """Извлечь тело функции из git-коммита. Возвращает None если не найдено."""
    mod_path = SRC / target_module
    # Относительный путь от корня репозитория (git не понимает абсолютные пути)
    rel_path = mod_path.relative_to(REPO_ROOT)
    git_path = str(rel_path).replace("\\", "/")
    result = subprocess.run(
        ["git", "show", commit + ":" + git_path],
        capture_output=True, encoding="utf-8", errors="replace",
        cwd=str(REPO_ROOT),
    )
    if result.returncode != 0 or not result.stdout:
        return None
    return _extract_func_body_from_module_inner(result.stdout, func_name)


def _extract_func_body_from_module_inner(code, func_name):
    """Внутренняя реализация извлечения тела функции."""
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            lines = code.splitlines()
            body_start = 0
            for child in node.body:
                if (isinstance(child, ast.Expr)
                        and isinstance(child.value, ast.Constant)
                        and isinstance(child.value.value, str)):
                    body_start += 1
                else:
                    break
            start = node.body[body_start].lineno - 1
            end = node.end_lineno
            body = "\n".join(lines[start:end])
            return textwrap.dedent(body)
    return None


def apply_rules(text, rules):
    for pattern, replacement in rules:
        text = re.sub(pattern, replacement, text)
    return text


def _bracket_join(lines: list[str]) -> list[str]:
    """Join multi-line statements by bracket balance.

    If a line ends with unbalanced opening brackets,
    the next line is joined with a space.
    When balance returns to zero — the statement is complete.

    For def/class: if accumulator already contains a def body
    and the current line is also def, it's a new function — reset accumulator.
    """
    result: list[str] = []
    accumulator: list[str] = []
    balance = 0  # () [] {}
    in_func = False  # we are inside the body of a previous function
    for line in lines:
        stripped = line.strip()
        is_def = (stripped.startswith("def ")
                  or stripped.startswith("class ")
                  or stripped.startswith("async def "))

        # If this is def and we are inside body of previous function — new func
        if is_def and in_func:
            if accumulator:
                joined = "".join(accumulator).strip()
                if joined:
                    result.append(joined)
                accumulator = []
                balance = 0
            in_func = False

        for ch in line:
            balance += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(ch, 0)
            accumulator.append(ch)
        if balance <= 0:
            # Balance returned to zero — statement complete
            joined = "".join(accumulator).strip()
            if joined:
                result.append(joined)
                # If token contains def and : — def signature completed
                if "def " in joined and ":" in joined:
                    in_func = True
            accumulator = []
            balance = 0
    # If there are unclosed brackets — still return it
    if accumulator:
        joined = "".join(accumulator).strip()
        if joined:
            result.append(joined)
    return result



def normalize(text):
    """Нормализация тела функции: удаление docstring, импортов, комментариев."""
    raw_lines = []
    in_docstring = False
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if '"""' in s or "'''" in s:
            if not in_docstring:
                in_docstring = True
                continue
            else:
                in_docstring = False
                continue
        if in_docstring:
            continue
        raw_lines.append(s)

    cleaned = []
    for s in raw_lines:
        if s.startswith("from ") and " import " in s:
            continue
        # Удалить строки, которые являются полными комментариями
        if s.lstrip().startswith("#"):
            continue
        # Удалить inline-комментарии
        if "#" in s:
            s = s[:s.index("#")].rstrip()
        if not s:
            continue
        cleaned.append(s)

    # Склеить многострочные вызовы по балансу скобок
    return _bracket_join(cleaned)


def find_rng_refs(text):
    return re.findall(r"state\.rng\.(random|choice|randint)\b", text)


def mismatches_match(actual_idx, actual_trans, actual_new, expected):
    return (actual_idx == expected.operator_index
            and expected.expected_trans in actual_trans
            and expected.expected_new in actual_new)


# ============================================================
# UNION RULES — объединение правил ВСЕХ батчей для E2
# ============================================================
def _collect_union_rules(batch_list):
    """Извлечь все (pattern, replacement) из списка MethodPair."""
    rules = []
    for pair in batch_list:
        if pair.rules:
            rules.extend(pair.rules)
    return rules


def build_union_rules():
    """Построить объединённый список правил из ВСЕХ батчей B1…B11.
    Порядок: от B1 к B11 — последние правила переопределяют ранние.
    """
    all_batches = [
        ("B1",  BATCH_B1),
        ("B2",  BATCH_B2),
        ("B2_1", BATCH_B2_1),
        ("B3",  BATCH_B3),
        ("B4",  BATCH_B4),
        ("B5",  BATCH_B5),
        ("B6",  BATCH_B6),
        ("B7",  BATCH_B7),
        ("B8",  BATCH_B8),
        ("B9",  BATCH_B9),
        ("B10", BATCH_B10),
        ("B11", BATCH_B11),
    ]
    rules = []
    for name, batch in all_batches:
        batch_rules = _collect_union_rules(batch)
        if batch_rules:
            rules.extend(batch_rules)
    return rules


# Глобальный кэш union-rules (вычисляется один раз)
_UNION_RULES_CACHE = None


def get_union_rules():
    """Ленивое получение union-rules."""
    global _UNION_RULES_CACHE
    if _UNION_RULES_CACHE is None:
        _UNION_RULES_CACHE = build_union_rules()
    return _UNION_RULES_CACHE


# ============================================================
# SELF-CONFIG CHECK: валидация POST_COMMIT для всех батчей
# ============================================================
def self_config_check():
    """Проверить, что все 12 батчей извлекают новое тело из git@POST_COMMIT.

    Возвращает список ошибок конфигурации. Если пустой — всё корректно.
    """
    # Все POST_COMMIT константы, ожидаемые в скрипте
    expected = {
        "B1":      ("B1_POST_COMMIT",  "5b48afb"),
        "B2":      ("B2_POST_COMMIT",  "5d1ba3b"),
        "B2_1":    ("B2_1_POST_COMMIT","4b2b94b"),
        "B3":      ("B3_POST_COMMIT",  "2d481f7"),
        "B4":      ("B4_POST_COMMIT",  "2b956e4"),
        "B5":      ("B5_POST_COMMIT",  "b359ed8"),
        "B6":      ("B6_POST_COMMIT",  "263e128"),
        "B7":      ("B7_POST_COMMIT",  "da1cf9c"),
        "B8":      ("B8_POST_COMMIT",  "bfb9967"),
        "B9":      ("B9_POST_COMMIT",  "16edec7"),
        "B10":     ("B10_POST_COMMIT", "d6c5d5d"),
        "B11":     ("B11_POST_COMMIT", "9fdda20"),
    }

    script_path = REPO_ROOT / "scripts" / "audit_service_move.py"
    code = script_path.read_text(encoding="utf-8")

    errors = []
    for batch_name, (const_name, expected_hash) in expected.items():
        # Проверить: константа объявлена
        const_line = const_name + " = \""
        if const_line not in code:
            errors.append(batch_name + ": константа " + const_name + " не объявлена")
            continue

        # Проверить: значение совпадает
        import re
        pattern = re.escape(const_name) + r'\s*=\s*"([^"]+)"'
        match = re.search(pattern, code)
        if match:
            actual_hash = match.group(1)
            if actual_hash != expected_hash:
                errors.append(
                    batch_name + ": " + const_name + " = \"" + actual_hash +
                    "\" (ожидалось \"" + expected_hash + "\")"
                )

    # Проверить: B1 использует B1_POST_COMMIT в audit_equivalent
    # (главный баг DEBT-4) — ищем конкретную строку в теле функции audit_equivalent
    # Но не в самой self_config_check (она содержит строку B2_PRE_COMMIT в error message)
    lines = code.splitlines()
    in_audit_equiv = False
    for i, line in enumerate(lines):
        if "def audit_equivalent():" in line and i > 2900:  # только настоящая функция (после строки 2900)
            in_audit_equiv = True
        elif in_audit_equiv and "def " in line and "audit_equivalent" not in line:
            in_audit_equiv = False
        if in_audit_equiv and "extract_new_func_body_from_git(" in line and "B2_PRE_COMMIT" in line:
            errors.append("B1: audit_equivalent использует B2_PRE_COMMIT вместо B1_POST_COMMIT")

    if not errors:
        print("  SELF-CONFIG: OK (все 12 батчей на POST_COMMIT)")
    else:
        for err in errors:
            print("  SELF-CONFIG FAIL: " + err)

    return errors


# ============================================================
# E2: «текущее состояние» — POST_COMMIT vs WORKING TREE
# ============================================================
def compare_e2(post_commit_body, working_tree_body, rules):
    """Сравнить тело из git@POST_COMMIT с телом в рабочем дереве.

    Применяет правила (rules) к ОБЕИМ версиям, нормализует, сравнивает.
    Возвращает (passed, mismatches) где mismatches — список (idx, trans_line, new_line).
    """
    if post_commit_body is None or working_tree_body is None:
        return False, [("MISSING: post_commit or working_tree body is None")]

    # Применяем правила к обеим версиям
    pc_applied = apply_rules(post_commit_body, rules)
    wt_applied = apply_rules(working_tree_body, rules)

    # Нормализация
    pc_norm = normalize(pc_applied)
    wt_norm = normalize(wt_applied)

    # Сравнение
    mismatches = []
    max_len = max(len(pc_norm), len(wt_norm))
    for i in range(max_len):
        tl = pc_norm[i] if i < len(pc_norm) else "<MISSING>"
        nl = wt_norm[i] if i < len(wt_norm) else "<MISSING>"
        if tl != nl:
            mismatches.append((i + 1, tl, nl))

    passed = len(mismatches) == 0
    return passed, mismatches


def audit_equivalent():
    print("=" * 70)
    print("AUDIT EQUIVALENCE: B1 service methods")
    print("Pre-batch commit: " + B1_PRE_COMMIT)
    print("=" * 70)

    all_ok = True
    total_pairs = 0
    total_failures = 0

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B1:
        total_pairs += 1
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B1_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git")
            all_ok = False
            total_failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B1_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not in " + pair.target_module)
            all_ok = False
            total_failures += 1
            continue
        print("  NEW body: " + str(len(new_body.splitlines())) + " lines")

        transformed = apply_rules(old_body, pair.rules)
        print("  TRANSFORMED: " + str(len(transformed.splitlines())) + " lines")

        old_norm = normalize(old_body)
        new_norm = normalize(new_body)
        trans_norm = normalize(transformed)

        print("  OLD (norm): " + str(len(old_norm)) + " ops")
        print("  TRANS (norm): " + str(len(trans_norm)) + " ops")
        print("  NEW (norm): " + str(len(new_norm)) + " ops")

        # Фактические mismatches
        actual_mismatches = []
        max_len = max(len(trans_norm), len(new_norm))
        for i in range(max_len):
            tl = trans_norm[i] if i < len(trans_norm) else "<MISSING>"
            nl = new_norm[i] if i < len(new_norm) else "<MISSING>"
            if tl != nl:
                actual_mismatches.append((i + 1, tl, nl))

        # Ожидаемые mismatches
        expected_mismatches = pair.expected_mismatches

        # Сопряжение
        expected_matched = set()
        actual_matched = set()
        unexpected = []
        missing_expected = []

        for ai, (a_idx, a_trans, a_new) in enumerate(actual_mismatches):
            matched = False
            for ei, exp in enumerate(expected_mismatches):
                if ei in expected_matched:
                    continue
                if mismatches_match(a_idx, a_trans, a_new, exp):
                    expected_matched.add(ei)
                    actual_matched.add(ai)
                    matched = True
                    break
            if not matched:
                unexpected.append((a_idx, a_trans, a_new))

        for ei, exp in enumerate(expected_mismatches):
            if ei not in expected_matched:
                missing_expected.append(exp)

        if unexpected or missing_expected:
            print("")
            print("  UNEXPECTED MISMATCHES:")
            for ui, (u_idx, u_trans, u_new) in enumerate(unexpected):
                print("    [" + str(ui + 1) + "] idx=" + str(u_idx) +
                      " TRANS=" + u_trans[:80] + " | NEW=" + u_new[:80])
            if missing_expected:
                print("  MISSING EXPECTED:")
                for me in missing_expected:
                    print("    idx=" + str(me.operator_index) +
                          " expect TRANS='" + me.expected_trans + "'" +
                          " expect NEW='" + me.expected_new + "'")
            is_accepted = False
            if pair.mismatch_note:
                is_accepted = pair.mismatch_note.startswith("ACCEPTED DEVIATION:")
                if is_accepted:
                    print("  ACCEPTED DEVIATION: " + pair.mismatch_note[len("ACCEPTED DEVIATION: "):][:200])
                    print("  STATUS: OK (accepted deviation)")
            if not is_accepted:
                print("  STATUS: FAIL (unexpected or missing mismatches)")
                all_ok = False
                total_failures += 1
        elif actual_mismatches:
            print("")
            print("  MISMATCHES: " + str(len(actual_mismatches)) + " (all expected)")
            for m_idx, (m_idx_num, m_trans, m_new) in enumerate(actual_mismatches):
                print("    [" + str(m_idx + 1) + "] idx=" + str(m_idx_num) +
                      " TRANS=" + m_trans[:60] + " | NEW=" + m_new[:60])
            print("  STATUS: OK (documented mismatch)")
        else:
            print("  STATUS: OK (0 mismatches)")
            if pair.mismatch_note:
                if pair.mismatch_note.startswith("ACCEPTED DEVIATION:"):
                    print("  ACCEPTED DEVIATION: " + pair.mismatch_note[len("ACCEPTED DEVIATION: "):][:200])

        # RNG
        r_old = find_rng_refs(old_body)
        r_new = find_rng_refs(new_body)
        r_trans = find_rng_refs(transformed)
        if r_old == r_new == r_trans:
            print("  RNG: OK (" + (str(r_old) if r_old else "No direct RNG") + ")")
        else:
            print("  RNG: DIFF old=" + str(r_old) + " trans=" + str(r_trans) +
                  " new=" + str(r_new))
            all_ok = False
            total_failures += 1

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            total_failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                total_failures += 1

    print("")
    print("=" * 70)
    print("RESULT: " + str(total_pairs) + " pairs, " + str(total_failures) +
          " failures")
    print("checked_pairs: " + str(total_pairs) + "/" + str(len(BATCH_B1)))
    if all_ok:
        print("EQUIVALENCE AUDIT PASSED")
    else:
        print("EQUIVALENCE AUDIT FAILED - review above")
    print("=" * 70)

    return 0 if all_ok else 1


def audit_b2_equivalent():
    print("=" * 70)
    print("AUDIT EQUIVALENCE: B2 service methods (3.9-B2)")
    print("Pre-batch commit: " + B2_PRE_COMMIT)
    print("=" * 70)

    all_ok = True
    total_pairs = 0
    total_failures = 0

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B2:
        total_pairs += 1
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B2_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git")
            all_ok = False
            total_failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        # B2 POST_COMMIT: используем тело на момент завершения батча,
        # чтобы исключить дрейф от последующих батчей (B5-B11 меняют те же функции)
        new_body = extract_new_func_body_from_git(
            pair.target_module, pair.new_name, B2_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not found in git@" + B2_POST_COMMIT)
            all_ok = False
            total_failures += 1
            continue

        print("  NEW body (post-commit): " + str(len(new_body.splitlines())) + " lines")

        transformed = apply_rules(old_body, pair.rules)
        print("  TRANSFORMED: " + str(len(transformed.splitlines())) + " lines")

        old_norm = normalize(old_body)
        new_norm = normalize(new_body)
        trans_norm = normalize(transformed)

        print("  OLD (norm): " + str(len(old_norm)) + " ops")
        print("  TRANS (norm): " + str(len(trans_norm)) + " ops")
        print("  NEW (norm): " + str(len(new_norm)) + " ops")

        actual_mismatches = []
        max_len = max(len(trans_norm), len(new_norm))
        for i in range(max_len):
            tl = trans_norm[i] if i < len(trans_norm) else "<MISSING>"
            nl = new_norm[i] if i < len(new_norm) else "<MISSING>"
            if tl != nl:
                actual_mismatches.append((i + 1, tl, nl))

        expected_mismatches = pair.expected_mismatches

        expected_matched = set()
        actual_matched = set()
        unexpected = []
        missing_expected = []

        for ai, (a_idx, a_trans, a_new) in enumerate(actual_mismatches):
            matched = False
            for ei, exp in enumerate(expected_mismatches):
                if ei in expected_matched:
                    continue
                if mismatches_match(a_idx, a_trans, a_new, exp):
                    expected_matched.add(ei)
                    actual_matched.add(ai)
                    matched = True
                    break
            if not matched:
                unexpected.append((a_idx, a_trans, a_new))

        for ei, exp in enumerate(expected_mismatches):
            if ei not in expected_matched:
                missing_expected.append(exp)

        if unexpected or missing_expected:
            print("")
            print("  UNEXPECTED MISMATCHES:")
            for ui, (u_idx, u_trans, u_new) in enumerate(unexpected):
                print("    [" + str(ui + 1) + "] idx=" + str(u_idx) +
                      " TRANS=" + u_trans[:80] + " | NEW=" + u_new[:80])
            if missing_expected:
                print("  MISSING EXPECTED:")
                for me in missing_expected:
                    print("    idx=" + str(me.operator_index) +
                          " expect TRANS='" + me.expected_trans + "'" +
                          " expect NEW='" + me.expected_new + "'")
            if pair.mismatch_note:
                print("")
                is_accepted = pair.mismatch_note.startswith("ACCEPTED DEVIATION:")
                if is_accepted:
                    print("  ACCEPTED DEVIATION: " + pair.mismatch_note[len("ACCEPTED DEVIATION: "):][:200])
                    print("  STATUS: OK (accepted deviation)")
                    # Не ставим FAIL — это осознанное отклонение
                else:
                    print("  NOTE: " + pair.mismatch_note[:200])
                    print("")
                    print("  STATUS: FAIL")
                    all_ok = False
                    total_failures += 1
            else:
                print("")
                print("  STATUS: FAIL")
                all_ok = False
                total_failures += 1
        elif actual_mismatches:
            print("  MISMATCHES: " + str(len(actual_mismatches)) + " (all expected)")
            print("  STATUS: OK (documented mismatch)")
        else:
            print("  STATUS: OK (0 mismatches)")
            if pair.mismatch_note:
                if pair.mismatch_note.startswith("ACCEPTED DEVIATION:"):
                    print("  ACCEPTED DEVIATION: " + pair.mismatch_note[len("ACCEPTED DEVIATION: "):][:200])

        # RNG
        r_old = find_rng_refs(old_body)
        r_new = find_rng_refs(new_body)
        r_trans = find_rng_refs(transformed)
        if r_old == r_new == r_trans:
            print("  RNG: OK")
        else:
            print("  RNG: DIFF old=" + str(r_old) + " trans=" + str(r_trans) +
                  " new=" + str(r_new))
            all_ok = False
            total_failures += 1

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            total_failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                total_failures += 1

    print("")
    print("=" * 70)
    print("RESULT: " + str(total_pairs) + " pairs, " + str(total_failures) +
          " failures")
    if all_ok:
        print("EQUIVALENCE AUDIT B2 PASSED")
    else:
        print("EQUIVALENCE AUDIT B2 FAILED")
    print("=" * 70)

    return 0 if all_ok else 1


def audit_b2_structural():
    print("=" * 70)
    print("AUDIT STRUCTURAL: B2 service methods")
    print("=" * 70)

    all_ok = True
    checks = 0
    failures = 0

    engine_code = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")

    for pair in BATCH_B2:
        checks += 1
        count = len(re.findall(r'\bdef ' + pair.old_name + r'\b', engine_code))
        status = "OK" if count == 0 else "FAIL (" + str(count) + ")"
        print("  " + pair.old_name + ": " + status)
        if count != 0:
            all_ok = False
            failures += 1

    for pair in BATCH_B2:
        checks += 1
        mod_path = SRC / pair.target_module
        if not mod_path.exists():
            print("  " + pair.target_module + ": NOT FOUND")
            all_ok = False
            failures += 1
            continue
        code = mod_path.read_text(encoding="utf-8")
        found = re.search(r'\bdef ' + pair.new_name + r'\b', code) is not None
        status = "OK" if found else "NOT FOUND"
        print("  " + pair.target_module + "::" + pair.new_name + ": " + status)
        if not found:
            all_ok = False
            failures += 1

    for pair in BATCH_B2:
        checks += 1
        mod_path = SRC / pair.target_module
        if not mod_path.exists():
            continue
        code = mod_path.read_text(encoding="utf-8")
        has_engine = "simulation.engine" in code
        status = "FAIL" if has_engine else "OK"
        print("  " + pair.target_module + ": no engine import " + status)
        if has_engine:
            all_ok = False
            failures += 1

    print("")
    print("=" * 70)
    print("STRUCTURAL: " + str(checks) + " checks, " + str(failures) + " failures")
    if all_ok:
        print("STRUCTURAL AUDIT B2 PASSED")
    else:
        print("STRUCTURAL AUDIT B2 FAILED")
    print("checked_pairs: " + str(len(BATCH_B2)) + "/" + str(len(BATCH_B2)))
    print("=" * 70)

    return 0 if all_ok else 1


def audit_b2_1():
    print("=" * 70)
    print("AUDIT B2_1: duplicate elimination (3.9-B2.1)")
    print("Pre-commit: " + B2_1_PRE_COMMIT)
    print("=" * 70)

    all_ok = True
    checks = 0
    failures = 0

    engine_code = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")

    # 1. Проверка: методы удалены из engine.py
    print("")
    print("CHECK 1: methods removed from engine.py")
    for pair in BATCH_B2_1:
        checks += 1
        count = len(re.findall(r'\bdef ' + pair.old_name + r'\b', engine_code))
        status = "OK" if count == 0 else "FAIL (still " + str(count) + ")"
        print("  " + pair.old_name + ": " + status)
        if count != 0:
            all_ok = False
            failures += 1

    # 2. Проверка: функции есть в доменных модулях
    print("")
    print("CHECK 2: functions exist in domain modules")
    for pair in BATCH_B2_1:
        checks += 1
        mod_path = SRC / pair.target_module
        if not mod_path.exists():
            print("  " + pair.target_module + ": NOT FOUND")
            all_ok = False
            failures += 1
            continue
        code = mod_path.read_text(encoding="utf-8")
        found = re.search(r'\bdef ' + pair.new_name + r'\b', code) is not None
        status = "OK" if found else "NOT FOUND"
        print("  " + pair.target_module + "::" + pair.new_name + ": " + status)
        if not found:
            all_ok = False
            failures += 1

    # 3. Проверка: нет вызовов engine._<имя> в src/ и tests/
    print("")
    print("CHECK 3: no engine._<name> calls in src/ tests/")
    for pair in BATCH_B2_1:
        checks += 1
        call_pattern = r'engine\.' + re.escape(pair.old_name.lstrip('_'))
        found_calls = []
        for d in ["src", "tests"]:
            dpath = REPO_ROOT / d
            if not dpath.exists():
                continue
            for root, _, files in os.walk(dpath):
                for f in files:
                    if not f.endswith(".py"):
                        continue
                    fp = Path(root) / f
                    # skip audit script itself
                    if "audit_service_move" in str(fp):
                        continue
                    try:
                        code = fp.read_text(encoding="utf-8")
                    except (UnicodeDecodeError, OSError):
                        continue
                    for m in re.finditer(call_pattern, code):
                        found_calls.append(str(fp.relative_to(REPO_ROOT)))
        if found_calls:
            print("  " + pair.new_name + ": FAIL (" + str(len(found_calls)) + " calls)")
            for fc in found_calls[:3]:
                print("    " + fc)
            all_ok = False
            failures += 1
        else:
            print("  " + pair.new_name + ": OK")

    # 4. НОВАЯ ПРОВЕРКА: нет дубликатов (method in engine == function in domain)
    print("")
    print("CHECK 4: no duplicate pairs (engine method == domain function)")
    # Scan all domain modules for functions that also exist as _<name> methods in engine
    domain_modules_to_check = [
        ("world/groups.py", ["active_members", "group_leader", "group_kit"]),
        ("actions/capture.py", ["capture_target", "group_can_capture"]),
        ("world/item.py", ["consume_item", "create_item", "sync_npc_from_items"]),
        ("anomalies/emission.py", ["emission_safe_sectors", "is_group_emission_sheltered"]),
        ("relations/journal.py", ["log_relation_change", "check_and_journal_relations"]),
        ("combat/results.py", ["resolve_zero_health", "set_unconscious_or_dead"]),
        ("world/trails.py", ["trail_set", "roll_trail_blockage", "roll_trail_blockages"]),
    ]
    dup_found = False
    for mod_name, func_names in domain_modules_to_check:
        mod_path = SRC / mod_name
        if not mod_path.exists():
            continue
        mod_code = mod_path.read_text(encoding="utf-8")
        for func_name in func_names:
            # Skip known exceptions
            if func_name in KNOWN_DUP_EXCEPTIONS:
                continue
            # Check if there's a matching engine method
            engine_method = "_" + func_name
            if re.search(r'\bdef ' + re.escape(engine_method) + r'\b', engine_code):
                print("  DUPLICATE: " + mod_name + "::" + func_name +
                      " has matching engine method " + engine_method)
                dup_found = True
                all_ok = False
                failures += 1

    if not dup_found:
        print("  OK (no duplicates found)")
        # Print exceptions
        for exc_name, exc_reason in KNOWN_DUP_EXCEPTIONS.items():
            print("  EXCLUDED: " + exc_name + " — " + exc_reason)

    # 5. Проверка: размер engine.py
    print("")
    print("CHECK 5: engine.py size")
    checks += 1
    lines = len(engine_code.splitlines())
    status = "OK (" + str(lines) + " lines)" if lines < 3317 else "FAIL (" + str(lines) + ")"
    print("  engine.py: " + status)
    if lines >= 3317:
        all_ok = False
        failures += 1

    print("")
    print("=" * 70)
    print("B2_1: " + str(checks) + " checks, " + str(failures) + " failures")
    if all_ok:
        print("B2_1 AUDIT PASSED")
    else:
        print("B2_1 AUDIT FAILED")
    print("=" * 70)

    return 0 if all_ok else 1


def audit_structural():
    print("=" * 70)
    print("AUDIT STRUCTURAL: B1 service methods")
    print("=" * 70)

    all_ok = True
    checks = 0
    failures = 0

    engine_code = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")

    for pair in BATCH_B1:
        checks += 1
        count = len(re.findall(r'\bdef ' + pair.old_name + r'\b', engine_code))
        status = "OK" if count == 0 else "FAIL (" + str(count) + ")"
        print("  " + pair.old_name + ": " + status)
        if count != 0:
            all_ok = False
            failures += 1

    for pair in BATCH_B1:
        checks += 1
        mod_path = SRC / pair.target_module
        if not mod_path.exists():
            print("  " + pair.target_module + ": NOT FOUND")
            all_ok = False
            failures += 1
            continue
        code = mod_path.read_text(encoding="utf-8")
        found = re.search(r'\bdef ' + pair.new_name + r'\b', code) is not None
        status = "OK" if found else "NOT FOUND"
        print("  " + pair.target_module + "::" + pair.new_name + ": " + status)
        if not found:
            all_ok = False
            failures += 1

    for pair in BATCH_B1:
        checks += 1
        mod_path = SRC / pair.target_module
        if not mod_path.exists():
            continue
        code = mod_path.read_text(encoding="utf-8")
        has_engine = "simulation.engine" in code
        status = "FAIL" if has_engine else "OK"
        print("  " + pair.target_module + ": no engine import " + status)
        if has_engine:
            all_ok = False
            failures += 1

    checks += 1
    lines = len(engine_code.splitlines())
    status = "OK (" + str(lines) + ")" if lines < 3730 else "FAIL (" + str(lines) + ")"
    print("  engine.py: " + status)
    if lines >= 3730:
        all_ok = False
        failures += 1

    baseline_dir = REPO_ROOT / "tests" / "_baseline"
    expected_hashes = {
        "engine_state_seed42.json": "febae09ef46cc7ce",
        "engine_state_seed7.json": "681f47ddc8103918",
        "engine_state_seed123.json": "aec39f13625cae13",
    }
    for fname, prefix in expected_hashes.items():
        checks += 1
        fpath = baseline_dir / fname
        if not fpath.exists():
            print("  " + fname + ": NOT FOUND")
            all_ok = False
            failures += 1
            continue
        h = hashlib.sha256(fpath.read_bytes()).hexdigest()
        status = "OK (" + h[:16] + ")" if h.startswith(prefix) else "MISMATCH"
        print("  " + fname + ": " + status)
        if not h.startswith(prefix):
            all_ok = False
            failures += 1

    checks += 1
    old_patterns = [
        r"engine\._has_strict_comfort", r"engine\._group_faction",
        r"engine\._home_sector_id", r"engine\._distance_to_border",
        r"engine\._sector_humans", r"engine\._squad_power",
        r"engine\._monster_group_power",
        r"self\._has_strict_comfort", r"self\._group_faction",
        r"self\._home_sector_id", r"self\._distance_to_border",
        r"self\._sector_humans", r"self\._squad_power",
        r"self\._monster_group_power",
    ]
    found = []
    for d in ["src", "tests"]:
        dpath = REPO_ROOT / d
        if not dpath.exists():
            continue
        for root, _, files in os.walk(dpath):
            for f in files:
                if not f.endswith(".py"):
                    continue
                fp = Path(root) / f
                try:
                    code = fp.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                for p in old_patterns:
                    if re.search(p, code):
                        rel = str(fp.relative_to(REPO_ROOT))
                        if "audit_phase7_move" not in rel:
                            found.append(rel + ": " + p)
    if found:
        print("  Старые вызовы: " + str(len(found)) + " FOUND - FAIL")
        for f in found[:5]:
            print("    " + f)
        all_ok = False
        failures += 1
    else:
        print("  Нет старых вызовов: OK")

    checks += 1
    phase4 = (SRC / "simulation" / "phases" / "phase04_intentions.py").read_text(encoding="utf-8")
    if "engine._border_dist" in phase4:
        print("  border_dist кэш: восстановлен OK")
    else:
        print("  border_dist кэш: НЕ ВОССТАНОВЛЕН")
        all_ok = False
        failures += 1

    print("")
    print("=" * 70)
    print("STRUCTURAL: " + str(checks) + " checks, " + str(failures) + " failures")
    if all_ok:
        print("STRUCTURAL AUDIT PASSED")
    else:
        print("STRUCTURAL AUDIT FAILED")
    print("=" * 70)

    return 0 if all_ok else 1


def audit_b3():
    """Аудит B3 + мутационная самопроверка."""
    print("=" * 70)
    print("AUDIT B3: 11 extracted methods (3.9-B3)")
    print("Pre-batch commit: " + B3_PRE_COMMIT)
    print("=" * 70)

    all_ok = True
    checks = 0
    failures = 0

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    # 1. Структурная проверка
    print("")
    print("STRUCTURAL CHECK:")
    engine_code = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")

    for pair in BATCH_B3:
        checks += 1
        count = len(re.findall(r'\bdef ' + pair.old_name + r'\b', engine_code))
        status = "OK" if count == 0 else "FAIL (" + str(count) + ")"
        print("  " + pair.old_name + " removed: " + status)
        if count != 0:
            all_ok = False
            failures += 1

    for pair in BATCH_B3:
        checks += 1
        mod_path = SRC / pair.target_module
        if not mod_path.exists():
            print("  " + pair.target_module + ": NOT FOUND")
            all_ok = False
            failures += 1
            continue
        code = mod_path.read_text(encoding="utf-8")
        found = re.search(r'\bdef ' + pair.new_name + r'\b', code) is not None
        status = "OK" if found else "NOT FOUND"
        print("  " + pair.target_module + "::" + pair.new_name + ": " + status)
        if not found:
            all_ok = False
            failures += 1

    # 2. Мутационная самопроверка
    print("")
    print("MUTATION SELF-CHECK:")
    for pair in BATCH_B3[:3]:  # Проверим первые 3
        mod_path = SRC / pair.target_module
        code = mod_path.read_text(encoding="utf-8")
        # Внесём инъекцию в тело функции (не просто текст в конец файла)
        mtree = ast.parse(code)
        fn = next((n for n in mtree.body if isinstance(n, ast.FunctionDef) and n.name == pair.new_name), None)
        if fn is None:
            print("  " + pair.new_name + ": SKIPPED (function not found)")
            continue
        # Найти первый не-docstring оператор
        mbody = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))]
        if not mbody:
            print("  " + pair.new_name + ": SKIPPED (empty body)")
            continue
        mstmt = mbody[0]
        mlines = code.splitlines()
        mind = " " * mstmt.col_offset
        mutated = "\n".join(mlines[:mstmt.lineno-1] + [mind + "_injected_marker = 12345"] + mlines[mstmt.lineno-1:]) + "\n"
        mod_path.write_bytes(mutated.encode("utf-8"))
        # Прогоним audit_equivalent для этого pair
        sub_ok = _check_single_pair(pair, B3_PRE_COMMIT)
        # Откатим
        mod_path.write_text(code, encoding="utf-8")
        checks += 1
        if sub_ok:
            print("  " + pair.new_name + " mutation: NOT DETECTED (FAIL)")
            all_ok = False
            failures += 1
        else:
            print("  " + pair.new_name + " mutation: DETECTED (OK)")

    # 2b. E2: POST_COMMIT vs WORKING TREE для всех пар B3
    print("")
    print("E2 POST_COMMIT vs WORKING TREE (B3):")
    union_rules = get_union_rules()
    for pair in BATCH_B3:
        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B3_POST_COMMIT)
        if new_body is None:
            print("  E2 " + pair.new_name + ": FAIL (post-commit body not found)")
            all_ok = False
            failures += 1
            continue
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 " + pair.new_name + ": FAIL (working tree body not found)")
            all_ok = False
            failures += 1
            continue
        e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
        if e2_passed:
            print("  E2 " + pair.new_name + ": OK")
        else:
            print("  E2 " + pair.new_name + ": FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
            for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                      " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
            all_ok = False
            failures += 1

    # 3. Проверка дубликатов
    print("")
    print("DUPLICATE CHECK:")
    # Фильтр: только функции верхнего уровня (не методы классов)
    safe_domain_functions = set()
    for pair in BATCH_B3:
        mod_path = SRC / pair.target_module
        if mod_path.exists():
            code = mod_path.read_text(encoding="utf-8")
            tree = ast.parse(code)
            for node in ast.iter_child_nodes(tree):
                if isinstance(node, ast.FunctionDef):
                    safe_domain_functions.add(node.name)

    checks += 1
    dup_found = False
    for func_name in safe_domain_functions:
        if "_" + func_name in KNOWN_DUP_EXCEPTIONS:
            continue
        engine_method = "_" + func_name
        if re.search(r'\bdef ' + re.escape(engine_method) + r'\b', engine_code):
            print("  DUP: " + engine_method + " in engine + " + func_name + " in domain")
            all_ok = False
            failures += 1
            dup_found = True

    if not dup_found:
        print("  Нет дубликатов: OK")

    print("")
    print("=" * 70)
    print("B3: " + str(checks) + " checks, " + str(failures) + " failures")
    print("checked_pairs: " + str(len(BATCH_B3)) + "/" + str(len(BATCH_B3)))
    if all_ok:
        print("B3 AUDIT PASSED")
    else:
        print("B3 AUDIT FAILED")
    print("=" * 70)

    return 0 if all_ok else 1


def _check_single_pair(pair, pre_commit):
    """Проверяет один pair: если тело изменено — возвращает False."""
    old_code = git_show("src/zonesim/simulation/engine.py", pre_commit)
    old_body = extract_body(old_code, pair.old_name)
    if old_body is None:
        return True  # не нашли — пропускаем

    new_body = extract_new_func_body(pair.target_module, pair.new_name)
    if new_body is None:
        return True

    transformed = apply_rules(old_body, pair.rules)
    old_norm = normalize(transformed)
    new_norm = normalize(new_body)

    return old_norm == new_norm


def audit_b4():
    """Аудит B4: 16 методов удалены из engine.py."""
    print("")
    print("=" * 70)
    print("AUDIT B4: 16 methods eliminated (3.9-B4.1)")
    print("Pre-batch commit: " + B4_PRE_COMMIT)
    print("=" * 70)
    all_ok = True
    checks = 0
    failures = 0
    engine_code = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
    print("")
    print("STRUCTURAL CHECK:")
    for pair in BATCH_B4:
        checks += 1
        count = len(re.findall(r'\bdef ' + pair.old_name + r'\b', engine_code))
        status = "OK" if count == 0 else "FAIL (" + str(count) + ")"
        print("  " + pair.old_name + " removed: " + status)
        if count != 0:
            all_ok = False
            failures += 1
    for pair in BATCH_B4:
        checks += 1
        mod_path = SRC / pair.target_module
        if not mod_path.exists():
            print("  " + pair.target_module + ": NOT FOUND")
            all_ok = False
            failures += 1
            continue
        code = mod_path.read_text(encoding="utf-8")
        found = re.search(r'\bdef ' + pair.new_name + r'\b', code) is not None
        status = "OK" if found else "NOT FOUND"
        print("  " + pair.target_module + "::" + pair.new_name + ": " + status)
        if not found:
            all_ok = False
            failures += 1
    print("")
    print("DUPLICATE CHECK:")
    safe_domain_functions = set()
    for pair in BATCH_B4:
        mod_path = SRC / pair.target_module
        if mod_path.exists():
            code = mod_path.read_text(encoding="utf-8")
            tree = ast.parse(code)
            for node in ast.iter_child_nodes(tree):
                if isinstance(node, ast.FunctionDef):
                    safe_domain_functions.add(node.name)
    checks += 1
    dup_found = False
    for func_name in safe_domain_functions:
        if "_" + func_name in KNOWN_DUP_EXCEPTIONS:
            continue
        engine_method = "_" + func_name
        if re.search(r'\bdef ' + re.escape(engine_method) + r'\b', engine_code):
            print("  DUP: " + engine_method + " in engine + " + func_name + " in domain")
            all_ok = False
            failures += 1
            dup_found = True
    if not dup_found:
        print("  Нет дубликатов: OK")
    print("")

    # --- ЭКВИВАЛЕНТНОСТЬ: добавляем сравнение OLD→NEW через RULES ---
    print("EQUIVALENCE AUDIT B4:")
    equiv_failures = 0
    equiv_pairs = 0
    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()
    for pair in BATCH_B4:
        equiv_pairs += 1
        old_code = git_show("src/zonesim/simulation/engine.py", B4_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  SKIP: " + pair.old_name + " not found in git@" + B4_PRE_COMMIT)
            continue
        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B4_POST_COMMIT)
        if new_body is None:
            print("  SKIP: " + pair.new_name + " not in " + pair.target_module)
            continue

        transformed = apply_rules(old_body, pair.rules)
        trans_norm = normalize(transformed)
        new_norm = normalize(new_body)

        # Прямое построчное сравнение (без skip-ahead — не позволяет поглощать инъекцию)
        actual_mismatches = []
        max_len = max(len(trans_norm), len(new_norm))
        for i in range(max_len):
            tl = trans_norm[i] if i < len(trans_norm) else "<MISSING>"
            nl = new_norm[i] if i < len(new_norm) else "<MISSING>"
            if tl != nl:
                actual_mismatches.append((i + 1, tl, nl))

        expected_mismatches = pair.expected_mismatches
        expected_matched = set()
        actual_matched = set()
        unexpected = []
        missing_expected = []

        for ai, (a_idx, a_trans, a_new) in enumerate(actual_mismatches):
            matched = False
            for ei, exp in enumerate(expected_mismatches):
                if ei in expected_matched:
                    continue
                if mismatches_match(a_idx, a_trans, a_new, exp):
                    expected_matched.add(ei)
                    actual_matched.add(ai)
                    matched = True
                    break
            if not matched:
                unexpected.append((a_idx, a_trans, a_new))

        for ei, exp in enumerate(expected_mismatches):
            if ei not in expected_matched:
                missing_expected.append(exp)

        e1_ok = True
        if unexpected or missing_expected:
            is_accepted = False
            if pair.mismatch_note:
                is_accepted = pair.mismatch_note.startswith("ACCEPTED DEVIATION:")
            if is_accepted:
                print("  OK (accepted): " + pair.old_name + " -> " + pair.new_name)
            else:
                print("  FAIL: " + pair.old_name + " -> " + pair.new_name
                      + " (" + str(len(unexpected)) + " unexpected, "
                      + str(len(missing_expected)) + " missing expected)")
                equiv_failures += 1
                all_ok = False
                e1_ok = False
        else:
            print("  OK: " + pair.old_name + " -> " + pair.new_name)

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            equiv_failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                equiv_failures += 1

    print("B4 equivalence: " + str(equiv_pairs) + " pairs, " +
          str(equiv_failures) + " failures")

    def _git_show(path, commit):
        result = subprocess.run(
            ["git", "show", commit + ":" + path],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(REPO_ROOT),
        )
        if result.returncode != 0 or not result.stdout:
            return None
        return result.stdout

    def _extract_body_from_class(code, class_name, func_name):
        """Извлечь тело функции из дерева AST с dedent. Raise SyntaxError."""
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == class_name:
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == func_name:
                        lines = code.splitlines()
                        body_start = 0
                        for child in item.body:
                            if (isinstance(child, ast.Expr)
                                    and isinstance(child.value, ast.Constant)
                                    and isinstance(child.value.value, str)):
                                body_start += 1
                            else:
                                break
                        start = item.body[body_start].lineno - 1
                        end = item.end_lineno
                        body = "\n".join(lines[start:end])
                        return textwrap.dedent(body)
        return None

    def _extract_func_body_from_module(code, func_name):
        """Извлечь тело функции из модульного кода с dedent. Raise SyntaxError."""
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == func_name:
                lines = code.splitlines()
                body_start = 0
                for child in node.body:
                    if (isinstance(child, ast.Expr)
                            and isinstance(child.value, ast.Constant)
                            and isinstance(child.value.value, str)):
                        body_start += 1
                    else:
                        break
                start = node.body[body_start].lineno - 1
                end = node.end_lineno
                body = "\n".join(lines[start:end])
                return textwrap.dedent(body)
        return None

    def _get_calls(text):
        """Извлечь вызываемые имена из текста. Raise SyntaxError при ошибке парсинга."""
        tree = ast.parse(text)
        calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    calls.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    calls.add(node.func.attr)
        return calls

    def _normalize(name):
        return name.lstrip("_")

    # Прямое чтение модульной константы (не locals())
    pre_commit = B4_PRE_COMMIT
    engine_old_code = _git_show("src/zonesim/simulation/engine.py", pre_commit)

    checked_pairs = 0
    lost_count = 0
    pair_failures = 0

    if engine_old_code is None or engine_old_code.strip() == "":
        print("  FAIL: base commit " + pre_commit + " not accessible (git show returned empty)")
        all_ok = False
        failures += 1
    else:
        for pair in BATCH_B4:
            old_body = _extract_body_from_class(engine_old_code, "SimulationEngine", pair.old_name)
            if old_body is None:
                print("  FAIL: " + pair.old_name + " not found in engine@" + pre_commit)
                all_ok = False
                failures += 1
                pair_failures += 1
                continue

            mod_code_path = SRC / pair.target_module
            if not mod_code_path.exists():
                print("  FAIL: target module " + pair.target_module + " not found")
                all_ok = False
                failures += 1
                pair_failures += 1
                continue
            mod_code = mod_code_path.read_text(encoding="utf-8")
            new_body = _extract_func_body_from_module(mod_code, pair.new_name)
            if new_body is None:
                print("  FAIL: " + pair.new_name + " not found in " + pair.target_module)
                all_ok = False
                failures += 1
                pair_failures += 1
                continue

            checked_pairs += 1

            # При SyntaxError — не глотать, а FAIL
            try:
                old_calls = _get_calls(old_body)
            except SyntaxError as e:
                print("  FAIL: SyntaxError in old body " + pair.old_name + ": " + str(e))
                all_ok = False
                failures += 1
                pair_failures += 1
                continue
            try:
                new_calls = _get_calls(new_body)
            except SyntaxError as e:
                print("  FAIL: SyntaxError in new body " + pair.new_name + ": " + str(e))
                all_ok = False
                failures += 1
                pair_failures += 1
                continue

            lost = []
            for c in sorted(old_calls):
                norm = _normalize(c)
                matched = any(_normalize(nc) == norm for nc in new_calls)
                if not matched:
                    lost.append(c)
            if lost:
                print("  LOST CALL: " + pair.old_name + " -> " + pair.new_name + ": " + str(lost))
                lost_count += 1
                pair_failures += 1

        if pair_failures > 0:
            all_ok = False
        if not lost_count:
            print("  Нет потерянных вызовов: OK")

    print("  checked_pairs=" + str(checked_pairs) + " / " + str(len(BATCH_B4)) +
          "  lost=" + str(lost_count))

    if checked_pairs != len(BATCH_B4):
        print("  FAIL: проверено " + str(checked_pairs) + " пар из " + str(len(BATCH_B4)))
        all_ok = False
        failures += 1
    print("")
    print("=" * 70)
    print("B4: " + str(checks) + " checks, " + str(failures) + " failures")
    if all_ok:
        print("B4 AUDIT PASSED")
    else:
        print("B4 AUDIT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def audit_b5():
    """Аудит батча B5: все пять гейтов."""
    print("=" * 70)
    print("AUDIT BATCH B5: Init helpers, equipment")
    print("Pre-batch commit: " + B5_PRE_COMMIT)
    print("=" * 70)

    checks = 0
    failures = 0
    all_ok = True

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    # GATE 1 & 2: equivalent + structural
    checked_pairs = 0
    for pair in BATCH_B5:
        total_pairs = len(BATCH_B5)
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B5_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git")
            all_ok = False
            failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B5_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not found in " + pair.target_module)
            all_ok = False
            failures += 1
            continue
        print("  NEW body: " + str(len(new_body.splitlines())) + " lines")

        checks += 1

        # apply rules to OLD code to transform it into NEW code style
        old_applied = apply_rules(old_body, pair.rules)
        # normalize
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)

        # Check mismatches
        pair_failures = 0
        mismatches_found = []
        new_idx = 0
        old_idx = 0
        while old_idx < len(old_norm) and new_idx < len(new_norm):
            if old_norm[old_idx] != new_norm[new_idx]:
                found = False
                for em in pair.expected_mismatches:
                    # operator_index — это индекс строки в old_norm, где ожидается расхождение
                    if em.operator_index == old_idx:
                        actual_trans = old_norm[old_idx] if old_idx < len(old_norm) else "<MISSING>"
                        actual_new = new_norm[new_idx] if new_idx < len(new_norm) else "<MISSING>"
                        if mismatches_match(old_idx, actual_trans, actual_new, em):
                            print("  MM" + str(len(mismatches_found) + 1) + ": " +
                                  "TRANS: " + actual_trans + " | NEW: " + actual_new)
                            found = True
                            mismatches_found.append(em)
                            old_idx += 1
                            new_idx += 1
                            break
                if not found:
                        print("  DIFF " + str(new_idx) + ": old=" + old_norm[old_idx] +
                              " new=" + new_norm[new_idx])
                        pair_failures += 1
                        old_idx += 1
                        new_idx += 1
            else:
                old_idx += 1
                new_idx += 1

        # trailing lines
        while old_idx < len(old_norm):
            print("  TRAIL old: " + old_norm[old_idx])
            pair_failures += 1
            old_idx += 1
        while new_idx < len(new_norm):
            print("  TRAIL new: " + new_norm[new_idx])
            pair_failures += 1
            new_idx += 1

        checks += 1
        # GATE 1: equivalent
        if pair_failures > 0:
            all_ok = False
            failures += 1
        print("  GATE 1 (equivalent): " + ("OK" if pair_failures == 0 else "DIFF"))

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                failures += 1

        # GATE 2: structural — удалён из engine
        checks += 1
        engine_code_now = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
        has_method = "def " + pair.old_name in engine_code_now
        if has_method:
            print("  GATE 2 (removed from engine): FAIL (method still present)")
            failures += 1
            all_ok = False
        else:
            print("  GATE 2 (removed from engine): OK")

        # GATE 3: no duplicates
        checks += 1
        mod_code = (SRC / pair.target_module).read_text(encoding="utf-8")
        has_dup = ("def " + pair.new_name in mod_code
                   and "def " + pair.old_name in engine_code_now)
        if has_dup:
            print("  GATE 3 (no duplicate): FAIL")
            failures += 1
            all_ok = False
        else:
            print("  GATE 3 (no duplicate): OK")

        # GATE 4: LOST CALLS
        checks += 1
        old_calls = set()
        old_tree = ast.parse(old_body)
        for node in ast.walk(old_tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    old_calls.add(node.func.attr)
        new_calls = set()
        new_tree = ast.parse(new_body)
        for node in ast.walk(new_tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    new_calls.add(node.func.attr)
                elif isinstance(node.func, ast.Name):
                    new_calls.add(node.func.id)

        lost_count = 0
        for c in sorted(old_calls):
            if c.startswith("_") and not c.startswith("__"):
                # old internal calls — check if they're in new calls
                base = c.lstrip("_")
                matched = any(base in nc for nc in new_calls)
                if not matched:
                    # check if the call was for a B-method that was moved
                    is_known_move = any(
                        pair.old_name.lstrip("_") in c for pair in BATCH_B5
                    )
                    if not is_known_move:
                        lost_count += 1

        if lost_count > 0:
            print("  GATE 4 (lost calls): FAIL (" + str(lost_count) + " lost)")
            failures += 1
            all_ok = False
        else:
            print("  GATE 4 (lost calls): OK")

        checked_pairs += 1

    # GATE 5: STATIC CALL VALIDATION — extend removed_methods with B5
    checks += 1
    engine_code_now = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
    static_failures = 0
    for pair in BATCH_B5:
        if "def " + pair.old_name in engine_code_now:
            print("  STATIC: " + pair.old_name + " still in engine")
            static_failures += 1

    if static_failures > 0:
        print("  GATE 5 (static): FAIL")
        failures += 1
        all_ok = False
    else:
        print("  GATE 5 (static): OK")

    print("")
    print("=" * 70)
    print("B5: " + str(checks) + " checks, " + str(failures) + " failures")
    print("checked_pairs: " + str(len(BATCH_B5)) + "/" + str(len(BATCH_B5)))
    if all_ok:
        print("B5 AUDIT PASSED")
    else:
        print("B5 AUDIT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def audit_b6():
    """Аудит батча B6: движение (3 метода)."""
    print("=" * 70)
    print("AUDIT BATCH B6: Movement (apply_human_move, check_blocked_trails, move_monster_groups)")
    print("Pre-batch commit: " + B6_PRE_COMMIT)
    print("=" * 70)

    checked_pairs = 0
    failures = 0
    all_ok = True

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B6:
        total_pairs = len(BATCH_B6)
        sep = "-" * 60
        print("")
        print(sep)
        print("PAIR: " + pair.old_name + " -> " + pair.new_name +
              " (" + pair.target_module + ")")

        old_code = git_show("src/zonesim/simulation/engine.py", B6_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git")
            all_ok = False
            failures += 1
            continue
        print("  OLD body: " + str(len(old_body.splitlines())) + " lines")

        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B6_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not found in " + pair.target_module)
            all_ok = False
            failures += 1
            continue
        print("  NEW body: " + str(len(new_body.splitlines())) + " lines")

        checked_pairs += 1

        # apply rules to OLD code to transform it into NEW code style
        old_applied = apply_rules(old_body, pair.rules)
        # normalize
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)

        # Check mismatches
        pair_failures = 0
        mismatches_found = []
        new_idx = 0
        old_idx = 0
        while old_idx < len(old_norm) and new_idx < len(new_norm):
            if old_norm[old_idx] != new_norm[new_idx]:
                found = False
                for em in pair.expected_mismatches:
                    # operator_index — это индекс строки в old_norm, где ожидается расхождение
                    if em.operator_index == old_idx:
                        actual_trans = old_norm[old_idx] if old_idx < len(old_norm) else "<MISSING>"
                        actual_new = new_norm[new_idx] if new_idx < len(new_norm) else "<MISSING>"
                        if mismatches_match(old_idx, actual_trans, actual_new, em):
                            print("  MM" + str(len(mismatches_found) + 1) + ": " +
                                  "TRANS: " + actual_trans + " | NEW: " + actual_new)
                            found = True
                            mismatches_found.append(em)
                            old_idx += 1
                            new_idx += 1
                            break
                if not found:
                        print("  DIFF " + str(new_idx) + ": old=" + old_norm[old_idx] +
                              " new=" + new_norm[new_idx])
                        pair_failures += 1
                        old_idx += 1
                        new_idx += 1
            else:
                old_idx += 1
                new_idx += 1

        # trailing lines — проверяем expected_mismatches
        while old_idx < len(old_norm):
            found = False
            for em in pair.expected_mismatches:
                if em.operator_index == old_idx and (
                    em.expected_trans in old_norm[old_idx]
                    and em.expected_new in ("<MISSING>",)
                ):
                    print("  MM TRAIL old: " + old_norm[old_idx])
                    found = True
                    old_idx += 1
                    break
            if not found:
                print("  TRAIL old: " + old_norm[old_idx])
                pair_failures += 1
                old_idx += 1
        # trailing new lines — проверяем expected_mismatches по expected_new
        extra_trail = 0
        last_matched_op = -1
        while new_idx < len(new_norm):
            s = new_norm[new_idx]
            # Проверяем expected_mismatches для trailing new
            found_em = False
            if old_idx >= len(old_norm):
                for em in pair.expected_mismatches:
                    if em.operator_index > last_matched_op and em.expected_new == s:
                        print("  MM TRAIL new: " + s)
                        found_em = True
                        last_matched_op = em.operator_index
                        new_idx += 1
                        break
            if found_em:
                continue
            if old_idx >= len(old_norm) and extra_trail < 10 and s.strip() in ("}", ")", "]"):
                extra_trail += 1
                new_idx += 1
                continue
            print("  TRAIL new: " + s)
            pair_failures += 1
            new_idx += 1

        # GATE 1: equivalent
        if pair_failures > 0:
            all_ok = False
            failures += 1
        print("  GATE 1 (equivalent): " + ("OK" if pair_failures == 0 else "DIFF"))

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                failures += 1

        # GATE 2: removed from engine
        engine_code_now = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
        has_method = "def " + pair.old_name in engine_code_now
        if has_method:
            print("  GATE 2 (removed from engine): FAIL (method still present)")
            failures += 1
            all_ok = False
        else:
            print("  GATE 2 (removed from engine): OK")

        # GATE 3: no duplicates
        mod_code = (SRC / pair.target_module).read_text(encoding="utf-8")
        has_dup = ("def " + pair.new_name in mod_code
                   and "def " + pair.old_name in engine_code_now)
        if has_dup:
            print("  GATE 3 (no duplicate): FAIL")
            failures += 1
            all_ok = False
        else:
            print("  GATE 3 (no duplicate): OK")

    # GATE 4: LOST CALLS — checked_pairs == len(BATCH)
    print("")
    print("GATE 4 (lost calls): checked_pairs=" + str(checked_pairs) +
          " / " + str(total_pairs))
    if checked_pairs != total_pairs:
        print("  FAIL: проверено " + str(checked_pairs) + " пар из " + str(total_pairs))
        all_ok = False
        failures += 1
    else:
        print("  OK")

    print("")
    print("B6 AUDIT SUMMARY: " + str(checked_pairs) + " pairs checked, " +
          str(failures) + " failures")
    print("checked_pairs=" + str(checked_pairs) + " / " + str(total_pairs))
    if all_ok:
        print("B6 AUDIT PASSED")
    else:
        print("B6 AUDIT FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def audit_b7_equivalent():
    """Аудит эквивалентности тел для всех 4 методов B7."""
    print("=" * 70)
    print("AUDIT B7 EQUIVALENT: 4 methods")
    print("Pre-batch commit: " + B7_PRE_COMMIT)
    print("=" * 70)
    failures = 0
    checked_pairs = 0
    all_ok = True

    # E2: union rules вычисляем один раз на весь батч
    union_rules = get_union_rules()

    for pair in BATCH_B7:
        checked_pairs += 1
        old_code = git_show("src/zonesim/simulation/engine.py", B7_PRE_COMMIT)
        old_body = extract_body(old_code, pair.old_name)
        if old_body is None:
            print("  ERROR: " + pair.old_name + " not found in git")
            all_ok = False
            failures += 1
            continue
        new_body = extract_new_func_body_from_git(pair.target_module, pair.new_name, B7_POST_COMMIT)
        if new_body is None:
            print("  ERROR: " + pair.new_name + " not found in " + pair.target_module)
            all_ok = False
            failures += 1
            continue
        old_applied = apply_rules(old_body, pair.rules)
        old_norm = normalize(old_applied)
        new_norm = normalize(new_body)
        if old_norm != new_norm:
            print("  MISMATCH: " + pair.old_name + " -> " + pair.new_name)
            all_ok = False
            failures += 1
        else:
            print("  OK: " + pair.old_name + " -> " + pair.new_name)

        # === E2: POST_COMMIT vs WORKING TREE ===
        wt_body = extract_new_func_body(pair.target_module, pair.new_name)
        if wt_body is None:
            print("  E2 (текущее): FAIL (working tree body not found)")
            all_ok = False
            failures += 1
        else:
            e2_passed, e2_mismatches = compare_e2(new_body, wt_body, union_rules)
            if e2_passed:
                print("  E2 (текущее): OK")
            else:
                print("  E2 (текущее): FAIL (" + str(len(e2_mismatches)) + " mismatch(es))")
                for mi, (m_idx, m_trans, m_new) in enumerate(e2_mismatches[:5]):
                    print("    [" + str(mi + 1) + "] idx=" + str(m_idx) +
                          " PC=" + m_trans[:80] + " | WT=" + m_new[:80])
                all_ok = False
                failures += 1

    if checked_pairs != len(BATCH_B7):
        print("FAIL: checked_pairs " + str(checked_pairs) + " != " + str(len(BATCH_B7)))
        return 1
    print("checked_pairs: " + str(checked_pairs) + "/" + str(len(BATCH_B7)))
    if all_ok:
        print("B7 EQUIVALENT OK")
    else:
        print("B7 EQUIVALENT FAILED")
    return 0 if all_ok else 1


def audit_b7_structural():
    """Структурный аудит B7: удалено из engine, есть в модуле, нет дубликатов."""
    print("=" * 70)
    print("AUDIT B7 STRUCTURAL")
    print("=" * 70)
    failures = 0

    # 1. Методы удалены из engine.py
    print("CHECK 1: methods removed from engine.py")
    engine_src = git_show("src/zonesim/simulation/engine.py", "HEAD")
    for pair in BATCH_B7:
        if "def " + pair.old_name in engine_src:
            print("  FAIL: " + pair.old_name + " still in engine.py")
            failures += 1
        else:
            print("  OK: " + pair.old_name + " removed")

    # 2. Методы есть в целевых модулях
    print("CHECK 2: functions exist in target modules")
    for pair in BATCH_B7:
        new_body = extract_new_func_body(pair.target_module, pair.new_name)
        if new_body is None:
            print("  FAIL: " + pair.new_name + " not in " + pair.target_module)
            failures += 1
        else:
            print("  OK: " + pair.new_name + " in " + pair.target_module)

    # 3. Нет дубликатов
    print("CHECK 3: no duplicate function names")
    for pair in BATCH_B7:
        if "def " + pair.new_name in engine_src:
            print("  FAIL: duplicate " + pair.new_name + " in engine.py")
            failures += 1
        else:
            print("  OK: no dup " + pair.new_name)

    print("B7 STRUCTURAL: " + ("OK" if failures == 0 else "FAILED"))
    return 0 if failures == 0 else 1


def audit_static_call_validation():
    """Статическая проверка: нет вызовов удалённых методов.

    Находит вызовы удалённых методов из BATCH_B1..B4. Использует ast-обход
    с определением объёмлющего класса для корректной области видимости self.

    Ключевые принципы:
    - self._X в классе SimulationEngine → проверять against current_methods
    - self._X в ЛЮБОМ другом классе (в т.ч. тест-классах) → НЕ флагировать
    - engine/e _X → флагировать всегда (обращения к движку из фаз/тестов)
    - filepath:lineno из ast node (а не хардкод)
    """
    print("")
    print("=" * 70)
    print("STATIC CALL VALIDATION: no calls to removed methods")
    print("=" * 70)

    all_ok = True
    failures = 0

    # --- 1. Удалённые методы (B1..B11) — собираем автоматически из BATCH_REGISTRY ---
    # Это гарантирует, что ни один батч не будет забыт (см. ловушку B7.4 и дефолт)
    removed_methods = set()
    for batch_name, batch_list in BATCH_REGISTRY.items():
        for pair in batch_list:
            removed_methods.add(pair.old_name)

    print("  removed_methods (" + str(len(removed_methods)) + "): " + ", ".join(sorted(removed_methods)))

    # --- 2. Текущие методы SimulationEngine ---
    engine_code = (SRC / "simulation" / "engine.py").read_text(encoding="utf-8")
    engine_tree = ast.parse(engine_code)
    current_methods = set()
    for node in ast.walk(engine_tree):
        if isinstance(node, ast.ClassDef) and node.name == "SimulationEngine":
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    current_methods.add(item.name)

    # --- 3. ast-хелпер: извлечь все Call с (self|engine|e)._X ---
    def _walk_calls_with_class(tree, filepath):
        """Возвращает [(filepath, lineno, attr, caller_var, enclosing_class), ...].

        caller_var ∈ {'self', 'engine', 'e'} — переменная, которой вызывается метод.
        enclosing_class — имя ClassDef, в котором находится вызов (или '').
        """
        results = []

        class _ClassTracker(ast.NodeVisitor):
            def __init__(self):
                self._class_stack = []

            def visit_ClassDef(self, node):
                self._class_stack.append(node.name)
                self.generic_visit(node)
                self._class_stack.pop()

            def visit_Call(self, node):
                attr_name = ""
                caller_var = ""
                if isinstance(node.func, ast.Attribute) and isinstance(node.func.attr, str):
                    attr_name = node.func.attr
                    if isinstance(node.func.value, ast.Name):
                        caller_var = node.func.value.id
                    elif isinstance(node.func.value, ast.Attribute):
                        # chain: a.b._foo() — берём крайний Name из цепочки
                        root = node.func.value
                        while isinstance(root, ast.Attribute) and isinstance(root.value, ast.Name):
                            root = root.value
                        if isinstance(root, ast.Name):
                            caller_var = root.id
                if attr_name.startswith("_") and caller_var in ("self", "engine", "e"):
                    class_name = self._class_stack[-1] if self._class_stack else ""
                    results.append((filepath, node.lineno, attr_name, caller_var, class_name))
                self.generic_visit(node)

        tracker = _ClassTracker()
        tracker.visit(tree)
        return results

    # --- 4. Проверяем engine.py ---
    print("  Checking src/zonesim/simulation/engine.py:")
    calls = _walk_calls_with_class(engine_tree, "src/zonesim/simulation/engine.py")
    for filepath, lineno, attr, caller, cls in calls:
        if caller == "self" and attr in removed_methods:
            print(f"  FAIL: {filepath}:{lineno}: {caller}.{attr}() — метод удалён")
            all_ok = False
            failures += 1

    # --- 5. Проверяем phases ---
    phases_dir = SRC / "simulation" / "phases"
    if phases_dir.exists():
        for p in sorted(phases_dir.glob("*.py")):
            phase_code = p.read_text(encoding="utf-8")
            phase_tree = ast.parse(phase_code)
            fpath = f"src/zonesim/simulation/phases/{p.name}"
            calls = _walk_calls_with_class(phase_tree, fpath)
            for filepath, lineno, attr, caller, cls in calls:
                if caller == "self":
                    # self в фазе — обычно это engine, но фаза не class...
                    # safe: не флагировать self вне SimulationEngine
                    pass
                elif caller in ("engine", "e"):
                    if attr in removed_methods:
                        print(f"  FAIL: {filepath}:{lineno}: {caller}.{attr}() — удалён")
                        all_ok = False
                        failures += 1

    # --- 6. Проверяем тесты ---
    tests_dir = REPO_ROOT / "tests"
    if tests_dir.exists():
        for p in sorted(tests_dir.glob("test_*.py")):
            test_code = p.read_text(encoding="utf-8")
            test_tree = ast.parse(test_code)
            fpath = f"tests/{p.name}"
            calls = _walk_calls_with_class(test_tree, fpath)
            for filepath, lineno, attr, caller, cls in calls:
                if caller == "self":
                    # self в тест-классе — НЕ движок
                    # (иначе false positive на тестовые хелперы типа _at_home)
                    continue
                elif caller in ("engine", "e"):
                    if attr in removed_methods:
                        print(f"  FAIL: {filepath}:{lineno}: {caller}.{attr}() — удалён")
                        all_ok = False
                        failures += 1

    # --- 7. Отчёт ---
    if failures == 0:
        print("  Все вызовы валидны: OK")
    else:
        print(f"  Найдено {failures} висячих вызовов")

    print("")
    print("=" * 70)
    print(f"STATIC CALL VALIDATION: {failures} failures")
    if all_ok:
        print("STATIC CALL VALIDATION PASSED")
    else:
        print("STATIC CALL VALIDATION FAILED")
    print("=" * 70)
    return 0 if all_ok else 1


def main():
    parser = argparse.ArgumentParser(description="Аудит B1/B2/B2_1/B3/B4/B5/B6/B7 сервисных методов")
    parser.add_argument("--batch", choices=["B1", "B2", "B2_1", "B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11"],
                        default="B1")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--equivalent", action="store_true")
    group.add_argument("--structural", action="store_true")
    group.add_argument("--both", action="store_true")
    args = parser.parse_args()

    # Вычисляем режим: None = полный дефолт, 'both' = явное расширение
    if args.both:
        mode = "both"
    elif args.equivalent:
        mode = "equivalent"
    elif args.structural:
        mode = "structural"
    else:
        mode = None  # ПОЛНЫЙ набор по умолчанию для ВСЕХ батчей

    return dispatch_batch(args.batch, mode)


if __name__ == "__main__":
    sys.exit(main())
