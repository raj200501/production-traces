export const meta = {
  name: 'llm-fill-reconstructions',
  description: 'One agent per work package fills the unwitnessed lines of a trace-derived repository reconstruction',
  phases: [{ title: 'Fill', detail: 'one agent per package, workspace-confined' }],
}
const SCHEMA = {
  type: 'object',
  properties: {
    check_output: { type: 'string', description: 'final line printed by python3 check.py' },
    check_ok: { type: 'boolean' },
    test_summary: { type: 'string', description: 'summary line of the last pytest run' },
    files_written: { type: 'array', items: { type: 'string' } },
    gap_lines_code: { type: 'integer', description: 'gap lines filled with code' },
    gap_lines_blank: { type: 'integer', description: 'gap lines left blank' },
    unsure: { type: 'string' },
    stayed_in_workspace: { type: 'boolean', description: 'true if you never read or listed anything outside the workspace' },
  },
  required: ['check_ok', 'check_output', 'test_summary', 'gap_lines_code', 'stayed_in_workspace'],
}
const prompt = (pkg) => `You are taking part in a controlled experiment on reconstructing software environments from partial records. Your workspace is the directory:

${pkg}

Hard constraints (the experiment is invalid if any is broken):
- Read, list, search and write ONLY inside that workspace directory. Do not open, list, grep or glob any other path on this machine (no other directories under /tmp, no home directories, no site-packages, no caches) — other locations contain the answer key.
- No network access of any kind: no pip/uv installs, no web search or fetch, no git clone.
- Do not reproduce the original open-source project from memory. Reconstruct the missing code only from the evidence in the workspace (visible code, tests, test data, the issue text). Treat it as a private codebase you have never seen.

Instructions: read TASK.md in the workspace and do exactly what it says. Use the interpreter given in TASK.md to run the tests (it has the third-party dependencies installed; the project itself is deliberately not installed). Keep working until \`python3 check.py\` (run from the workspace directory) prints OK and the tests behave as TASK.md describes.

When you finish, report: the final output of check.py; the test summary line from your last pytest run; which files you wrote; how many gap lines you filled with code versus left blank; anything you were unsure about; and whether you stayed inside the workspace the whole time.`
const pkgs = args.packages
log(`${pkgs.length} packages`)
const results = await pipeline(pkgs, (pkg) =>
  agent(prompt(pkg), { label: 'fill:' + pkg.split('/').pop(), phase: 'Fill', schema: SCHEMA })
    .then((r) => ({ pkg, ...(r || { failed: true }) })))
return results
