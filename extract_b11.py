#!/usr/bin/env python3
import sys
sys.stdout.reconfigure(encoding='utf-8')

# Read the 3 methods that need to be extracted
with open('src/zonesim/simulation/engine.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

# Find _unconscious_tick
start = None
for i, line in enumerate(lines):
    if 'def _unconscious_tick(self, npc: HumanNPC' in line:
        start = i
        break
if start:
    print("=== _unconscious_tick ===")
    print(f"Start line: {start+1}")
    for i in range(start, min(start+60, len(lines))):
        print(f"{i+1}: {lines[i].rstrip()}")
        if i > start and lines[i].strip() and not lines[i].startswith('    ') and not lines[i].startswith('\t'):
            print(f"End line: {i}")
            break
    print()

# Find _process_artifact_formations
start = None
for i, line in enumerate(lines):
    if 'def _process_artifact_formations(self, hour: int' in line:
        start = i
        break
if start:
    print("=== _process_artifact_formations ===")
    print(f"Start line: {start+1}")
    for i in range(start, min(start+30, len(lines))):
        print(f"{i+1}: {lines[i].rstrip()}")
        if i > start and lines[i].strip() and not lines[i].startswith('    ') and not lines[i].startswith('\t') and not lines[i].startswith('        '):
            print(f"End line: {i}")
            break
    print()

# Find _active_distress_for
start = None
for i, line in enumerate(lines):
    if 'def _active_distress_for(self, group: HumanGroup' in line:
        start = i
        break
if start:
    print("=== _active_distress_for ===")
    print(f"Start line: {start+1}")
    for i in range(start, min(start+30, len(lines))):
        print(f"{i+1}: {lines[i].rstrip()}")
        if i > start and lines[i].strip() and not lines[i].startswith('    ') and not lines[i].startswith('\t'):
            print(f"End line: {i}")
            break
    print()
