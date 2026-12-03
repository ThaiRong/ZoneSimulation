"""Мутационные тесты (ШАГ 6)."""
import sys
import subprocess

sys.stdout.reconfigure(encoding="utf-8")
SIM_DIR = r"C:\Users\WinBug\ZoneSimulation"

def run_tests(description):
    """Запустить pytest characterization и вернуть результат."""
    print(f"\n--- Мутация: {description} ---")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_engine_characterization.py", "-q"],
        capture_output=False, text=True, cwd=SIM_DIR
    )
    return result.returncode == 0

def main():
    import os

    # Файлы для мутаций
    results_file = f"{SIM_DIR}/src/zonesim/combat/results.py"

    # Прочитаем оригинальный results.py
    with open(results_file, encoding="utf-8") as f:
        original_content = f.read()

    all_ok = True

    # a) Убрать вызов sync_items_from_npc из apply_battle_result
    print("\n" + "=" * 60)
    print("a) Убрать вызов sync_items_from_npc")
    print("=" * 60)
    mutant_a = original_content.replace(
        "            sync_items_from_npc(state, entity)\n            damage_carried_valuables",
        "            damage_carried_valuables"
    )
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(mutant_a)
    ok_a = run_tests("убрать sync_items_from_npc")
    if not ok_a:
        print("  ✅ PASS: characteristic FAIL (EXPECTED)")
    else:
        print("  ❌ FAIL: characteristic PASS (UNEXPECTED)")
        all_ok = False
    # Откат
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(original_content)
    print("  Откат: вызов возвращён")

    # b) Убрать любой другой вызов (damage_carried_valuables)
    print("\n" + "=" * 60)
    print("b) Убрать вызов damage_carried_valuables")
    print("=" * 60)
    # Нужно восстановить sync_items_from_npc перед мутацией
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(original_content)
    mutant_b = original_content.replace(
        "            damage_carried_valuables(state, entity, combat, result)\n        if not combatant.is_alive:",
        "        if not combatant.is_alive:"
    )
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(mutant_b)
    ok_b = run_tests("убрать damage_carried_valuables")
    if not ok_b:
        print("  ✅ PASS: characteristic FAIL (EXPECTED)")
    else:
        print("  ❌ FAIL: characteristic PASS (UNEXPECTED)")
        all_ok = False
    # Откат
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(original_content)
    print("  Откат: вызов возвращён")

    # c) Убрать условие (if combatant.is_human) — закомментируем
    print("\n" + "=" * 60)
    print("c) Убрать условие if combatant.is_human")
    print("=" * 60)
    # Восстановим перед мутацией
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(original_content)
    # Уберём условие, оставим тело
    mutant_c = original_content.replace(
        "        if combatant.is_human:\n            sync_items_from_npc(state, entity)\n            damage_carried_valuables(state, entity, combat, result)",
        "        # if combatant.is_human: REMOVED\n        sync_items_from_npc(state, entity)\n        damage_carried_valuables(state, entity, combat, result)"
    )
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(mutant_c)
    ok_c = run_tests("убрать условие if combatant.is_human")
    if not ok_c:
        print("  ✅ PASS: characteristic FAIL (EXPECTED)")
    else:
        print("  ❌ FAIL: characteristic PASS (UNEXPECTED)")
        all_ok = False
    # Откат
    with open(results_file, "w", encoding="utf-8") as f:
        f.write(original_content)
    print("  Откат: условие возвращено")

    # d) Алиас в engine → дубликат-гейт FAIL
    print("\n" + "=" * 60)
    print("d) Алиас _sync_items_from_npc в engine (дубликат)")
    print("=" * 60)
    engine_file = f"{SIM_DIR}/src/zonesim/simulation/engine.py"
    with open(engine_file, encoding="utf-8") as f:
        original_engine = f.read()
    # Добавим дубликат метода
    duplicate_method = """
    def _sync_items_from_npc(self, npc: HumanNPC) -> None:
        weapon = self.state.items.get(npc.equipped_weapon_id)
        armor = self.state.items.get(npc.equipped_armor_id)
        if weapon:
            weapon.condition = max(0, min(100, npc.weapon_condition))
        if armor:
            armor.condition = max(0, min(100, npc.armor_condition))
        for item_type, amount in (
            (ItemType.AMMO, getattr(npc, "ammo", 0)),
            (ItemType.MEDICINE, getattr(npc, "medicines", 0)),
        ):
            stacks = [
                self.state.items[item_id] for item_id in npc.inventory
                if self.state.items[item_id].type is item_type
            ]
            for index, item in enumerate(stacks):
                item.quantity = max(0, amount) if index == 0 else 0
"""
    mutant_d = original_engine.replace(
        "    # === Инвариант #17: журнал изменений отношений фракций ===",
        duplicate_method + "\n    # === Инвариант #17: журнал изменений отношений фракций ==="
    )
    with open(engine_file, "w", encoding="utf-8") as f:
        f.write(mutant_d)
    # Запустим audit B8
    result = subprocess.run(
        [sys.executable, "scripts/audit_service_move.py", "--batch", "B8"],
        capture_output=True, text=True, encoding="utf-8", cwd=SIM_DIR
    )
    if "GATE 3" in result.stdout and "FAIL" in result.stdout:
        print("  ✅ PASS: GATE 3 FAIL (duplicate detected)")
    else:
        # Проверим по ключевым словам
        if "duplicate" in result.stdout.lower() or "FAIL" in result.stdout:
            print("  ✅ PASS: duplicate gate FAIL (EXPECTED)")
        else:
            print("  ❌ FAIL: duplicate gate PASS (UNEXPECTED)")
            all_ok = False
    print("  Откат: дубликат убран")
    with open(engine_file, "w", encoding="utf-8") as f:
        f.write(original_engine)

    # e) Несуществующий B8_PRE_COMMIT
    print("\n" + "=" * 60)
    print("e) B8_PRE_COMMIT = несуществующий коммит")
    print("=" * 60)
    audit_file = f"{SIM_DIR}/scripts/audit_service_move.py"
    with open(audit_file, encoding="utf-8") as f:
        original_audit = f.read()
    mutant_e = original_audit.replace(
        'B8_PRE_COMMIT = "da1cf9c"',
        'B8_PRE_COMMIT = "B8_PRE_COMMIT_NONEXISTENT_xyz"'
    )
    with open(audit_file, "w", encoding="utf-8") as f:
        f.write(mutant_e)
    result = subprocess.run(
        [sys.executable, "scripts/audit_service_move.py", "--batch", "B8"],
        capture_output=True, text=True, encoding="utf-8", cwd=SIM_DIR
    )
    if result.returncode != 0:
        print("  ✅ PASS: audit FAIL (EXPECTED)")
    else:
        print("  ❌ FAIL: audit PASS (UNEXPECTED)")
        all_ok = False
    # Откат
    with open(audit_file, "w", encoding="utf-8") as f:
        f.write(original_audit)
    print("  Откат: B8_PRE_COMMIT возвращён")

    # Итог
    print("\n" + "=" * 60)
    print("ИТОГ МУТАЦИЙ")
    print("=" * 60)
    if all_ok:
        print("ВСЕ МУТАЦИИ ПОДТВЕРЖДЕНЫ — тесты корректно ловят изменения")
    else:
        print("НЕКОТОРЫЕ МУТАЦИИ НЕ ЛОВАТСЯ — требуется улучшение тестов")


if __name__ == "__main__":
    main()
