"""Ежедневный экспорт артефактов и ресурсов. Основано на §16.4 ТЗ."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zonesim.economy.trade import ExportRecord

if TYPE_CHECKING:
    from zonesim.simulation.state import SimulationState


def process_daily_export(state: SimulationState, hour: int) -> None:
    """Ежедневный экспорт артефактов и ресурсов (§16.4).

    Подсчитывает артефакты, переносимые NPC, и начисляет ценность
    через ImportExportManager с учётом лимитов.
    """
    day = state.time.day
    total_artifacts = 0
    total_value = 0.0

    # Считаем артефакты у всех мобильных NPC
    for npc in state.humans:
        total_artifacts += len(npc.artifacts)

    # Лимит экспорта артефактов: 2 шт/день (§16.4)
    limit = 2
    actual = min(total_artifacts, limit)
    if actual > 0:
        # Средняя цена артефакта
        avg_value = 200.0  # базовая
        total_value = avg_value * actual
        # Записываем экспорт
        record = ExportRecord(
            day=day,
            category="artifacts",
            quantity=actual,
            total_value=total_value,
        )
        state.import_export.export_records.append(record)
        state.import_export.daily_export_totals["artifacts"] = (
            state.import_export.daily_export_totals.get("artifacts", 0) + actual
        )
        state.news_manager.create_event(
            hour=hour,
            minute=0,
            sector_id=0,
            event_type="daily_export",
            participants=[],
            result="artifacts_exported",
            importance=35,
            summary=f"Ежедневный экспорт: {actual} артефактов на {total_value}",
            details={
                "day": day,
                "artifacts_count": actual,
                "total_value": total_value,
            },
        )
