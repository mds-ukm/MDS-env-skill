#!/usr/bin/env bash
# OPT-IN: legacy MGLTools 1.5.7 (AutoDockTools) in an isolated Python 2.7 environment.
# Kept apart from mds-dock because Python 2.7 cannot share a solver with Python 3 packages.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARCH=$(uname -m) SYS=$(uname -s)

if [[ "$SYS" == "Linux" && "$ARCH" != "x86_64" ]]; then
  echo "MGLTools has no $ARCH Linux build. Use Meeko (already in the mds-dock env)." >&2; exit 1
fi
if [[ "$SYS" == "Darwin" && "$ARCH" == "arm64" ]]; then
  echo "Apple Silicon: installing the osx-64 build under Rosetta 2."
  export CONDA_SUBDIR=osx-64
fi
micromamba create -y -f "${HERE}/envs/mgltools.yml"
echo "MGLTools ready. Run its tools with: micromamba run -n mds-mgltools pythonsh <script>"
