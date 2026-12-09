# production-traces

Work in progress: **ghost repos** — how much of a coding agent's environment can be rebuilt from the
production trace alone (no access to the private repository), measured against ground truth.

* `ghostrepo/` — trace parser that replays an agent's view of the repo into line-addressed base-state facts
  (tracks the agent's own edits so post-edit views still map to base lines), plus ground-truth helpers.
* `scripts/fidelity.py` — scores every recovered line against the real repo at the base commit.
  First check (150 random SWE-agent trajectories): 34,590 of 34,592 recovered lines exact (99.994%).
* `tests/` — parser unit tests.
