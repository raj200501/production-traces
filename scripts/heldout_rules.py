"""The held-out protocols' rules for running a task once more, checked on a finished run
(results/heldout_protocol.md, Running; the second and third protocols apply them as written there).

usage: python scripts/heldout_rules.py OUT_DIR DISK_LOG [DISK_LOG ...]

DISK_LOG: lines of a UTC time and the MiB free on / (scripts/heldout3_run.sh writes one, every minute).
It reads only the results' stages and install logs, and the disk logs; no verdict.

1. A task left out because an install failed (stage install with install_ok false, or a result
   whose install_log comes from a reinstall that failed), whose install log shows that a request to
   a package index or a download failed, or that the disk was full: run once more.
2. Every task running while the free disk space (logged each minute) was below 1 GiB: run once more.
Prints the candidates for each rule with the log lines that match, for a person to confirm.
"""
import datetime
import glob
import json
import os
import re
import sys

out, logs = sys.argv[1], sys.argv[2:]
NET = re.compile(r"(Failed to (fetch|download)|error sending request|connection (reset|refused|closed)|"
                 r"Connection (reset|refused)|timed? ?out|dns error|failed to lookup|HTTP status (client|server) error|"
                 r"\b(403|407|429|500|502|503|504)\b|tunnel|proxy|Network|network|SSL|certificate)", re.I)
DISK = re.compile(r"No space left on device|ENOSPC|Disk quota", re.I)

results = {}
for f in sorted(glob.glob(os.path.join(out, "*.json"))):
    try:
        r = json.load(open(f))
    except ValueError:
        print("UNPARSEABLE", f)
        continue
    r["_mtime"] = os.path.getmtime(f)
    results[r.get("instance_id", os.path.basename(f))] = r

print(f"results: {len(results)}")
stages = {}
for iid, r in results.items():
    stages[r.get("stage")] = stages.get(r.get("stage"), 0) + 1
print("stages:", stages)

print("\n== rule 1: install failed on the network or a full disk")
n1 = 0
for iid, r in sorted(results.items()):
    failed_install = (r.get("stage") == "install" and not r.get("install_ok")) or \
                     (r.get("stage") == "validated" and not r.get("valid") and "install_log" in r)
    if not failed_install:
        continue
    text = "\n".join(str(r.get(k, "")) for k in ("first_install_log", "install_log"))
    net = [ln for ln in text.split("\n") if NET.search(ln)]
    disk = [ln for ln in text.split("\n") if DISK.search(ln)]
    print(f"- {iid}: stage {r.get('stage')} install_ok {r.get('install_ok')} valid {r.get('valid')}"
          f" | network lines {len(net)}, disk lines {len(disk)}")
    for ln in (disk + net)[:8]:
        print("    ", ln[:220])
    n1 += bool(net or disk)
print(f"tasks with a failed install whose log matches: {n1}")

print("\n== rule 2: tasks running while free disk < 1 GiB")
low = []
for lg in logs:
    for ln in open(lg):
        parts = ln.split()
        if len(parts) >= 2 and parts[1].isdigit():
            t = datetime.datetime.strptime(parts[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
            mib = int(parts[1])
            if mib < 1024:
                low.append((t.timestamp(), mib))
minfree = None
for lg in logs:
    vals = [int(ln.split()[1]) for ln in open(lg) if len(ln.split()) >= 2 and ln.split()[1].isdigit()]
    if vals:
        minfree = min(vals) if minfree is None else min(minfree, *vals)
print(f"minimum free MiB logged: {minfree}; minutes below 1 GiB: {len(low)}")
hit = set()
for iid, r in results.items():
    end, secs = r["_mtime"], r.get("secs")
    if secs is None:
        continue
    start = end - secs
    if any(start - 60 <= t <= end + 60 for t, _ in low):
        hit.add(iid)
print("tasks running then:", sorted(hit))
