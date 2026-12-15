"""Исследование аномалий и безопасная тропа. Основано на §12.3 ТЗ."""

from __future__ import annotations

from zonesim.anomalies.core import Anomaly, AnomalyStatus, AnomalyType
from zonesim.world.entity import HumanNPC
from zonesim.knowledge.fact import KnowledgeBase, KnowledgeType
from zonesim.needs.sleep import update_stamina, STAMINA_COST_RESEARCH
from zonesim.needs.artifact import give_artifact
from zonesim.combat.results import set_unconscious_or_dead


def calculate_research_success(
    researcher_attentiveness: int,
    anomaly_type: AnomalyType,
    prior_knowledge: bool = False,
    rng_value: float = 0.5,
) -> str:
    """
    Результат исследования аномалии.
    Возвращает: 'position_type_found', 'artifact_found', 'safe_path_found',
               'damage_taken', 'no_new_info'
    """
    base_difficulty = {
        AnomalyType.SUBTLE: 60,
        AnomalyType.VISIBLE: 40,
        AnomalyType.LARGE: 25,
    }
    difficulty = base_difficulty.get(anomaly_type, 50)

    if prior_knowledge:
        difficulty -= 15

    # Шанс успеха зависит от внимательности
    p_success = researcher_attentiveness - difficulty
    p_success = max(5, min(p_success, 90))

    roll = rng_value * 100

    if roll < p_success * 0.3:
        # Критический успех
        if anomaly_type == AnomalyType.LARGE and rng_value < 0.3:
            return "safe_path_found"
        return "artifact_found"
    elif roll < p_success:
        return "position_type_found"
    elif roll < p_success + 10:
        return "damage_taken"
    else:
        return "no_new_info"


def research_anomaly(
    npc: HumanNPC,
    anomaly: Anomaly,
    hour: int,
    rng_value: float = 0.5,
    prior_anomaly_knowledge: bool = False,
) -> dict:
    """
    Выполняет исследование аномалии одним NPC.
    """
    result = calculate_research_success(
        researcher_attentiveness=npc.attentiveness,
        anomaly_type=anomaly.anomaly_type,
        prior_knowledge=prior_anomaly_knowledge,
        rng_value=rng_value,
    )

    outcomes: dict = {
        "result": result,
        "npc_id": npc.id,
        "sector_id": npc.sector_id,
        "anomaly_id": anomaly.id,
        "hour": hour,
    }

    if result == "position_type_found":
        outcomes["knowledge"] = {
            "type": "anomaly_location",
            "anomaly_id": anomaly.id,
            "sector_id": npc.sector_id,
            "anomaly_type": anomaly.anomaly_type.value,
            "stability": anomaly.stability,
        }

    elif result == "safe_path_found":
        outcomes["knowledge"] = {
            "type": "safe_path",
            "anomaly_id": anomaly.id,
            "sector_id": npc.sector_id,
        }
        anomaly.safe_path = True

    elif result == "artifact_found":
        outcomes["knowledge"] = {
            "type": "artifact_present",
            "anomaly_id": anomaly.id,
            "sector_id": npc.sector_id,
        }

    elif result == "damage_taken":
        damage = int((anomaly.damage_min + anomaly.damage_max) * rng_value)
        outcomes["damage"] = damage
        outcomes["damage_taken"] = True

    return outcomes


def research_sector_for_anomalies(
    npc: HumanNPC,
    anomalies_in_sector: list,
    hour: int,
    rng_value: float = 0.5,
    prior_sector_researched: bool = False,
) -> list[dict]:
    """
    Исследует сектор на наличие аномалий.
    Возвращает список найденных аномалий.
    """
    findings = []

    for anomaly in anomalies_in_sector:
        # Шанс обнаружения зависит от внимательности и concealment
        detect_chance = 50 + npc.attentiveness - anomaly.concealment
        detect_chance = max(5, min(detect_chance, 90))

        if prior_sector_researched:
            detect_chance += 10

        if rng_value * 100 < detect_chance:
            findings.append({
                "anomaly_id": anomaly.id,
                "anomaly_type": anomaly.anomaly_type.value,
                "concealment": anomaly.concealment,
                "discovered": True,
                "hour": hour,
            })

    return findings


def research_tick(state, npc, hour):
    """Исследование известной аномалии — основное действие часа (§12.3)."""
    kb = state.knowledge_bases.setdefault(npc.id, KnowledgeBase())
    known = [f for f in kb.get_facts(KnowledgeType.ANOMALY)
             if f.payload.get("sector_id") == npc.sector_id]
    known_ids = {f.subject_id for f in known}

    target = next(
        (a for a in state.anomalies.values()
         if a.id in known_ids and a.sector_id == npc.sector_id
         and a.status == AnomalyStatus.ACTIVE),
        None,
    )
    if target is None:
        return

    update_stamina(npc, STAMINA_COST_RESEARCH, "research", state.time)
    outcome = research_anomaly(
        npc, target, hour,
        rng_value=state.rng.random(),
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
        give_artifact(state, npc, target, hour)
    elif result == "safe_path_found":
        kb.add_manual(npc.id, KnowledgeType.SAFE_PATH, target.id, {
            "sector_id": npc.sector_id, "active": True,
        }, hour)
    elif result == "artifact_found":
        kb.add_manual(npc.id, KnowledgeType.ANOMALY, target.id, {
            "sector_id": npc.sector_id, "has_artifact": True,
        }, hour)
        give_artifact(state, npc, target, hour)
    elif result == "damage_taken":
        start = npc.health
        npc.health = max(0, npc.health - outcome.get("damage", 0))
        if npc.health <= 0:
            set_unconscious_or_dead(state,  npc, start, hour, cause="research")

    if result != "no_new_info":
        state.news_manager.create_event(
            hour=hour, minute=30, sector_id=npc.sector_id,
            event_type="research", participants=[npc.id], result=result,
            importance=25, summary=f"NPC {npc.id} исследует аномалию {target.id}: {result}",
            details={"anomaly_id": target.id, "outcome": result},
        )
