"""ghostrepo: rebuild the part of a repository that an agent trace witnessed.

A production trace of a coding agent records what the agent *saw* (file views, search
hits, diffs, tracebacks) but not the repository itself. ``ghostrepo`` turns a trace into a
*witnessed world*: line-addressed facts about the repository's base state, each with its
provenance, and measures how much of a task's environment that world contains.
"""

__version__ = "0.1.0"
