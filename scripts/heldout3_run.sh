#!/bin/bash
# The third held-out run, as results/heldout3_protocol.md fixes it.
#
#   ROOT=/path/to/root bash scripts/heldout3_run.sh
#
# Run from the root of an archive of the commit that adds results/heldout3_freeze.txt (git archive: it
# has no .git), with ROOT a directory that holds the dataset (ROOT/data/nebius) and the clones
# (ROOT/repos), and room for the run (ROOT/dyn, ROOT/work_heldout3). After any stop, start it again
# with the same command. It checks that the files here are the frozen ones and that the harness is the
# second set's, then the interpreters, the harness settings and the dataset (with CHECK_ONLY=1 it stops
# there); extracts the set once with the frozen extractor (a later start reuses that extraction,
# checked against its hashes); and grades it with the frozen harness, logging the free disk space
# every minute to ROOT/dyn/heldout3_disk.log. A later start keeps the results of the tasks that
# finished; a result that does not parse (a stop during its write) is deleted, so that its task runs
# again.
set -u
[ $# -eq 0 ] || { echo "the command is fixed by the protocol: no arguments"; exit 19; }
: "${ROOT:?set ROOT}"
export GHOST_DATA=$ROOT/data/nebius GHOST_REPOS=$ROOT/repos GHOST_WORK=$ROOT/work_heldout3
T=$ROOT/dyn/tasks_heldout3; O=$ROOT/dyn/out_heldout3; M=$ROOT/dyn/tasks_heldout3.sha256
REC=results/heldout3_freeze.txt
mkdir -p "$ROOT/dyn"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

block() {  # block NAME FILE: the lines of FILE's block "NAME:", up to the next empty line
  sed -n "/^$1:\$/,/^\$/p" "$2" | sed '1d;/^$/d;s/^  //'
}
check() {  # check HASHES DIR: every file HASHES lists, under DIR, has its hash (malformed lines fail)
  [ -s "$1" ] && (cd "$2" && sha256sum -c --strict --quiet) < "$1"
}

test -f $REC || { echo "no freeze record in $(pwd)"; exit 10; }
grep '^harness commit:\|^protocol commit:' $REC
block sha256 $REC > "$TMP/files"
check "$TMP/files" . || { echo "files here differ from the freeze record"; exit 12; }
echo "frozen files: as recorded ($(wc -l < "$TMP/files"))"
# the harness must be the second set's, file for file (less that set's own list, protocol and selection
# script), so that the two sets can be pooled
block sha256 results/heldout2_freeze.txt | grep -v -e ' results/heldout2_tasks\.json$' \
  -e ' results/heldout2_protocol\.md$' -e ' scripts/heldout2_tasks\.py$' > "$TMP/second"
check "$TMP/second" . || { echo "files here differ from the second set's freeze record"; exit 17; }
echo "the second set's harness files: as recorded there ($(wc -l < "$TMP/second"))"
block dataset $REC > "$TMP/data"
check "$TMP/data" "$GHOST_DATA" || { echo "the dataset in $GHOST_DATA differs from the record"; exit 18; }
echo "dataset: as recorded ($(wc -l < "$TMP/data") files)"
# the second run's interpreters and the harness's default settings
echo "set: $(env | grep -E '^(GHOST_|UV_|PIP_)' | sed 's/=.*//' | sort | tr '\n' ' ')"
for v in GHOST_PY GHOST_EXCLUDE_NEWER GHOST_UV GHOST_KEEP UV_INDEX_URL UV_EXTRA_INDEX_URL UV_DEFAULT_INDEX \
         UV_INDEX UV_EXCLUDE_NEWER UV_FIND_LINKS; do
  [ -z "${!v+x}" ] || { echo "$v is set: the protocol runs the harness's settings at their defaults"; exit 18; }
done
pyv=$(python3 --version 2>&1); uvv=$(uv --version 2>/dev/null | cut -d' ' -f1-2)
t39=$(uv python find --managed-python cpython@3.9.25 2>/dev/null) && t39v=$("$t39" --version 2>&1) || t39v="none"
echo "harness: $pyv; uv: $uvv; tasks: $t39v"
[ "$pyv" = "Python 3.13.18" ] && [ "$uvv" = "uv 0.11.32" ] && [ "$t39v" = "Python 3.9.25" ] \
  || { echo "not the second run's interpreters (Python 3.13.18, uv 0.11.32, Python 3.9.25)"; exit 18; }
[ "${CHECK_ONLY:-}" = 1 ] && { echo "CHECK_ONLY=1: checks passed; nothing extracted or run"; exit 0; }

extract() {  # extract the set into $1 (made afresh) with the frozen extractor
  rm -rf "$1"
  echo "extract start $(date -u +%FT%TZ) into $1"
  nice python3 scripts/dyn_extract.py results/heldout3_tasks.json "$1" --ids results/heldout3_tasks.json || exit 11
  sync
  echo "extract end $(date -u +%FT%TZ)"
}
if [ ! -s $M ]; then
  # first start: nothing of the run exists yet (a hash list left empty by a stop just after it was
  # written counts as none, as long as no result exists)
  test -e $O && { echo "results exist before the first extraction: $O"; exit 13; }
  extract $T
  { (cd $T && sha256sum order.json *.pkl) > $M.tmp && sync && mv $M.tmp $M && sync; } \
    || { echo "could not record the inputs' hashes in $M"; exit 14; }
  echo "inputs: $(wc -l < $M) files; sha256 of their hash list: $(sha256sum < $M | cut -c1-64)"
elif check $M $T && [ "$(grep -c '\.pkl$' $M)" -eq "$(cd $T && ls *.pkl | wc -l)" ]; then
  echo "inputs: as extracted ($(wc -l < $M) files; sha256 of their hash list: $(sha256sum < $M | cut -c1-64))"
else
  # a file of the extraction did not survive (a stop before its blocks reached the disk): the
  # extraction is deterministic, so extract again and require the recorded hashes
  echo "inputs differ from their hashes in $M: extracting again, to the same hashes or not at all"
  extract $T.again
  check $M $T.again && [ "$(grep -c '\.pkl$' $M)" -eq "$(cd $T.again && ls *.pkl | wc -l)" ] \
    || { echo "the new extraction differs from $M too"; exit 15; }
  rm -rf $T && mv $T.again $T && sync
  echo "inputs: extracted again, as recorded ($(wc -l < $M) files; sha256 of their hash list: $(sha256sum < $M | cut -c1-64))"
fi
python3 - $T/order.json results/heldout3_tasks.json <<'PY' || exit 16
import json, sys
a = json.load(open(sys.argv[1]))
b = [d if isinstance(d, str) else d["instance_id"] for d in json.load(open(sys.argv[2]))]
print("order.json lists exactly the third held-out set, in order:", a == b)
sys.exit(0 if a == b else 1)
PY
if [ -d $O ]; then
  python3 - $O <<'PY'
import glob, json, os, sys
bad = []
for f in sorted(glob.glob(os.path.join(sys.argv[1], "*.json"))):
    try:
        with open(f) as fh:
            json.load(fh)
    except ValueError:
        bad.append(f)
for f in bad:
    os.remove(f)
print("results kept:", len(glob.glob(os.path.join(sys.argv[1], "*.json"))),
      "; results that did not parse, deleted so their tasks run again:", [os.path.basename(f) for f in bad])
PY
fi
# the disk log the first protocol's rules read (scripts/heldout_rules.py), every minute while the run goes
( while :; do echo "$(date -u +%FT%TZ) $(df -B1M --output=avail / | tail -1 | tr -d ' ')"; sync; sleep 60; done \
    >> "$ROOT/dyn/heldout3_disk.log" ) &
DISKLOG=$!
trap 'kill $DISKLOG 2>/dev/null; rm -rf "$TMP"' EXIT
CMD="python3 scripts/dyn_run.py $T $O --workers 4 --timeout-scale 2"
echo "run start $(date -u +%FT%TZ); disk: $(df -h / | tail -1)"
echo "command: nice $CMD"
nice $CMD
rc=$?
sync
echo "run end $(date -u +%FT%TZ) rc=$rc; disk: $(df -h / | tail -1)"
exit $rc
