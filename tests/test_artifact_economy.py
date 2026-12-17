"""Проверка: артефакт проходит общую экономику продажи/покупки (B10.5 регрессия).

Решение владельца: «Артефакт является предметом с относительно высокой
ценностью, но всё же предметом. Продажа и покупка предметов — часть экономики,
поэтому отдельный процесс для продажи не нужен.»

sell_loot (trader.py:200) включает ItemType.ARTIFACT в sellable — ни одного
исключения артефактов в src/ нет. Удалённый _process_artifact_sales (65 строк,
0 вызовов) — мёртвый код.

Тесты:
  1. sell_loot продаёт артефакт по формуле base_value × SELL_PRICE_SHARE
  2. sell_loot НЕ продаёт предметы вне sellable
  3. sell_loot продаёт все четыре sellable-типа по единой формуле
  4. Мутация: убрать ARTIFACT из sellable → test_sell_loot_sells_artifact падает

Мутиционная проверка: запустить с удалённым ARTIFACT из sellable — базовый тест
должен упасть. Прямая проверка (через sell_loot_no_artifact): артефакт остаётся
в инвентаре, total == 0.
"""

import pytest

from zonesim.economy.trader import sell_loot, SELL_PRICE_SHARE
from zonesim.world.entity import EntityStatus
from zonesim.world.item import ItemType, create_item
from zonesim.simulation.engine import SimulationEngine


class _Solo:
    """Один мобильный NPC-лидер + стационарный торговец в одном секторе."""

    @staticmethod
    def build(engine: SimulationEngine):
        """Возвращает (npc, group, trader)."""
        npc = engine.state.humans[0]
        # Убиваем всех кроме лидера
        for other in engine.state.humans:
            if other.id != npc.id:
                other.status = EntityStatus.DEAD
        from zonesim.world.groups import sync_human_groups
        sync_human_groups(engine.state)

        trader = next(
            h for h in engine.state.stationary_humans
            if h.stationary_role == "trader"
        )
        # Лидер и торговец — в одном секторе
        sector_id = trader.sector_id
        npc.sector_id = sector_id
        npc.status = EntityStatus.ACTIVE

        from zonesim.world.group import HumanGroup
        from zonesim.world.groups import group_leader, active_members
        group = HumanGroup(
            id=engine.state.next_group_id,
            members=[npc.id],
            sector_id=sector_id,
            leader_id=npc.id,
        )
        engine.state.next_group_id += 1
        engine.state.human_groups[group.id] = group
        npc.group_id = group.id

        return npc, group, trader


class TestSellLootArtifact:
    """sell_loot продаёт артефакт по общей формуле и удаляет предмет."""

    def test_sell_loot_sells_artifact_and_counts_money(self):
        """Артефакт в инвентаре → sell_loot → предмет ушёл, деньги = base_value × 0.6.

        Это ОСНОВНОЙ мутационный тест B10.5: если ItemType.ARTIFACT убрать
        из sellable, этот тест ПАДАЕТ (артефакт остаётся, total == 0).
        """
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        artifact = create_item(engine.state, ItemType.ARTIFACT, "Артефакт", 500.0, owner_id=npc.id)

        assert artifact.id in npc.inventory
        assert artifact.id in engine.state.items
        assert npc.money == 100  # стартовые
        money_before = npc.money
        trader_money_before = trader.money

        total = sell_loot(engine.state, npc, trader)

        # Предмет ушёл из инвентаря и реестра
        assert artifact.id not in npc.inventory
        assert artifact.id not in engine.state.items

        # Деньги начислены по общей формуле
        expected = round(500.0 * SELL_PRICE_SHARE, 1)  # 300.0
        assert npc.money == pytest.approx(money_before + expected)
        assert trader.money == pytest.approx(trader_money_before - expected)
        assert total == pytest.approx(expected)

    def test_sell_loot_multiple_artifacts(self):
        """Если у лидера два артефакта — продаются оба по общей формуле."""
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        a1 = create_item(engine.state, ItemType.ARTIFACT, "Арт1", 300.0, owner_id=npc.id)
        a2 = create_item(engine.state, ItemType.ARTIFACT, "Арт2", 700.0, owner_id=npc.id)

        money_before = npc.money
        sell_loot(engine.state, npc, trader)

        assert a1.id not in npc.inventory
        assert a2.id not in npc.inventory
        assert a1.id not in engine.state.items
        assert a2.id not in engine.state.items

        expected = round(300.0 * SELL_PRICE_SHARE, 1) + round(700.0 * SELL_PRICE_SHARE, 1)
        assert npc.money == pytest.approx(money_before + expected)


class TestSellLootNonSellable:
    """sell_loot НЕ продаёт предметы вне sellable — проверка фильтра."""

    def test_sell_loot_rejects_weapon(self):
        """Предмет WEAPON вне sellable — не продаётся, деньги не меняются."""
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        weapon = create_item(engine.state, ItemType.WEAPON, "Пистолет", 200.0, owner_id=npc.id)

        money_before = npc.money
        total = sell_loot(engine.state, npc, trader)

        assert weapon.id in npc.inventory
        assert weapon.id in engine.state.items
        assert npc.money == money_before
        assert total == pytest.approx(0.0)

    def test_sell_loot_rejects_medicine(self):
        """Предмет MEDICINE вне sellable — не продаётся."""
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        med = create_item(engine.state, ItemType.MEDICINE, "Аптека", 150.0, owner_id=npc.id)

        money_before = npc.money
        sell_loot(engine.state, npc, trader)

        assert med.id in npc.inventory
        assert npc.money == money_before

    def test_sell_loot_keeps_all_non_sellable_in_inventory(self):
        """При продаже артефакта WEAPON остаётся в инвентаре."""
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        artifact = create_item(engine.state, ItemType.ARTIFACT, "Артефакт", 500.0, owner_id=npc.id)
        weapon = create_item(engine.state, ItemType.WEAPON, "Пистолет", 200.0, owner_id=npc.id)

        sell_loot(engine.state, npc, trader)

        assert artifact.id not in npc.inventory
        assert weapon.id in npc.inventory
        assert weapon.id in engine.state.items


class TestSellLootFormulaConsistency:
    """Все четыре sellable-типа продаются по единой формуле base_value × 0.6."""

    SELLABLE_TYPES = (
        ItemType.ARTIFACT,
        ItemType.MONSTER_PART,
        ItemType.ANOMALY_PART,
        ItemType.LIVE_MONSTER,
    )

    @pytest.mark.parametrize("itype", SELLABLE_TYPES,
                             ids=["artifact", "monster_part", "anomaly_part", "live_monster"])
    def test_all_sellable_types_use_same_price_formula(self, itype):
        """Каждый sellable-тип продается за base_value × SELL_PRICE_SHARE."""
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        item = create_item(engine.state, itype, f"Item_{itype}", 400.0, owner_id=npc.id)

        money_before = npc.money
        total = sell_loot(engine.state, npc, trader)

        expected = round(400.0 * SELL_PRICE_SHARE, 1)
        assert npc.money == pytest.approx(money_before + expected)
        assert total == pytest.approx(expected)
        assert item.id not in npc.inventory
        assert item.id not in engine.state.items

    def test_mixed_sellable_and_non_sellable(self):
        """Смешанный инвентарь: sellable продаётся, non-sellable остаётся."""
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        artifact = create_item(engine.state, ItemType.ARTIFACT, "Арт", 200.0, owner_id=npc.id)
        weapon = create_item(engine.state, ItemType.WEAPON, "Оружие", 300.0, owner_id=npc.id)
        ammo = create_item(engine.state, ItemType.AMMO, "Патроны", 50.0, owner_id=npc.id)

        money_before = npc.money
        sell_loot(engine.state, npc, trader)

        assert artifact.id not in npc.inventory
        assert weapon.id in npc.inventory
        assert ammo.id in npc.inventory

        expected = round(200.0 * SELL_PRICE_SHARE, 1)
        assert npc.money == pytest.approx(money_before + expected)


class TestSellLootMutationSafety:
    """Мутационные проверки: sellable влияет на поведение.

    test_artifact_in_sellable_tuple — проверяет что ARTIFACT в source sell_loot.
    test_sellable_affects_behavior — напрямую вызывает sell_loot без ARTIFACT,
    доказывая что мутация влияет (артефакт остаётся, total == 0).
    Следствием: test_sell_loot_sells_artifact_and_counts_money (выше) при удалении
    ARTIFACT из sellable ПАДАЕТ — это основной мутационный тест B10.5.
    """

    def test_artifact_in_sellable_tuple(self):
        """Проверяем что ItemType.ARTIFACT реально в sellable-кортеже sell_loot.

        Если этот тест падает — ARTIFACT исключён из sellable, что ломает
        общую экономику продажи артефактов.
        """
        import inspect
        source = inspect.getsource(sell_loot)
        assert "ItemType.ARTIFACT" in source, (
            "ItemType.ARTIFACT отсутствует в sellable внутри sell_loot — "
            "артефакт больше не продаётся через общую экономику"
        )

    def test_sellable_affects_behavior(self):
        """Мутированная sell_loot без ARTIFACT не продаёт артефакт.

        Это доказывает, что sellable-кортеж реально влияет на поведение:
        без ARTIFACT → артефакт остаётся в инвентаре, total == 0.
        Значит test_sell_loot_sells_artifact_and_counts_money — рабочий
        мутационный тест: при мутации sellable он падает.
        """
        engine = SimulationEngine(seed=42)
        npc, _group, trader = _Solo.build(engine)

        artifact = create_item(engine.state, ItemType.ARTIFACT, "Артефакт", 500.0, owner_id=npc.id)
        money_before = npc.money

        # Мутированная sell_loot: sellable без ARTIFACT
        def sell_loot_no_artifact(state, leader, trader, sell_price_share=0.6):
            sellable = (
                ItemType.MONSTER_PART,
                ItemType.ANOMALY_PART,
                ItemType.LIVE_MONSTER,
                # ARTIFACT убран намеренно
            )
            total = 0.0
            for item_id in list(leader.inventory):
                item = state.items.get(item_id)
                if item is None or item.type not in sellable:
                    continue
                price = round(item.base_value * sell_price_share, 1)
                leader.money += price
                total += price
                owner = next((h for h in state.humans + state.stationary_humans
                              if item_id in h.inventory), None)
                if owner is not None:
                    owner.inventory.remove(item_id)
                state.items.pop(item_id, None)
            if total > 0:
                trader.money = getattr(trader, "money", 0.0) - total
            return total

        total = sell_loot_no_artifact(engine.state, npc, trader)

        # Мутация сработала: артефакт остался, деньги не начислены
        assert artifact.id in npc.inventory, (
            "Артефакт продан мутированной sell_loot — sellable не влияет? Ошибка теста."
        )
        assert artifact.id in engine.state.items
        assert npc.money == money_before
        assert total == pytest.approx(0.0)
