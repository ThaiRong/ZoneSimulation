"""Регрессионный тест B7: идентичность коллекций при планировании боёв.

Батч 7 (3.9-B7): коллекция _pending_battles передаётся параметром и мутируется
на месте. Если внутри schedule_encounters происходит локальное переприсваивание
(pending_battles = []), движок ничего не увидит и бои перестанут возникать тихо.
"""

from __future__ import annotations

import pytest

from zonesim.simulation.engine import SimulationEngine
from zonesim.combat.encounters import schedule_encounters


class TestPendingBattlesIdentity:
    """Проверка, что pending_battles — ТА ЖЕ самая object identity, что и в engine."""

    def test_pending_battles_grows_not_replaced(self) -> None:
        """Вызов schedule_encounters мутирует переданную коллекцию, а не заменяет."""
        engine = SimulationEngine(seed=42)
        original = engine._pending_battles
        original_id = id(original)

        # До вызова — пусто
        assert len(original) == 0
        assert id(original) == original_id

        schedule_encounters(
            engine.state,
            is_night=False,
            hour=engine.state.time.hour,
            pending_battles=engine._pending_battles,
            combat_human_ids=engine._combat_human_ids,
            combat_monster_ids=engine._combat_monster_ids,
            feeding_claims=engine._feeding_claims,
        )

        # После вызова — Та ЖЕ самая object identity
        assert id(engine._pending_battles) == original_id
        assert engine._pending_battles is original

    def test_feeding_claims_identity_preserved(self) -> None:
        """feeding_claims передаётся как dict и мутирует on-place."""
        engine = SimulationEngine(seed=42)
        original = engine._feeding_claims
        original_id = id(original)

        schedule_encounters(
            engine.state,
            is_night=False,
            hour=engine.state.time.hour,
            pending_battles=engine._pending_battles,
            combat_human_ids=engine._combat_human_ids,
            combat_monster_ids=engine._combat_monster_ids,
            feeding_claims=original,
        )

        assert id(original) == original_id
        assert engine._feeding_claims is original

    def test_combat_human_ids_identity_preserved(self) -> None:
        """combat_human_ids — set, мутирует on-place."""
        engine = SimulationEngine(seed=42)
        original = engine._combat_human_ids
        original_id = id(original)

        schedule_encounters(
            engine.state,
            is_night=False,
            hour=engine.state.time.hour,
            pending_battles=engine._pending_battles,
            combat_human_ids=original,
            combat_monster_ids=engine._combat_monster_ids,
            feeding_claims=engine._feeding_claims,
        )

        assert id(original) == original_id
        assert engine._combat_human_ids is original
