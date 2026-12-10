"""Audit the transcripts of LLM-fill agents: did any tool call reach outside the agent's package?

Flags every absolute path in a tool call that is not under the package directory (system binaries
and /dev/null aside), any network or install command, and any web tool. Prints one line per agent.

Usage: python scripts/audit_fill_agents.py TRANSCRIPT_DIR [TRANSCRIPT_DIR ...]
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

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
    for d in sys.argv[1:]:
        for f in sorted(glob.glob(os.path.join(d, "agent-*.jsonl"))):
            meta = json.load(open(f[:-6] + ".meta.json")) if os.path.exists(f[:-6] + ".meta.json") else {}
            label = meta.get("label") or meta.get("description") or os.path.basename(f)
            calls = list(tool_calls(f))
            pkg = None
            for _, inp in calls:  # the package path from the agent's own first commands
                m = re.search(r"(/tmp/[\w/.-]*/llmfill/pkg\w*/[\w.-]+)", json.dumps(inp))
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
