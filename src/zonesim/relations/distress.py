"""Активные сигналы бедствия. Основано на §16.10 ТЗ."""

from __future__ import annotations

from zonesim.world.group import HumanGroup
from zonesim.knowledge.fact import KnowledgeType


def active_distress_for(state, group: HumanGroup, hour: int) -> dict | None:
    """Самый свежий активный сигнал, известный группе."""
    humans = {npc.id: npc for npc in state.humans}
    best: dict | None = None
    for member_id in group.members:
        npc = humans.get(member_id)
        if npc is None:
            continue
        kb = state.knowledge_bases.get(npc.id)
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
