"""AST-сравнение экстрагированных методов с оригиналом."""
import ast
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")


def get_all_calls(node: ast.AST) -> list[str]:
    calls = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            parts = []
            func = child.func
            if isinstance(func, ast.Attribute):
                parts.append(func.attr)
                val = func.value
                while isinstance(val, ast.Attribute):
                    parts.append(val.attr)
                    val = val.value
                if isinstance(val, ast.Name):
                    parts.append(val.id)
            elif isinstance(func, ast.Name):
                parts.append(func.id)
            calls.append(".".join(reversed(parts)))
    return sorted(set(calls))


def get_conditions(func_node: ast.FunctionDef) -> list[str]:
    conds = []
    for child in ast.walk(func_node):
        if isinstance(child, ast.If):
            conds.append(ast.unparse(child.test))
    return conds


def get_rng_sequence(func_node: ast.FunctionDef) -> list[str]:
    rngs = []

    class RNGWalker(ast.NodeVisitor):
        def visit_Call(self, call_node):
            if isinstance(call_node.func, ast.Attribute) and call_node.func.attr == "random":
                if isinstance(call_node.func.value, ast.Attribute):
                    parts = [call_node.func.attr]
                    v = call_node.func.value
                    while isinstance(v, ast.Attribute):
                        parts.append(v.attr)
                        v = v.value
                    if isinstance(v, ast.Name):
                        parts.append(v.id)
                    rngs.append(".".join(reversed(parts)))
                elif isinstance(call_node.func.value, ast.Name):
                    rngs.append(f"{call_node.func.value.id}.random")
            self.generic_visit(call_node)

    RNGWalker().visit(func_node)
    return rngs


def find_function(tree: ast.Module, names: list[str]) -> ast.FunctionDef | None:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in names:
            return node
    return None


def compare(label: str, current_src: str, original_src: str, func_names: list[str]) -> dict:
    cur_tree = ast.parse(current_src)
    orig_tree = ast.parse(original_src)

    cur_func = find_function(cur_tree, func_names)
    orig_func = find_function(orig_tree, func_names)

    if not cur_func:
        return {"label": label, "error": f"Current {'/'.join(func_names)} not found"}
    if not orig_func:
        return {"label": label, "error": f"Original {'/'.join(func_names)} not found"}

    # Remove self param from original for fair comparison
    if orig_func.args.args and orig_func.args.args[0].arg == "self":
        orig_func.args.args.pop(0)

    cur_calls = get_all_calls(cur_func)
    orig_calls = get_all_calls(orig_func)
    cur_conds = get_conditions(cur_func)
    orig_conds = get_conditions(orig_func)
    cur_rng = get_rng_sequence(cur_func)
    orig_rng = get_rng_sequence(orig_func)

    # Для sync_items - разрешаем difference в вызовах
    calls_extra = set(cur_calls) - set(orig_calls)
    calls_missing = set(orig_calls) - set(cur_calls)

    return {
        "label": label,
        "calls_match": not calls_extra and not calls_missing,
        "conds_match": cur_conds == orig_conds,
        "rng_match": cur_rng == orig_rng,
        "cur_calls": cur_calls,
        "orig_calls": orig_calls,
        "cur_conds": cur_conds,
        "orig_conds": orig_conds,
        "cur_rng": cur_rng,
        "orig_rng": orig_rng,
        "calls_extra": calls_extra,
        "calls_missing": calls_missing,
    }


def main():
    sim_dir = r"C:\Users\WinBug\ZoneSimulation"

    # Загрузить оригинальный engine.py из 9f5c305^ (до экстракции)
    result = subprocess.run(
        ["git", "show", "9f5c305^:src/zonesim/simulation/engine.py"],
        capture_output=True, text=True, encoding="utf-8", cwd=sim_dir
    )
    orig_engine_src = result.stdout

    # Текущие файлы
    with open(f"{sim_dir}/src/zonesim/combat/execution.py", encoding="utf-8") as f:
        cur_exec_src = f.read()
    with open(f"{sim_dir}/src/zonesim/combat/results.py", encoding="utf-8") as f:
        cur_results_src = f.read()
    with open(f"{sim_dir}/src/zonesim/combat/loot.py", encoding="utf-8") as f:
        cur_loot_src = f.read()

    results = []

    # 1. _execute_battles -> execute_battles
    print("=" * 70)
    print("1. _execute_battles -> execute_battles")
    print("=" * 70)
    r1 = compare("execute_battles", cur_exec_src, orig_engine_src,
                 ["execute_battles", "_execute_battles"])
    results.append(r1)

    # 2. _apply_battle_result -> apply_battle_result
    print("\n" + "=" * 70)
    print("2. _apply_battle_result -> apply_battle_result")
    print("=" * 70)
    r2 = compare("apply_battle_result", cur_results_src, orig_engine_src,
                 ["apply_battle_result", "_apply_battle_result"])
    results.append(r2)

    # 3. _damage_carried_valuables -> damage_carried_valuables
    print("\n" + "=" * 70)
    print("3. _damage_carried_valuables -> damage_carried_valuables")
    print("=" * 70)
    r3 = compare("damage_carried_valuables", cur_loot_src, orig_engine_src,
                 ["damage_carried_valuables", "_damage_carried_valuables"])
    results.append(r3)

    # Вывести отчёт
    print("\n" + "=" * 70)
    print("ОТЧЁТ AST-СРАВНЕНИЯ")
    print("=" * 70)
    all_ok = True
    for r in results:
        print(f"\n--- {r.get('label', '?')} ---")
        if "error" in r:
            print(f"  ОШИБКА: {r['error']}")
            all_ok = False
            continue

        print(f"  Вызовы:      {'OK' if r['calls_match'] else 'РАСХОЖДЕНИЕ'}")
        if not r['calls_match']:
            if r.get('calls_extra'):
                print(f"    ДОБАВЛЕНО: {r['calls_extra']}")
            if r.get('calls_missing'):
                print(f"    ПРОПУЩЕНО: {r['calls_missing']}")
        print(f"  Условия:     {'OK' if r['conds_match'] else 'РАСХОЖДЕНИЕ'}")
        if not r['conds_match']:
            for i, (c, o) in enumerate(zip(r['cur_conds'], r['orig_conds'])):
                if c != o:
                    print(f"    [{i}] стало: {c}")
                    print(f"    было: {o}")
        print(f"  RNG:         {'OK' if r['rng_match'] else 'РАСХОЖДЕНИЕ'}")
        if not r['rng_match']:
            print(f"    было: {r['orig_rng']}")
            print(f"    стало: {r['cur_rng']}")
        if not (r['calls_match'] and r['conds_match'] and r['rng_match']):
            all_ok = False

    print("\n" + "=" * 70)
    if all_ok:
        print("ВСЕ ТРИ ПАРЫ СОВПАДАЮТ")
    else:
        print("НАЙДЕНЫ РАСХОЖДЕНИЯ")
    print("=" * 70)


if __name__ == "__main__":
    main()
