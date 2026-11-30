#!/usr/bin/env bash
# mds-benchmark: OPT-IN, separate from setup. A short, standard GROMACS performance test
# on a synthetic water box (no user data), reporting ns/day for CPU and, if available, GPU.
# Claude must ask before running it: it uses all CPU cores/GPU for a few minutes.
#
#   bash scripts/mds_benchmark.sh [--box 6] [--nsteps 10000] [--cpu-only] [--threads N]
#
# System: SPC/E water from GROMACS's bundled spc216.gro in a cubic box (6 nm, about 21,600
# atoms), OPLS-AA, PME, 1.0 nm cut-offs, 2 fs steps, V-rescale 300 K. Built fresh with
# gmx solvate + grompp, so it needs no download and is identical on every machine.
# Results go to the active run report (results/<run_id>/benchmark.json) if one exists,
# else to results/benchmark-<time>/. Nothing is uploaded.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BOX=6 NSTEPS=10000 CPU_ONLY=0 THREADS=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --box) BOX="$2"; shift ;;
    --nsteps) NSTEPS="$2"; shift ;;
    --cpu-only) CPU_ONLY=1 ;;
    --threads) THREADS="$2"; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac; shift
done

# How to call gmx: $GMX override > mds-md env > gmx on PATH
if [[ -n "${GMX:-}" ]]; then :
elif command -v micromamba >/dev/null && micromamba env list | grep -qE '(^|\s)mds-md(\s|$)'; then GMX="micromamba run -n mds-md gmx"
elif command -v gmx >/dev/null; then GMX=gmx
else echo "gmx not found: run setup first" >&2; exit 1; fi
THREADS=${THREADS:-$(nproc 2>/dev/null || sysctl -n hw.ncpu)}

if [[ -f "$HERE/results/.current_run" ]]; then OUT="$HERE/results/$(cat "$HERE/results/.current_run")"
else OUT="$HERE/results/benchmark-$(date -u +%Y%m%d-%H%M%S)"; fi
WORK="$OUT/benchmark"; mkdir -p "$WORK"; cd "$WORK"

# ---- build the system (deterministic) ----------------------------------------
cat > topol.top <<'TOP'
#include "oplsaa.ff/forcefield.itp"
#include "oplsaa.ff/spce.itp"
[ system ]
mds-benchmark water box
[ molecules ]
TOP
cat > em.mdp <<'MDP'
define     = -DFLEXIBLE   ; flexible water during minimisation avoids SETTLE warnings
integrator = steep
nsteps     = 500
emtol      = 1000
cutoff-scheme = Verlet
coulombtype = PME
rcoulomb   = 1.0
rvdw       = 1.0
MDP
cat > md.mdp <<MDP
integrator    = md
dt            = 0.002
nsteps        = ${NSTEPS}
cutoff-scheme = Verlet
coulombtype   = PME
rcoulomb      = 1.0
rvdw          = 1.0
constraints   = h-bonds
tcoupl        = V-rescale
tc-grps       = System
tau_t         = 0.1
ref_t         = 300
gen_vel       = yes
gen_temp      = 300
gen_seed      = 12345
nstxout-compressed = 0
nstenergy     = 0
nstlog        = 1000
MDP
echo "[bench] building ${BOX} nm water box" >&2
$GMX -quiet solvate -cs spc216.gro -box "$BOX" "$BOX" "$BOX" -o box.gro -p topol.top > build.log 2>&1
$GMX -quiet grompp -f em.mdp -c box.gro -p topol.top -o em.tpr -maxwarn 1 >> build.log 2>&1
$GMX -quiet mdrun -deffnm em -ntmpi 1 -ntomp "$THREADS" -nb cpu >> build.log 2>&1
$GMX -quiet grompp -f md.mdp -c em.gro -p topol.top -o md.tpr -maxwarn 1 >> build.log 2>&1
ATOMS=$(sed -n '2p' box.gro | tr -d ' ')

# ---- runs --------------------------------------------------------------------
perf() { awk '/^Performance:/ {print $2}' "$1.log"; }
run() {  # run <name> <mdrun flags...>
  local name="$1"; shift
  echo "[bench] $name: $NSTEPS steps on $THREADS threads" >&2
  local t0; t0=$(date +%s)
  if $GMX -quiet mdrun -s md.tpr -deffnm "$name" -ntmpi 1 -ntomp "$THREADS" -resethway -noconfout "$@" > "$name.out" 2>&1; then
    echo "{\"name\":\"$name\",\"ok\":true,\"ns_per_day\":$(perf "$name"),\"wall_s\":$(( $(date +%s) - t0 )),\"flags\":\"$*\"}"
  else
    echo "{\"name\":\"$name\",\"ok\":false,\"error\":$(tail -5 "$name.out" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))'),\"flags\":\"$*\"}"
  fi
}
RESULTS=()
RESULTS+=("$(run cpu -nb cpu -pme cpu -bonded cpu)")
HAS_GPU=0
if [[ $CPU_ONLY == 0 ]] && $GMX -quiet --version 2>/dev/null | grep -q "GPU support:.*CUDA" \
   && { command -v nvidia-smi >/dev/null || [[ -x /usr/lib/wsl/lib/nvidia-smi ]]; }; then
  HAS_GPU=1
  RESULTS+=("$(run gpu -nb gpu -pme gpu -bonded gpu -update gpu)")
else
  echo "[bench] GPU run skipped (no CUDA build of GROMACS or no NVIDIA GPU)"
fi

python3 - "$OUT/benchmark.json" "$ATOMS" "$BOX" "$NSTEPS" "$THREADS" "$HAS_GPU" "$($GMX -quiet --version 2>&1 | grep -E 'GROMACS version|SIMD instructions|GPU support' | tr '\n' '|')" "${RESULTS[@]}" <<'PY'
import json, sys, time
out, atoms, box, nsteps, threads, has_gpu, build, *runs = sys.argv[1:]
runs = [json.loads(r) for r in runs]
cpu = next((r for r in runs if r["name"] == "cpu" and r.get("ok")), None)
gpu = next((r for r in runs if r["name"] == "gpu" and r.get("ok")), None)
res = {"schema": "mds-benchmark/1", "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
       "system": {"type": "SPC/E water, OPLS-AA, PME", "box_nm": float(box), "atoms": int(atoms),
                  "nsteps": int(nsteps), "dt_fs": 2},
       "threads": int(threads), "gromacs_build": build.strip("|").split("|"), "runs": runs,
       "gpu_speedup": round(gpu["ns_per_day"] / cpu["ns_per_day"], 2) if cpu and gpu else None}
json.dump(res, open(out, "w"), indent=2)
for r in runs:
    print("  {:<4} {}".format(r["name"], "{} ns/day".format(r["ns_per_day"]) if r.get("ok") else "FAILED"))
if res["gpu_speedup"]:
    print("  GPU speed-up: {}x".format(res["gpu_speedup"]))
print("[bench] saved {}".format(out))
PY

# Refresh the run report (if one is active) so it includes this result.
[[ -f "$HERE/results/.current_run" ]] && python3 "$HERE/scripts/mds_report.py" finalize >/dev/null || true
