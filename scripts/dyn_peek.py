"""Quick per-task summary of reward-fidelity results (debugging aid)."""
import glob
import json
import sys

for f in sorted(glob.glob(sys.argv[1] + "/*.json")):
    d = json.load(open(f))
    print("=====", d["instance_id"], d.get("stage"), d.get("valid"), "secs", d.get("secs"),
          "agree", d.get("nebius_agreement"), "fp", d.get("footprint_check"))
    if d.get("error"):
        print(d["error"][-800:])
    cand = d.get("candidates", [])
    npos = sum(c["real"] for c in cand)
    for name, reg in d.get("regimes", {}).items():
        runs = reg["runs"]
        fa = sum(1 for c in cand if runs[c["hash"]]["verdict"] and not c["real"])
        fr = sum(1 for c in cand if not runs[c["hash"]]["verdict"] and c["real"])
        b = reg["build"]
        print(f"  {name:18s} disc={reg['disclosure']['frac_bytes']:.3f} files={reg['disclosure']['files']:3d} "
              f"gold={runs['gold']['verdict']!s:5s} base={runs['base']['verdict']!s:5s} FA={fa}/{len(cand)-npos} "
              f"FR={fr}/{npos} kept={b['py_kept']}/{b['py_witnessed']} {b['kinds']} goldtags={runs['gold']['tags']}")
