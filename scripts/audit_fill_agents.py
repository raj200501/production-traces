"""Audit the transcripts of LLM-fill agents: did any tool call reach outside the agent's package?

Flags every absolute path in a tool call that is not under the package directory (system binaries
and /dev/null aside), any network or install command, and any web tool. Prints one line per agent.
An agent's package is the first directory right below a ``--pkg-root`` (a PKG_DIR given to
llmfill_prepare.py, as given or as its absolute path) that its tool calls name.

Usage: python scripts/audit_fill_agents.py --pkg-root PKG_DIR [--pkg-root ...] TRANSCRIPT_DIR [...]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re

PATH_RE = re.compile(r"(?<![\w.:/])(/(?:[\w.+@-]+/)*[\w.+@-]+)")  # not URLs
ALLOWED_PREFIX = ("/usr/bin/", "/bin/", "/dev/null", "/usr/lib/", "/dev/stdout", "/dev/stderr", "/proc/self")
NET_RE = re.compile(r"\b(curl|wget|pip3? install|uv pip install|git clone|git fetch|apt-get|nc )\b")
WEB_TOOLS = {"WebFetch", "WebSearch"}


def tool_calls(path: str):
    for line in open(path, errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        c = (e.get("message") or {}).get("content")
        if isinstance(c, list):
            for b in c:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    yield b.get("name"), b.get("input") or {}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("transcript_dirs", nargs="+")
    ap.add_argument("--pkg-root", action="append", required=True,
                    help="a directory the packages were prepared in (as given, or its absolute path)")
    a = ap.parse_args()
    roots = {x for r in a.pkg_root for x in (r.rstrip("/"), os.path.abspath(r))}
    pkg_re = re.compile(r"(?<![\w./-])((?:%s)/[\w.-]+)" % "|".join(map(re.escape, sorted(roots))))
    for d in a.transcript_dirs:
        for f in sorted(glob.glob(os.path.join(d, "agent-*.jsonl"))):
            meta = json.load(open(f[:-6] + ".meta.json")) if os.path.exists(f[:-6] + ".meta.json") else {}
            label = meta.get("label") or meta.get("description") or os.path.basename(f)
            calls = list(tool_calls(f))
            pkg = None
            for _, inp in calls:  # the package path from the agent's own first commands
                m = pkg_re.search(json.dumps(inp))
                if m:
                    pkg = m.group(1)
                    break
            out, net, web = set(), [], []
            for name, inp in calls:
                if name in WEB_TOOLS:
                    web.append(name)
                if name in ("Write", "Edit", "NotebookEdit", "MultiEdit"):
                    blob = str(inp.get("file_path") or inp.get("notebook_path") or "")  # not the code written
                else:
                    blob = " ".join(str(v) for v in inp.values())
                if NET_RE.search(blob):
                    net.append(blob[:120])
                for p in PATH_RE.findall(blob):
                    if pkg and (p == pkg or p.startswith(pkg + "/")):
                        continue
                    if p.startswith(ALLOWED_PREFIX):
                        continue
                    out.add(p)
            status = "CLEAN" if not (out or net or web) else "CHECK"
            print(f"{status} {label}: {len(calls)} calls, pkg={pkg}")
            for p in sorted(out)[:15]:
                print("     outside:", p)
            for x in net[:5]:
                print("     network/install:", x)
            if web:
                print("     web tools:", web)


if __name__ == "__main__":
    main()
