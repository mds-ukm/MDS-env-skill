#!/usr/bin/env bash
# Source build of GROMACS tuned to the detected CPU SIMD level and GPU.
# Used by setup.sh --build-gromacs and by docker/Dockerfile.gpu.
# Needs: cmake >= 3.18, a C++17 compiler, and nvcc for --gpu cuda (all available from conda-forge).
set -euo pipefail
VER=2026.3 SIMD=AUTO GPU=none PREFIX=/usr/local/gromacs JOBS=$(nproc 2>/dev/null || sysctl -n hw.ncpu)
while [[ $# -gt 0 ]]; do
  case "$1" in
    --source) ;;
    --version) VER="$2"; shift ;;
    --simd) SIMD="$2"; shift ;;
    --gpu) GPU="$2"; shift ;;
    --prefix) PREFIX="$2"; shift ;;
    --jobs) JOBS="$2"; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac; shift
done

WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
cd "$WORK"
curl -fsSL "https://ftp.gromacs.org/gromacs/gromacs-${VER}.tar.gz" -o gmx.tgz
tar -xzf gmx.tgz && cd "gromacs-${VER}" && mkdir build && cd build

FLAGS=(-DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX"
       -DGMX_BUILD_OWN_FFTW=ON -DGMX_MPI=OFF -DGMX_OPENMP=ON
       -DREGRESSIONTEST_DOWNLOAD=OFF -DGMX_SIMD="$SIMD")
[[ "$GPU" == "cuda" ]] && FLAGS+=(-DGMX_GPU=CUDA)

echo "cmake ${FLAGS[*]}"
cmake .. "${FLAGS[@]}"
make -j"$JOBS"
make install
mkdir -p "$PREFIX/share/gromacs" && echo "cmake ${FLAGS[*]}" > "$PREFIX/share/gromacs/build-flags.txt"
echo "GROMACS ${VER} installed to $PREFIX. Source $PREFIX/bin/GMXRC to use it."
