"""One-shot branch maintenance helper for the TDD rout-status correction."""
from pathlib import Path

path = Path("src/war_sim/evaluation.py")
text = path.read_text(encoding="utf-8")
marker = "casualties_routed counts individual personnel"
if marker not in text:
    old = '''    if expected == "routed":
        return bool(
            getattr(unit, "casualties_routed", 0) > 0
            or unit.current_order == "retreat"
            or unit.morale < 0.4
        )
'''
    new = '''    if expected == "routed":
        # casualties_routed counts individual personnel assigned to the
        # routed/dispersed casualty partition; it does not mean that the
        # surviving formation itself has routed. Unit-level rout requires
        # an actual retreat state or morale collapse.
        return bool(unit.current_order == "retreat" or unit.morale < 0.4)
'''
    if old not in text:
        raise SystemExit("expected routed status block not found")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
