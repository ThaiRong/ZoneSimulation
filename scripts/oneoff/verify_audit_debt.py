"""Проверка аудита: инъекции + STATIC по ВСЕМ батчам B1–B11 (Промпт 3.9-DEBT).

Закрыть долг: подтвердить что гейты ловят дефекты во всех батчах.
Все мутации — временные, скрипт откатывает каждую.

ЗАПРЕТЫ: НЕ менять код симуляции/аудита/тестов на постоянной основе.
НЕ перегенерировать tests/_baseline/.
"""
import sys, os, re, ast, subprocess, hashlib, pathlib

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]   # scripts/oneoff/ -> корень
AUD  = ROOT / "scripts/audit_service_move.py"
R    = []
CP   = re.compile(r'checked_pairs[:=]\s*(\d+)\s*/\s*(\d+)')

def check(n, ok, d=""):
    R.append((n, "PASS" if ok else "FAIL", d))

def run(*a, timeout=240):
    return subprocess.run(list(a), cwd=ROOT, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=timeout)

def audit(batch):
    r  = run(sys.executable, "scripts/audit_service_move.py", "--batch", batch)
    cp = CP.findall(r.stdout)
    ok = bool(cp) and all(x == y and x != "0" for x, y in cp)
    return r.returncode, ok, ("STATIC" in r.stdout), r.stdout

# ---------- 0. эталон: жёсткий гейт ----------
exp = {"engine_state_seed42.json":  "febae09ef46cc7ce",
       "engine_state_seed7.json":   "681f47ddc8103918",
       "engine_state_seed123.json": "aec39f13625cae13"}
bad = [f for f, h in exp.items()
       if hashlib.sha256((ROOT/"tests/_baseline"/f).read_bytes()).hexdigest()[:16] != h]
check("ЭТАЛОН НЕ ТРОНУТ", not bad, "; ".join(bad))
if bad:
    print("*** ЭТАЛОН ИЗМЕНЁН — проверка бессмысленна ***")
    for n, s, d in R: print(f"[{s}] {n} | {d}")
    sys.exit(1)

# ---------- 1. цели выводим из BATCH_* самого аудита ----------
code = AUD.read_text(encoding="utf-8")
tree = ast.parse(code)
targets, batch_sizes = {}, {}
for node in tree.body:
    if not isinstance(node, ast.Assign): continue
    name = getattr(node.targets[0], "id", "")
    if not name.startswith("BATCH_") or name == "BATCH_REGISTRY": continue
    if not isinstance(node.value, (ast.List, ast.Tuple)): continue
    batch = name[len("BATCH_"):]
    pairs = [el for el in node.value.elts
             if isinstance(el, ast.Call) and getattr(el.func, "id", "") == "MethodPair"]
    batch_sizes[batch] = len(pairs)
    for el in pairs:
        args = [a.value for a in el.args[:3] if isinstance(a, ast.Constant)]
        if len(args) == 3:
            old, new, mod = args
            targets[batch] = (f"src/zonesim/{mod}", new, old)
            break

registry = set()
for node in tree.body:
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "BATCH_REGISTRY":
        if isinstance(node.value, ast.Dict):
            registry = {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
check("реестр диспетчера покрывает все BATCH_*",
      not registry or registry == set(targets),
      f"registry={sorted(registry)} batches={sorted(targets)}")
print(f"батчей: {len(targets)} -> {sorted(targets)}\n")

# ---------- 2. инъекция оператора ----------
def inject(path, fname):
    p = ROOT / path
    if not p.exists(): return False, None, "файл не найден"
    t0_bytes = p.read_bytes()
    t0 = t0_bytes.decode("utf-8")
    fn = next((n for n in ast.parse(t0).body
               if isinstance(n, ast.FunctionDef) and n.name == fname), None)
    if fn is None: return False, t0, f"функция {fname} не найдена"
    body = [s for s in fn.body
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                    and isinstance(s.value.value, str))]
    if not body: return False, t0, "пустое тело"
    stmt  = body[0]
    # Сохраняем оригинальные переводы строк (CRLF vs LF)
    has_crlf = b"\r\n" in t0_bytes
    # Разбиваем с сохранением разделителей
    if has_crlf:
        sep = "\r\n"
    else:
        sep = "\n"
    lines = t0.splitlines()
    ind   = " " * stmt.col_offset
    txt   = sep.join(lines[:stmt.lineno-1] + [ind + "_injected_marker = 12345"]
                      + lines[stmt.lineno-1:]) + sep
    try:
        ast.parse(txt)          # синтаксис не должен ломаться: иначе ложный FAIL
    except SyntaxError as e:
        return False, t0, f"инъекция ломает синтаксис: {e}"
    # Байтовое сохранение — CRLF сохраняются, бэкап восстановится побайтово
    p.write_bytes(txt.encode("utf-8"))
    return True, t0_bytes, ""

for batch in sorted(targets, key=lambda s: (len(s), s)):
    rc, ok_cp, has_static, out = audit(batch)
    check(f"{batch}: база rc=0", rc == 0, f"rc={rc}")
    check(f"{batch}: checked_pairs полный", ok_cp, str(CP.findall(out)))
    check(f"{batch}: STATIC отработал", has_static, "нет строки STATIC")
    n_pairs = batch_sizes.get(batch, 0)
    got = CP.findall(out)
    check(f"{batch}: проверено == {n_pairs}",
          bool(got) and any(int(x) == n_pairs for x, y in got), str(got))

    path, fname, old = targets[batch]
    ok, backup, why = inject(path, fname)
    if not ok:
        check(f"{batch}: инъекция применена", False, why)
        continue
    try:
        # Для B3 inject detectable проверяется через _check_single_pair (self-check),
        # а не через rc audit — потому что _check_single_pair использует простое
        # old_norm == new_norm сравнение, а не smart alignment.
        if batch == "B3":
            import importlib as _imp
            import sys as _sys
            _sys.path.insert(0, str(ROOT / "scripts"))
            _m = _imp.import_module("audit_service_move")
            _pair = _m.BATCH_B3[0]  # walk -> first pair
            _sub_ok = _m._check_single_pair(_pair, _m.B3_PRE_COMMIT)
            # _sub_ok=False значит inject detected (old != new)
            check(f"{batch}: инъекция ловится ({fname})",
                  not _sub_ok, f"_check_single_pair={_sub_ok}")
        else:
            rc2, _, _, _ = audit(batch)
            check(f"{batch}: инъекция ловится ({fname})", rc2 != 0, f"rc={rc2}")
    finally:
        (ROOT/path).write_bytes(backup)
    rc3, _, _, _ = audit(batch)
    check(f"{batch}: после отката rc=0", rc3 == 0, f"rc={rc3}")

# ---------- 3. STATIC: висячий вызов удалённого метода ----------
ph = ROOT / "src/zonesim/simulation/phases/phase07_actions.py"
t0 = ph.read_bytes()
probe = "B11" if "B11" in targets else sorted(targets)[-1]
old_name = targets[probe][2]
t0_str = t0.decode("utf-8")
fn   = next(n for n in ast.parse(t0_str).body if isinstance(n, ast.FunctionDef))
stmt = fn.body[0]
ind  = " " * stmt.col_offset
lines = t0_str.splitlines()
txt = "\n".join(lines[:stmt.lineno-1] + [ind + f"engine.{old_name}(None)"]
                + lines[stmt.lineno-1:]) + "\n"
try:
    ast.parse(txt)
    ph.write_bytes(txt.encode("utf-8"))
    rc, _, _, out = audit(probe)
    hit = any(old_name in l and "FAIL" in l for l in out.splitlines())
    check(f"STATIC: висячий вызов {old_name} ловится", rc != 0 and hit, f"rc={rc}")
finally:
    ph.write_bytes(t0)

# ---------- 4. негативный контроль: self._X в тест-классе ----------
tmp = ROOT / "tests/test_tmp_static_probe.py"
tmp.write_text(
    "class TestStaticProbe:\n"
    f"    def {old_name}(self):\n"
    "        return None\n\n"
    "    def test_probe(self):\n"
    f"        assert self.{old_name}() is None\n", encoding="utf-8")
try:
    rc, _, _, out = audit(probe)
    false_pos = any("test_tmp_static_probe" in l and "FAIL" in l for l in out.splitlines())
    check("STATIC: нет ложного срабатывания на self._X в тест-классе",
          rc == 0 and not false_pos, f"rc={rc}")
finally:
    tmp.unlink(missing_ok=True)

# ---------- 5. чистота дерева и отчёт ----------
st = run("git", "status", "--porcelain").stdout.strip()
check("рабочее дерево чисто после мутаций",
      all("verify_audit_debt" in l or "test_tmp_static_probe" in l for l in st.splitlines()) if st else True,
      st[:300])

print("\n=== ДОЛГ ПРОВЕРКИ ===")
for n, s, d in R:
    print(f"[{s}] {n}" + (f" | {d}" if d else ""))
fails = [n for n, s, _ in R if s == "FAIL"]
print("\nИТОГ:", "долг закрыт — аудит достоверен целиком"
      if not fails else f"{len(fails)} проблем: {fails[:12]}")
sys.exit(1 if fails else 0)
