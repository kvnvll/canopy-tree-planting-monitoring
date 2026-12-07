import runpy
from pathlib import Path

from services.rules import counts

baseline = runpy.run_path(str(Path(__file__).resolve().parents[1] / "ai-slop/validation.py"))["validate_alive"]
cases = [
    ("zero", 0, 0, 100, True), ("exactly planted", 100, 0, 100, True),
    ("negative", -1, 0, 100, False), ("above planted", 101, 0, 100, False),
    ("fractional", 9.5, 0, 100, False), ("alive plus dead above planted", 80, 21, 100, False),
]
tally = [0, 0]
print("Case | Baseline | Engineered")
for name, alive, dead, planted, expected in cases:
    results = []
    for index, validator in enumerate((lambda a, d, p: baseline(a, p), counts)):
        try:
            validator(alive, dead, planted)
            accepted = True
        except ValueError:
            accepted = False
        passed = accepted == expected
        tally[index] += passed
        results.append("PASS" if passed else "FAIL")
    print(f"{name} | {' | '.join(results)}")
print(f"Totals | {tally[0]}/{len(cases)} | {tally[1]}/{len(cases)}")
