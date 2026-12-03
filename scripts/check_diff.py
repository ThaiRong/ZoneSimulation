import sys
sys.stdout.reconfigure(encoding='utf-8')

with open(r'C:\Users\WinBug\temp_engine_diff.txt', 'rb') as f:
    raw = f.read()

text = raw.decode('utf-8', errors='replace')
lines = text.split('\n')

for i, line in enumerate(lines):
    if 'damage_carried' in line.lower():
        start = max(0, i - 8)
        end = min(len(lines), i + 9)
        for j in range(start, end):
            p = ">>>" if j == i else "   "
            print(f"{p} {lines[j]}")
        print("===END===")
