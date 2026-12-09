"""Shared loaders for the nebius SWE-agent trajectories and SWE-bench-extra metadata."""

from __future__ import annotations

import os
import sys

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DATA = os.environ.get("GHOST_DATA", "/tmp/claude-0/s/682167816027/scratchpad/data/nebius")
REPOS = os.environ.get("GHOST_REPOS", "/tmp/claude-0/s/682167816027/scratchpad/repos")
TRAJ_GLOB = os.path.join(DATA, "train-*.parquet")
META = os.path.join(DATA, "swe_bench_extra.parquet")


def con() -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    c.execute(f"create view t as select * from read_parquet('{TRAJ_GLOB}', filename=true)")
    c.execute(f"create view e as select * from read_parquet('{META}')")
    return c


def root_for(repo: str) -> str:
    return "/" + repo.split("/", 1)[1]
