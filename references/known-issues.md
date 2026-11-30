# Known issues and how the skill handles them

## MGLTools / AutoDockTools needs Python 2.7
MGLTools 1.5.7 is the last release and is built on Python 2.7. It cannot share an environment
with Python 3 packages (RDKit, Meeko, PyMOL 3).
- **Default:** use Meeko (`mk_prepare_ligand.py`, `mk_prepare_receptor.py`) in the `mds-dock`
  env. Meeko is maintained by the Forli lab, the AutoDock developers, and writes PDBQT for Vina and AD4.
- **Opt-in:** `--with-mgltools` creates a separate `mds-mgltools` env from bioconda.
  linux-64 and osx-64 only. On Apple Silicon it uses Rosetta (`CONDA_SUBDIR=osx-64`).
  No aarch64 Linux build exists, so it is skipped there with a message.
- Never put `python=2.7` in `dock.yml`.

## ChimeraX licence
UCSF ChimeraX is free for academic/non-commercial use but its licence does not allow
redistribution, and the download requires accepting the licence on the UCSF site.
- The skill never downloads, bundles, or bakes ChimeraX into a Docker image.
- `setup.sh` prints the download URL; the user installs it; `verify.py` then detects it
  (`chimerax`, `ChimeraX`, or the macOS app path) and reports PASS, or SKIPPED if absent.
- PyMOL open-source (BSD-like licence) is the default visualiser and is installed headless.

## Google Colab
- No persistent storage: `/content` and anything installed is lost when the runtime resets.
  `setup.sh --colab-cache /content/drive/MyDrive/mds-cache` tars each env to Drive after the
  first install and restores it in later sessions (about 1 to 2 minutes instead of 5 to 10).
- No system conda and no root-installed GROMACS: the skill installs micromamba into
  `/content/micromamba` and runs tools with `!micromamba run -n mds-md gmx ...`. It does **not**
  replace Colab's kernel Python (avoids `condacolab`'s forced kernel restart).
- GPU depends on the runtime type chosen in the Colab UI. Detection re-runs every session,
  so a CPU runtime gets the CPU GROMACS build.
- Colab's driver CUDA version changes over time; the conda-forge CUDA build needs driver
  CUDA >= 12.9; on older drivers setup.sh falls back to the CPU build and says so.

## GROMACS performance mismatch
- conda-forge builds target a portable SIMD level. On AVX-512 hosts this can leave
  performance unused. `verify.py` compares the build's SIMD with the CPU and suggests
  `--build-gromacs`.
- A CUDA build on a machine without a working driver fails at `mdrun`, not at install;
  `setup.sh` therefore only picks CUDA when `nvidia-smi` works and driver CUDA >= 12.9.
- Apple Silicon: no Metal backend in GROMACS; CPU (ARM_NEON_ASIMD) build is used.

## Dependency conflicts found while pinning (30 Nov 2026)
These were found by `tests/solve_envs.py`, not by installing and hitting errors.
- **Vina 1.2.7 vs RDKit 2026.09.** Vina links Boost 1.86, RDKit 2026.09 links Boost 1.90.
  RDKit is pinned to 2026.03 (Boost 1.86). Revisit when Vina is rebuilt.
- **GROMACS CUDA vs the docking stack.** The conda-forge `nompi_cuda` build depends on
  `cuda-toolkit 12.9`, whose `nsight-compute` needs krb5 1.21, while the RDKit stack needs
  krb5 1.22. Hence two environments (`mds-md`, `mds-dock`) instead of one.
- **Meeko 0.8 on ARM.** Meeko 0.8 needs ProDy; conda-forge has no ARM ProDy for Python 3.12
  (the solver silently falls back to Meeko 0.5.0 if unpinned). On ARM, setup.sh installs
  ProDy 2.6.1 and Meeko 0.8.0 from PyPI, compiling ProDy with conda-forge `compilers`.
  Meeko's PyPI package declares no dependencies, so scipy/gemmi/rdkit stay in conda.
- **AutoDock4** exists only for linux-64 and osx-64 on bioconda. Skipped on ARM.

## Checkpoint storage
- **Colab local disk is wiped on reset**, so Google Drive is the default there and choosing
  local prints a warning. The Drive mount needs the user's interactive sign-in in the
  notebook, so the script asks the user to run `drive.mount()` if it cannot do it itself.
- **Headless VPS/Docker + Google Drive:** rclone's OAuth needs a browser; use
  `rclone authorize "drive"` on a machine with one and paste the token into `rclone config`.
- **Docker local mode** must use a bind mount or volume, or checkpoints die with the container.
- **Don't checkpoint straight onto a FUSE/network mount.** Runs write to local scratch and
  `mds-sync` copies; `*.tmp` files are excluded so half-written files are not uploaded.
- The skill never stores cloud credentials; rclone keeps them in the user's own rclone.conf.

## Native Windows
Out of scope natively. `setup.sh` stops, prints the short version and points to
`references/windows-wsl2.md`; `scripts/check_windows.ps1` reports readiness without
changing anything. The skill never runs `wsl --install` itself (it changes Windows features
and needs a restart). Inside WSL2 the skill behaves as `local` Linux. Pitfalls handled:
- WSL1 is detected and refused (no real kernel, very slow I/O).
- Running from `/mnt/c` is detected and warned about (Windows-drive I/O is far slower).
- `systemd-detect-virt` reports `wsl`, which would otherwise look like a VM; WSL is checked first.
- `nvidia-smi` lives in `/usr/lib/wsl/lib` and may not be on PATH; detection looks there.
- Installing a Linux NVIDIA driver inside WSL breaks CUDA; the guide says not to.
