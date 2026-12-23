# Related work

Part of [Ghost repos](../README.md).

## Related work

* **Trace to environment.** Terminal-Universe (arXiv 2609.04148) replays the file operations of
  359,593 public CLI and software-engineering trajectories into partial workspaces, and a completion
  agent supplies the missing files and dependencies (68,263 environments, their Table 12). An
  agentic judge with read-only tools found replay-only workspaces sufficient for 20.1% of SWE
  repositories and 77.1% after completion (40.2% and 93.5% for terminal environments, their Table
  2); a manual check of 30 terminal completions found no task solutions (their Appendix B.1). Those
  SWE repositories are public, the setting in which Finding 3 shows that completion can be
  recitation. SWE-World (arXiv 2602.03419) replaces Docker with models trained on real rollouts. Its
  reward model, which sees the gold patch and the tests, agrees with Docker at accuracy 0.754 to
  0.770 and precision 0.779 to 0.780 (their Table 4): about one run in five that it scores as
  correct fails in Docker. With a reward model that does not reason first, the RL policy learned to
  submit "short, invalid solutions that are mistakenly flagged as correct" (their Section 7.2).
  Trace2Eval (arXiv 2611.06506) recovers workspaces for 129 tasks from 20,000 online coding-agent
  traces: a mocker agent fills partly seen files, and recovery is judged by replaying the recorded
  tool calls (mean score 0.9175) and by human review (82.6% accepted). SWE-Together (arXiv
  2606.29957) turns 11,260 recorded sessions into 109 tasks after an LLM screen rejects sessions
  whose deliverable depends on external state. Of the four, only SWE-World compares its rewards with
  real execution. Trace2Eval leaves unavailable private inputs as "explicit gaps" and
  Terminal-Universe rejects tasks whose workspace is broken, but both do so while building; no
  grader abstains on a run that touched what its environment lacks, so none can separate the errors
  an environment could have flagged from silent ones. None tests completed code for recall of the
  original repository.
* **Abstention and reward hacking.** The abstaining grader is a selective classifier (Chow 1970,
  IEEE Trans. Inf. Theory 16(1); El-Yaniv and Wiener 2010, JMLR 11; Geifman and El-Yaniv 2017, arXiv
  1705.08500). Its silent-error rate and coverage are that literature's selective risk and coverage,
  and the selection effect is the bias abstention adds to a reward. Editing the filler or the tests
  to pass is reward hacking (Skalse et al. 2022, arXiv 2209.13085).
* **Simulated environments and their fidelity.** ToolEmu (arXiv 2309.15817), StableToolBench (arXiv
  2403.07714), DreamGym (arXiv 2511.03773), WebWorld (arXiv 2602.14721) report gains from simulated
  environments; world-model fidelity on state changes is limited (arXiv 2406.06485).
* **Benchmark and grader validity.** SWE-bench Verified annotations, ImpossibleBench (arXiv
  2510.20270) on tests that contradict the specification, and analyses of SWE-bench trajectories
  (arXiv 2503.12374) show that graders, not just agents, fail.

## Relation to trace-contract

The README's section of the same name (at `0d22afc`), with its words unchanged.
[`trace-contract`](https://github.com/raj200501/trace-contract) is about the verifier side of a
single task: correction-aware verifiers, triage of false accepts and false rejects, sandboxed
grading and Harbor export. This repository is about the environment side: what a trace alone lets
you rebuild, how wrong a grader built on it can be, how to make it abstain instead of guessing, what
an owner must disclose, and whether LLM completion hides the gap by remembering public code. The
code shares nothing with it.
