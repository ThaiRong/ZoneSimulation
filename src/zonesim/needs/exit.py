"""Попытка покинуть Зону через внешнюю границу. Основано на §14.6 ТЗ."""

from __future__ import annotations


def exit_tick(state, npc, hour):
    """Попытка покинуть Зону с внешней границы (§14.6)."""
    border_ids = {s.id for s in state.sectors.values() if s.is_border}
    if npc.sector_id not in border_ids:
        return
    success, result = state.exile_manager.process_exile_attempt(
        npc, npc.sector_id, border_ids, state.rng,
    )
    if success:
        state.news_manager.create_event(
            hour=hour, minute=0, sector_id=npc.sector_id,
            event_type="exile", participants=[npc.id], result="exiled",
            importance=50, summary=f"NPC {npc.id} покинул Зону",
            details={"result": result},
        )
