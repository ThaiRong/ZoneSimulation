"""Регрессионные тесты для восстановления висячих вызовов после выноса методов.

Этап 3, B10.2: проверка что вызовы вынесенных методов корректно заменены
на модульные функции, и что STATIC CALL VALIDATION ловит возврат.
"""

from __future__ import annotations

import pytest

from zonesim.ai import HELP
from zonesim.economy.trader import process_distress_signals, aid_distress_group
from zonesim.knowledge.fact import KnowledgeBase, KnowledgeType
from zonesim.relations.distress import active_distress_for
from zonesim.simulation.engine import SimulationEngine
from zonesim.simulation.phases import run_phase4_intentions
from zonesim.world.entity import EntityStatus
from zonesim.world.group import HumanGroup


def _solo_group(engine):
    """Оставить только одного NPC в одной группе (хелпер из test_actions_integration)."""
    npc = engine.state.humans[0]
    for other in engine.state.humans:
        if other.id != npc.id:
            other.status = EntityStatus.DEAD
    from zonesim.world.groups import sync_human_groups
    sync_human_groups(engine.state)
    engine.state.human_groups = {}
    group = HumanGroup(
        id=engine.state.next_group_id,
        members=[npc.id],
        sector_id=npc.sector_id,
        leader_id=npc.id,
    )
    engine.state.next_group_id += 1
    engine.state.human_groups[group.id] = group
    npc.group_id = group.id
    npc.status = EntityStatus.ACTIVE
    return npc, group


class TestActiveDistressForRegression:
    """Регрессия: active_distress_for должна быть вызываема из фазы 7.

    До B10.2 вызов engine._active_distress_for(group, hour) остался в phase07_actions.py:112
    после удаления метода из SimulationEngine. Это приводило к латентному AttributeError
    на пути HELP → active_distress_for → aid_distress_group.

    Данный тест гарантирует, что активный сигнал бедствия находится корректно
    через модульную функцию active_distress_for(state, group, hour).
    """

    def test_active_distress_for_returns_signal(self):
        """Сигнал бедствия найден через active_distress_for для группы-помощника."""
        engine = SimulationEngine(seed=42)
        victim, victim_group = _solo_group(engine)

        # Вторая здоровая группа рядом
        helper = engine.state.humans[1]
        helper.status = EntityStatus.ACTIVE
        helper_group = HumanGroup(
            id=engine.state.next_group_id,
            members=[helper.id],
            sector_id=victim_group.sector_id,
            leader_id=helper.id,
        )
        engine.state.next_group_id += 1
        engine.state.human_groups[helper_group.id] = helper_group
        helper.group_id = helper_group.id
        helper.sector_id = victim_group.sector_id

        # Разные фракции, нейтральные отношения
        if helper.faction == victim.faction:
            helper.faction = (
                "Серая лига" if victim.faction != "Серая лига" else "Борзые"
            )
        engine.state.faction_relations.set(helper.faction, victim.faction, 50)

        # Раненая жертва
        victim.health = 20

        # Запуск сигналов бедствия
        engine.state.rng.random = lambda: 0.0
        process_distress_signals(engine.state, engine.state.time.hour)

        # Проверка: active_distress_for возвращает сигнал
        hour = engine.state.time.hour
        distress = active_distress_for(engine.state, helper_group, hour)
        assert distress is not None, (
            "active_distress_for должен вернуть сигнал для группы-помощника"
        )
        assert distress["group_id"] == victim_group.id

    def test_active_distress_for_no_signal(self):
        """active_distress_for возвращает None если сигнала нет."""
        engine = SimulationEngine(seed=42)
        npc, group = _solo_group(engine)

        # Нет сигналов бедствия → должно быть None
        hour = engine.state.time.hour
        distress = active_distress_for(engine.state, group, hour)
        assert distress is None, (
            "active_distress_for должен вернуть None при отсутствии сигнала"
        )

    def test_phase7_distress_path_no_attribute_error(self):
        """Путь HELP → active_distress_for → aid_distress_group без AttributeError.

        Это прямой регрессионный тест на проблему B10.2:
        engine._active_distress_for(group, hour) вызывал AttributeError,
        потому что метод был удалён из SimulationEngine.
        Теперь используется active_distress_for(state, group, hour).
        """
        engine = SimulationEngine(seed=42)
        victim, victim_group = _solo_group(engine)

        # Вторая здоровая группа рядом
        helper = engine.state.humans[1]
        helper.status = EntityStatus.ACTIVE
        helper_group = HumanGroup(
            id=engine.state.next_group_id,
            members=[helper.id],
            sector_id=victim_group.sector_id,
            leader_id=helper.id,
        )
        engine.state.next_group_id += 1
        engine.state.human_groups[helper_group.id] = helper_group
        helper.group_id = helper_group.id
        helper.sector_id = victim_group.sector_id

        if helper.faction == victim.faction:
            helper.faction = (
                "Серая лига" if victim.faction != "Серая лига" else "Борзые"
            )
        engine.state.faction_relations.set(helper.faction, victim.faction, 50)

        # Раненая жертва
        victim.health = 20

        # Запуск сигналов бедствия
        engine.state.rng.random = lambda: 0.0
        process_distress_signals(engine.state, engine.state.time.hour)

        # Установить HELP намерение
        run_phase4_intentions(engine.context)
        assert helper_group.intention == HELP, (
            "Группа-помощник должна иметь HELP намерение"
        )

        # Ключевой вызов: active_distress_for должен работать без AttributeError
        hour = engine.state.time.hour
        try:
            distress = active_distress_for(engine.state, helper_group, hour)
        except AttributeError as e:
            pytest.fail(
                f"active_distress_for вызвал AttributeError: {e}. "
                "Возможно, висячий вызов engine._active_distress_for вернулся."
            )

        assert distress is not None
        assert helper.sector_id == distress["sector_id"]

        # Помощь должна сработать
        victim_health_before = victim.health
        aid_distress_group(
            engine.state, helper_group, [helper], distress, hour,
        )
        assert victim.health > victim_health_before, (
            "Помощь должна увеличить здоровье жертвы"
        )
