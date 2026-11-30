#!/usr/bin/env bash
# Checkpoint-resume self-test. OPT-IN, separate from setup; Claude asks before running it.
# Proves the configured checkpoint storage really lets an interrupted GROMACS run continue.
# Uses a tiny synthetic water box (no user data).
#
#   bash scripts/mds_resume_selftest.sh                 # automatic: start, kill -9, sync,
#                                                       # wipe scratch, restore, continue, check
#   bash scripts/mds_resume_selftest.sh --phase start   # real-world test (e.g. Colab): start the
#                                                       # run + mds-sync --watch, then YOU kill the
#                                                       # session (Runtime > Disconnect and delete runtime)
#   bash scripts/mds_resume_selftest.sh --phase resume  # in the new session, after setup:
#                                                       # restore, continue, check
# Needs: setup_storage.py done (config/storage.env). Result: results/<run>/resume_selftest.json
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PHASE=full NSTEPS=50000 KILL_AFTER=20
while [[ $# -gt 0 ]]; do
  case "$1" in
    --phase) PHASE="$2"; shift ;;
    --nsteps) NSTEPS="$2"; shift ;;
    --kill-after) KILL_AFTER="$2"; shift ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac; shift
done

[[ -f "$HERE/config/storage.env" ]] || { echo "Run scripts/setup_storage.py first." >&2; exit 1; }
# shellcheck disable=SC1091
source "$HERE/config/storage.env"
SYNC="bash $HERE/bin/mds-sync" RESTORE="bash $HERE/bin/mds-restore"
if [[ -n "${GMX:-}" ]]; then :
elif command -v micromamba >/dev/null && micromamba env list | grep -qE '(^|\s)mds-md(\s|$)'; then GMX="micromamba run -n mds-md gmx"
elif command -v gmx >/dev/null; then GMX=gmx
else echo "gmx not found: run setup first" >&2; exit 1; fi

RUN="$MDS_CKPT_DIR/mds-selftest"
if [[ -f "$HERE/results/.current_run" ]]; then OUT="$HERE/results/$(cat "$HERE/results/.current_run")"
else OUT="$HERE/results/selftest-$(date -u +%Y%m%d-%H%M%S)"; fi
mkdir -p "$OUT"
NT=$(nproc 2>/dev/null || sysctl -n hw.ncpu)
log() { echo "[selftest] $*" >&2; }

build() {
  mkdir -p "$RUN"; cd "$RUN"
  printf '#include "oplsaa.ff/forcefield.itp"\n#include "oplsaa.ff/spce.itp"\n[ system ]\nselftest\n[ molecules ]\n' > topol.top
  printf 'define=-DFLEXIBLE\nintegrator=steep\nnsteps=300\ncutoff-scheme=Verlet\ncoulombtype=PME\nrcoulomb=1.0\nrvdw=1.0\n' > em.mdp
  printf 'integrator=md\ndt=0.002\nnsteps=%s\ncutoff-scheme=Verlet\ncoulombtype=PME\nrcoulomb=1.0\nrvdw=1.0\ntcoupl=V-rescale\ntc-grps=System\ntau_t=0.1\nref_t=300\ngen_vel=yes\ngen_seed=1\nnstlog=5000\nnstenergy=0\n' "$NSTEPS" > md.mdp
  { $GMX -quiet solvate -cs spc216.gro -box 3 3 3 -o box.gro -p topol.top
    $GMX -quiet grompp -f em.mdp -c box.gro -p topol.top -o em.tpr -maxwarn 1
    $GMX -quiet mdrun -deffnm em -ntmpi 1 -ntomp "$NT"
    $GMX -quiet grompp -f md.mdp -c em.gro -p topol.top -o md.tpr -maxwarn 1; } > build.log 2>&1
}

start_run() {  # checkpoint every 0.05 min (3 s) so an interruption lands between checkpoints
  cd "$RUN"
  $GMX -quiet mdrun -s md.tpr -deffnm md -cpt 0.05 -ntmpi 1 -ntomp "$NT" > run1.out 2>&1 &
  echo $!
}

last_ckpt_step() { grep -o "Writing checkpoint, step [0-9]*" "$1" 2>/dev/null | tail -1 | grep -o "[0-9]*$" || echo 0; }

resume_and_check() {
  cd "$HERE"   # never sit inside the directory we are about to delete
  local t0; t0=$(date +%s)
  local restored_ok=true
  if [[ "$MDS_CKPT_DIR" != "$MDS_CKPT_DEST" ]]; then
    # cloud modes: simulate a fresh machine. Local scratch copy is deleted; only the synced copy survives.
    [[ "$PHASE" == full ]] && rm -rf "${RUN:?}"
    $RESTORE >/dev/null
  fi
  [[ -f "$RUN/md.cpt" ]] || { restored_ok=false; log "no checkpoint found after restore"; }
  cd "$RUN" || exit 1
  local ck_step
  ck_step=$($GMX -quiet dump -cp md.cpt 2>/dev/null | awk -F'= *' '/^step = /{print $2; exit}' || true)
  log "restored checkpoint at step ${ck_step:-?}; continuing"
  local ok=false
  if $GMX -quiet mdrun -s md.tpr -deffnm md -cpi md.cpt -ntmpi 1 -ntomp "$NT" > run2.out 2>&1 \
     && grep -q "Restarting from checkpoint\|Reading checkpoint file" md.log && [[ -f md.gro ]]; then ok=true; fi
  python3 - "$OUT/resume_selftest.json" "$PHASE" "$restored_ok" "$ok" "${ck_step:-0}" "$NSTEPS" "$(( $(date +%s) - t0 ))" "${MDS_CKPT_DEST}" <<'PY'
import json, sys, time
out, phase, restored, ok, ck, nsteps, secs, dest = sys.argv[1:]
mode = "cloud" if ":" in dest or "/drive/" in dest else "local"
res = {"schema": "mds-resume-selftest/1", "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
       "phase": phase, "storage_kind": mode, "checkpoint_restored": restored == "true",
       "resumed_from_step": int(ck or 0), "target_steps": int(nsteps), "completed": ok == "true",
       "restore_and_finish_s": int(secs), "passed": restored == "true" and ok == "true"}
import os
if os.environ.get("KILL_STEP"):
    res["last_local_checkpoint_step"] = int(os.environ["KILL_STEP"])
    res["steps_lost"] = max(0, res["last_local_checkpoint_step"] - res["resumed_from_step"])
json.dump(res, open(out, "w"), indent=2)
print("[selftest] {}: restored={} resumed_from_step={} completed={}".format(
    "PASS" if res["passed"] else "FAIL", res["checkpoint_restored"], res["resumed_from_step"], res["completed"]))
PY
}

case "$PHASE" in
  full)
    log "building test system in $RUN"; build
    PID=$(start_run); log "run started (pid $PID); interrupting with kill -9 after ${KILL_AFTER}s"
    sleep "$KILL_AFTER"; $SYNC >/dev/null
    kill -9 "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true
    pkill -9 -f "mdrun -s md.tpr -deffnm md -cpt" 2>/dev/null || true
    KILL_STEP=$(last_ckpt_step "$RUN/md.log"); export KILL_STEP
    log "interrupted after checkpoint at step $KILL_STEP (last local checkpoint; the synced one may be older)"
    resume_and_check ;;
  start)
    log "building test system in $RUN"; build
    PID=$(start_run)
    log "run started (pid $PID). Syncing checkpoints every 30 s."
    log "Wait ~2 minutes, then kill the session/VM. In the new session: setup, setup_storage, then --phase resume."
    $SYNC --watch 30 ;;
  resume)
    resume_and_check ;;
  *) echo "unknown phase $PHASE" >&2; exit 2 ;;
esac

# Refresh the run report (if one is active) so it includes this result.
[[ -f "$HERE/results/.current_run" ]] && python3 "$HERE/scripts/mds_report.py" finalize >/dev/null || true
