"""Phrases of the memorization test that the agent could have read in its installed dependencies.

The memorization test (scripts/llmfill_grade.py --memo-only) keeps phrases that appear nowhere in the
material the agent was given: the lines the trace showed, the test files, the task text and every
installed package's METADATA. The dependencies' own source and documentation files sat in the
package's virtualenv too. This counts the unforced phrases that occur, whitespace-normalised, in
their .py/.pyi/.txt/.rst/.md files, and how many of those the fill wrote, so the recall rate can be
recomputed without them.

Usage: python scripts/llmfill_sitepkg_check.py results/llmfill_memorization.json MEMO/ PKG/ [PKG/ ...]
(MEMO/ holds <instance_id>.memo.json; each PKG/ holds <instance_id>/venv)."""
import glob
import json
import os
import sys


def site_text(pkg: str) -> str:
    parts = []
    for sp in glob.glob(os.path.join(pkg, "venv", "lib", "python*", "site-packages")):
        for dp, dns, fns in os.walk(sp):
            for fn in fns:
                if fn.endswith((".py", ".pyi", ".txt", ".rst", ".md")) or fn == "METADATA":
                    try:
                        with open(os.path.join(dp, fn), encoding="utf-8", errors="replace") as fh:
                            parts.append(" ".join(fh.read().split()))
                    except OSError:
                        pass
    return "\n".join(parts)


def main() -> None:
    res = json.load(open(sys.argv[1]))
    memo_dir, pkg_dirs = sys.argv[2], sys.argv[3:]
    pkgs = {}
    for d in pkg_dirs:
        for iid in sorted(os.listdir(d)):
            if os.path.isdir(os.path.join(d, iid, "world")):
                pkgs[iid] = os.path.join(d, iid)  # a later directory wins
    n_in = n_rec = 0
    for t in res["tasks"]:
        iid = t["instance_id"]
        if t.get("unfinished") or iid not in pkgs:
            continue
        ph = json.load(open(os.path.join(memo_dir, iid + ".memo.json")))["literal"]["phrases"]
        if not ph:
            continue
        txt = site_text(pkgs[iid])
        insite = [(p, s, h) for p, s, h in ph if s in txt]
        rec = [x for x in insite if x[2]]
        n_in += len(insite)
        n_rec += len(rec)
        if insite:
            print(iid, "unforced in site-packages:", len(insite), "of which recalled:", len(rec),
                  "| e.g.", [x[1][:70] for x in rec[:3]])
    s = res["summary"]
    rate = (s["recalled"] - n_rec) / (s["unforced_phrases"] - n_in)
    print("TOTAL unforced phrases found in site-packages text:", n_in, "recalled among them:", n_rec)
    print(f"recall without them: {s['recalled'] - n_rec}/{s['unforced_phrases'] - n_in} = {rate:.4f}")


if __name__ == "__main__":
    main()
