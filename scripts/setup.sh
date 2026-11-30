#!/usr/bin/env bash
# Orchestrates environment setup. Never runs simulations, docking or analysis.
#
#   bash scripts/setup.sh --plan                     # show what would happen (default)
#   bash scripts/setup.sh --apply [options]
#
# Options:
#   --gpu auto|cuda|none   GROMACS variant (default auto: from detect_env.py)
#   --build-gromacs        compile GROMACS from source, tuned to this CPU/GPU
#   --with-mgltools        also create the Python 2.7 MGLTools env (opt-in)
#   --only md|dock         set up just one of the two main environments
#   --colab-cache DIR      Colab only: cache/restore env tarballs in DIR (e.g. Google Drive)
#   --report [--label TXT] opt-in: record timings, disk, RAM, failures, lock hashes to
#                          results/<run_id>/ (local only, never uploaded); also runs verify + freeze
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE=plan GPU=auto BUILD_GMX=0 MGL=0 ONLY="" COLAB_CACHE="" DO_REPORT=0 LABEL="" ALL_ARGS="$*"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --plan) MODE=plan ;;
    --apply) MODE=apply ;;
    --gpu) GPU="$2"; shift ;;
    --build-gromacs) BUILD_GMX=1 ;;
    --with-mgltools) MGL=1 ;;
    --only) ONLY="$2"; shift ;;
    --colab-cache) COLAB_CACHE="$2"; shift ;;
    --report) DO_REPORT=1 ;;
    --label) LABEL="$2"; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac; shift
done

REPORT="${HERE}/env_report.json"
python3 "${HERE}/scripts/detect_env.py" --json > "$REPORT"
j() { python3 -c "import json,sys;d=json.load(open(sys.argv[2]));print(eval(sys.argv[1]))" "$1" "$REPORT"; }

PLATFORM=$(j 'd["platform"]')
SYSTEM=$(j 'd["os"]["system"]')
ARCH=$(j 'd["cpu"]["arch"]')
SIMD=$(j 'd["cpu"]["gmx_simd"]')
HAS_NV=$(j 'd["gpu"]["nvidia"]')
DRV_CUDA=$(j 'd["gpu"]["driver_cuda"] or "0"')
MIN_CUDA=$(python3 -c "import re,sys;print(re.search(r'min_driver_cuda:\s*\"([\d.]+)\"',open(sys.argv[1]).read()).group(1))" "${HERE}/config/tools.yaml")
IS_X86=0; [[ "$ARCH" == "x86_64" || "$ARCH" == "amd64" ]] && IS_X86=1

if [[ "$SYSTEM" == "Windows" || "$(uname -s)" == MINGW* || "$(uname -s)" == CYGWIN* || "$(uname -s)" == MSYS* ]]; then
  cat <<WIN
Native Windows detected. This skill runs inside WSL2 (Linux on Windows) and does not
install WSL for you, because that changes Windows features and needs a restart.

  1. Check readiness (read-only):  powershell -ExecutionPolicy Bypass -File scripts\check_windows.ps1
  2. Follow the guide:             references/windows-wsl2.md
     (short version: in an admin PowerShell run  wsl --install -d Ubuntu-24.04 , restart,
      then  wsl --update ; for an NVIDIA GPU install only the Windows driver)
  3. Open Ubuntu, clone the skill into your Linux home (~), and run setup.sh there.
WIN
  exit 1
fi
WSL_VER=$(j '(d.get("wsl") or {}).get("version") or 0')
if [[ "$WSL_VER" == "1" ]]; then
  echo "WSL1 detected. Convert to WSL2 first (PowerShell: wsl --set-version <distro> 2). See references/windows-wsl2.md"; exit 1
fi
if [[ "$(j '(d.get("wsl") or {}).get("cwd_on_windows_drive", False)')" == "True" || "$HERE" == /mnt/[a-z]/* ]]; then
  echo "WARNING: the skill is on a Windows drive (/mnt/...). File access there is much slower;" >&2
  echo "         clone it into your Linux home (~) instead. See references/windows-wsl2.md step 5." >&2
fi

# ---- GROMACS variant --------------------------------------------------------
ver_ge() { python3 -c "import sys;a,b=[tuple(map(int,x.split('.'))) for x in sys.argv[1:]];sys.exit(0 if a>=b else 1)" "$1" "$2"; }
GPU_WHY=""
if [[ "$GPU" == "auto" ]]; then
  if [[ "$HAS_NV" == "True" ]] && ver_ge "$DRV_CUDA" "$MIN_CUDA"; then GPU=cuda
  elif [[ "$HAS_NV" == "True" ]]; then GPU=none; GPU_WHY=" (GPU found but driver CUDA $DRV_CUDA < $MIN_CUDA: update the driver or use --build-gromacs)"
  else GPU=none; GPU_WHY=" (no NVIDIA GPU)"; fi
fi
if [[ "$GPU" == "cuda" && "$HAS_NV" != "True" ]]; then
  echo "WARNING: --gpu cuda requested but no working NVIDIA GPU found; using CPU build." >&2; GPU=none
fi
MD_FILE="${HERE}/envs/md-cpu.yml"; [[ "$GPU" == "cuda" ]] && MD_FILE="${HERE}/envs/md-gpu.yml"

# ---- docking env: ARM adjustments ------------------------------------------
DOCK_FILE="${HERE}/envs/dock.yml" AD4_NOTE="bioconda autodock 4.2.6" MEEKO_NOTE="conda-forge meeko 0.8.0"
if [[ $IS_X86 == 0 ]]; then
  AD4_NOTE="not available on $ARCH (no bioconda build); Vina's --scoring ad4 covers AD4 scoring"
  MEEKO_NOTE="PyPI meeko 0.8.0 + prody 2.6.1 built from source (no ARM conda build of prody)"
  TMP=$(mktemp -d)
  python3 - "$DOCK_FILE" "$TMP/dock.yml" "$SYSTEM" <<'PY'   # python, not sed: BSD sed on macOS lacks \n
import sys
out = []
for line in open(sys.argv[1]):
    if "autodock=" in line or "meeko=" in line or ("autogrid=" in line and sys.argv[3] != "Darwin"):
        continue
    if line.rstrip() == "  - pip":
        out.append("  - compilers\n")
    out.append(line)
    if "-r requirements.txt" in line:
        out.append(line.replace("requirements.txt", "requirements-arm.txt"))
open(sys.argv[2], "w").writelines(out)
PY
  cp "${HERE}/envs/requirements.txt" "${HERE}/envs/requirements-arm.txt" "$TMP/"
  DOCK_FILE="$TMP/dock.yml"
fi

# ---- prefix -----------------------------------------------------------------
case "$PLATFORM" in
  colab)  MAMBA_ROOT_PREFIX=/content/micromamba ;;
  docker) MAMBA_ROOT_PREFIX=${MAMBA_ROOT_PREFIX:-/opt/conda} ;;
  *)      MAMBA_ROOT_PREFIX=${MAMBA_ROOT_PREFIX:-$HOME/micromamba} ;;
esac
export MAMBA_ROOT_PREFIX

MGL_NOTE="skipped (Meeko is the default; pass --with-mgltools to add)"
if [[ $MGL == 1 ]]; then
  if [[ $IS_X86 == 1 ]]; then MGL_NOTE="separate env mds-mgltools (Python 2.7)"
  elif [[ "$SYSTEM" == "Darwin" ]]; then MGL_NOTE="separate env mds-mgltools via Rosetta (CONDA_SUBDIR=osx-64)"
  else MGL_NOTE="NOT AVAILABLE on $ARCH Linux; skipped"; MGL=0; fi
fi

cat <<PLAN
== MDS environment plan ==
Platform        : $PLATFORM ($SYSTEM/$ARCH, SIMD $SIMD)
Env root        : $MAMBA_ROOT_PREFIX
mds-md          : ${MD_FILE#$HERE/}
  GROMACS       : $( [[ $BUILD_GMX == 1 ]] && echo "source build 2026.3, GMX_SIMD=$SIMD, GPU=$GPU" || echo "conda-forge 2026.3, variant=$GPU$GPU_WHY" )
mds-dock        : envs/dock.yml$( [[ $IS_X86 == 0 ]] && echo " (ARM-adjusted copy)" )
  Vina          : conda-forge vina 1.2.7
  AutoDock4     : $AD4_NOTE
  Ligand prep   : $MEEKO_NOTE, RDKit 2026.03, Open Babel 3.2.1
  PyMOL         : pymol-open-source 3.1.0 (headless OK)
mds-mgltools    : $MGL_NOTE
ChimeraX        : not installed by this skill (UCSF licence). See references/known-issues.md
Persistent      : $( [[ "$PLATFORM" == colab ]] && echo "NO (Colab). Re-run each session${COLAB_CACHE:+, restoring from $COLAB_CACHE}" || echo yes )
PLAN
[[ "$MODE" == plan ]] && { echo; echo "Plan only. Re-run with --apply to install."; exit 0; }

# ---- optional run report ----------------------------------------------------
# R <step-name> <cmd...> : runs the command, timed and logged when --report is on.
R() { local n="$1"; shift
  if [[ $DO_REPORT == 1 ]]; then python3 "${HERE}/scripts/mds_report.py" step "$n" -- "$@"; else "$@"; fi; }
if [[ $DO_REPORT == 1 ]]; then
  export MAMBA_ROOT_PREFIX
  python3 "${HERE}/scripts/mds_report.py" start --label "$LABEL" --setup-args "$ALL_ARGS"
  # If a step fails, still write the report: failures are data for the paper.
  # shellcheck disable=SC2154  # rc is assigned inside the trap string
  trap 'rc=$?; if [[ $rc -ne 0 ]]; then python3 "${HERE}/scripts/mds_report.py" finalize || true; fi' EXIT
fi

# ---- micromamba bootstrap (user-level, no root) -----------------------------
if ! command -v micromamba >/dev/null 2>&1; then
  BIN="$MAMBA_ROOT_PREFIX/bin"; mkdir -p "$BIN"
  case "$SYSTEM/$ARCH" in
    Linux/x86_64) P=linux-64 ;; Linux/aarch64) P=linux-aarch64 ;;
    Darwin/arm64) P=osx-arm64 ;; Darwin/x86_64) P=osx-64 ;;
    *) echo "No micromamba build for $SYSTEM/$ARCH" >&2; exit 1 ;;
  esac
  R bootstrap-micromamba bash -c "curl -fsSL 'https://micro.mamba.pm/api/micromamba/${P}/latest' | tar -xj -C '$MAMBA_ROOT_PREFIX' bin/micromamba"
  export PATH="$BIN:$PATH"
fi

make_env() {  # make_env <name> <file>
  local name="$1" file="$2" cache="${COLAB_CACHE:+$COLAB_CACHE/$1.tar.gz}"
  if [[ "$PLATFORM" == colab && -n "$cache" && -f "$cache" ]]; then
    echo "Restoring $name from $cache"; mkdir -p "$MAMBA_ROOT_PREFIX/envs/$name"
    tar -xzf "$cache" -C "$MAMBA_ROOT_PREFIX/envs/$name"; return
  fi
  R "create-$name" micromamba create -y -n "$name" -f "$file" --channel-priority strict
  if [[ "$PLATFORM" == colab && -n "$cache" ]]; then
    mkdir -p "$COLAB_CACHE"; tar -czf "$cache" -C "$MAMBA_ROOT_PREFIX/envs/$name" .
    echo "Cached $name to $cache"
  fi
}

if [[ "$ONLY" != dock ]]; then
  make_env mds-md "$MD_FILE"
  if [[ $BUILD_GMX == 1 ]]; then
    BUILD_PKGS=(cmake make cxx-compiler)
    [[ $GPU == cuda ]] && BUILD_PKGS+=(cuda-nvcc cuda-cudart-dev cuda-libraries-dev)
    R gromacs-build-deps micromamba install -y -n mds-md -c conda-forge "${BUILD_PKGS[@]}"
    R gromacs-source-build micromamba run -n mds-md bash "${HERE}/scripts/install_gromacs.sh" --source --simd "$SIMD" --gpu "$GPU" \
         --prefix "$MAMBA_ROOT_PREFIX/envs/mds-md"   # overwrites the conda gmx binary in this env
  fi
fi
[[ "$ONLY" != md ]] && make_env mds-dock "$DOCK_FILE"
[[ $MGL == 1 ]] && R create-mds-mgltools bash "${HERE}/scripts/install_mgltools.sh"

if [[ $DO_REPORT == 1 ]]; then
  R verify micromamba run -n mds-dock python "${HERE}/scripts/verify.py" --report "${HERE}/verify_report.json" || true
  R freeze bash "${HERE}/scripts/freeze.sh" || true
  python3 "${HERE}/scripts/mds_report.py" finalize
  echo "Optional next steps (separate from setup, each asks first):"
  echo "  bash scripts/mds_benchmark.sh          # GROMACS ns/day, CPU vs GPU, added to this report"
  echo "  bash scripts/mds_resume_selftest.sh    # checkpoint interrupt + restore test"
fi

echo
echo "Installed. Next: micromamba run -n mds-dock python ${HERE}/scripts/verify.py --report verify_report.json"
[[ "$PLATFORM" == colab ]] && echo "Colab: in notebook cells use  !micromamba run -n mds-md gmx ...  (the kernel stays on Colab's Python)."
exit 0
