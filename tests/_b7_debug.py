"""Debug B7 mismatches."""
import sys
sys.path.insert(0, "src")
from zonesim.simulation.engine import SimulationEngine

# Quick test
e = SimulationEngine(42)
print("Engine created OK")
print("Pending battles:", type(e._pending_battles))
print("Combat human ids:", type(e._combat_human_ids))
