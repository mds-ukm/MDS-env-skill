---
name: mds-env-setup
description: Detect where Claude is running (local workstation, VM, VPS, Google Colab or Docker) and set up a reproducible, hardware-tuned environment for molecular dynamics and docking (GROMACS, AutoDock Vina, AutoDock4, Meeko or MGLTools, PyMOL, ChimeraX). Use when asked to install, set up, rebuild or verify an MD/docking environment. Setup only, never runs simulations, docking or analysis.
---

# MDS environment setup

This skill prepares a machine to run molecular simulation and docking. It installs, tunes and
verifies tools. It does **not** prepare structures, run docking, run MD, or analyse anything.

## Hard scope rule

Never run `gmx grompp`, `gmx mdrun`, `vina --receptor ...`, `autodock4 -p ...`,
`mk_prepare_*.py` on user files, or any analysis script. The only commands this skill runs
against the tools are the version and self-check commands under `verify:` in
`config/tools.yaml`. If the user asks for analysis, say the environment is ready and stop.

## Workflow

Follow these steps in order. Show the user the output of steps 1 and 2 before installing.
Steps 2 and 4 need the user's answers; ask, don't assume.

**Before step 3, ask once:** "Do you want a local run report (install times, disk, memory,
failures, lock-file hashes) saved in results/? It stays on this machine and is never
uploaded." If yes, add `--report --label <short name>` to step 3; setup then also runs
verify and freeze and writes `results/<run_id>/report.json` and `summary.csv`.

1. **Detect.** `python3 scripts/detect_env.py` (add `--json` for the machine-readable report).
   Reports platform (`colab`, `docker`, `vps`, `vm`, `local`) with the evidence used, OS,
   CPU architecture, GROMACS SIMD level, cores, RAM, NVIDIA GPU and driver CUDA version,
   root/sudo, and existing package managers. Standard library only; installs nothing.
2. **Plan.** `bash scripts/setup.sh --plan`. Prints the route chosen for each tool. Confirm
   with the user, and ask about the two opt-in components:
   - MGLTools (legacy AutoDockTools, Python 2.7). Default is Meeko instead.
   - ChimeraX. Never installed by the skill: the user accepts the UCSF licence and downloads it.
3. **Install.** `bash scripts/setup.sh --apply [--gpu auto|cuda|none] [--build-gromacs] [--with-mgltools] [--colab-cache DIR]`
4. **Checkpoint storage.** Always ask the user before running this step. Use these words:
   "Where should checkpoints be saved so interrupted runs can recover and continue?"
   Offer three options and recommend the platform default:
   - **Local disk** (default on local/VM/VPS/Docker). Ask for the directory. In Docker,
     remind them to bind-mount a host directory (`-v /host/ckpt:/ckpt`) or it is lost with the container.
   - **Google Drive** (default on Colab, where local disk is wiped on reset). In Colab the
     Drive mount needs the user's sign-in in the notebook. Elsewhere it uses an rclone remote.
   - **Other cloud** (S3, Google Cloud Storage, Azure Blob, OneDrive, Dropbox, Box, SFTP)
     via an rclone remote the user configures; never ask for or handle their credentials.
   Also ask how often runs should checkpoint (default 15 minutes; recorded, not applied).
   Then run `python3 scripts/setup_storage.py --mode local|gdrive|rclone [--path ...] [--remote ...] [--interval N]`.
   It creates the location, writes and reads back a test file, and writes
   `config/storage.env` plus two helpers: `mds-sync` (local scratch to storage, once or
   `--watch N`) and `mds-restore` (storage back to scratch after a reset). Tell the user to
   `source config/storage.env` in each session. The skill must **not** start, resume, or
   inspect a run: preparing where checkpoints go is the whole job.
5. **Verify.** `micromamba run -n mds-dock python scripts/verify.py --report verify_report.json`.
   Report each tool as PASS / WARN / FAIL / SKIPPED with the version found, relay any
   GROMACS hardware notes (SIMD or GPU mismatch), and the checkpoint storage check.
   A FAIL is a setup bug: fix the install.
6. **Freeze.** `bash scripts/freeze.sh` writes `lock/<timestamp>/` (explicit conda specs with
   hashes, pip freeze, `gmx --version`, env, storage and verify reports). Tell the user these
   files are what to cite or archive for reproducibility.

## Environment layout

Two main environments, deliberately separate:

| Env | File | Contents | Why separate |
|---|---|---|---|
| `mds-md` | `envs/md-cpu.yml` or `envs/md-gpu.yml` | GROMACS 2026.3 | GROMACS is a standalone binary; its CUDA build pulls the CUDA toolkit, which cannot co-solve with the RDKit stack |
| `mds-dock` | `envs/dock.yml` | Python 3.12, Vina 1.2.7, AutoDock4 4.2.6, Meeko 0.8.0, RDKit 2026.03, Open Babel 3.2.1, PyMOL 3.1.0 | Python docking stack |
| `mds-mgltools` (opt-in) | `envs/mgltools.yml` | MGLTools 1.5.7, Python 2.7 | Python 2.7 cannot share a solver with anything above |

## Platform routes (summary)

| Platform | Route |
|---|---|
| local / vm / vps (Linux, macOS, WSL2) | micromamba in `~/micromamba`, no root needed. VPS usually CPU-only |
| colab | micromamba in `/content/micromamba`; kernel Python untouched; tools via `!micromamba run -n ...`. Not persistent: re-run setup each session, or `--colab-cache /content/drive/MyDrive/mds-cache` |
| docker | build `docker/Dockerfile` (CPU) or `docker/Dockerfile.gpu` (CUDA source build). Verification runs at image build time |
| ARM (Apple Silicon, aarch64) | AutoDock4 skipped (no build), Meeko + ProDy from PyPI (no ARM conda ProDy) |
| native Windows | stop and show `references/windows-wsl2.md` (step-by-step WSL2 install, GPU/CUDA, file placement). Offer `scripts/check_windows.ps1` (read-only readiness check). Never install WSL or change Windows features yourself; the user does it and restarts |
| WSL2 | treated as `local` Linux. Stop on WSL1; warn if the skill sits under `/mnt/<drive>` |

Detail: `references/platform-matrix.md`. Pitfalls and their handling: `references/known-issues.md`.

## GROMACS tuning rules

- Pick the CUDA build only if `nvidia-smi` works **and** driver CUDA >= 12.9 (what the
  conda-forge 2026.3 CUDA build requires). Otherwise use CPU and tell the user why.
- The SIMD level from `detect_env.py` should match the build. conda-forge builds are
  portable; on AVX-512 hosts offer `--build-gromacs` (compiles with `-DGMX_SIMD=<detected>`).
  Offer, don't force: it takes 15 to 40 minutes.
- Report cores and GPUs; never set `OMP_NUM_THREADS` or `mdrun` options. Those are run-time
  choices and out of scope.

## Optional evidence steps (offer at the end, each needs a yes)

These are separate from setup. Offer them after step 6; run each only if the user agrees.
- **Benchmark:** `bash scripts/mds_benchmark.sh` runs a short GROMACS benchmark on a
  synthetic water box (no user data) and reports ns/day, CPU and GPU where available.
  It occupies the CPU/GPU for a few minutes. Results join the run report.
- **Resume self-test:** `bash scripts/mds_resume_selftest.sh` starts a tiny synthetic run,
  kills it, syncs, wipes scratch (cloud modes), restores and continues, and reports PASS/FAIL.
  For a real Colab interruption use `--phase start`, kill the runtime, then `--phase resume`.
- **Aggregation** (for the authors): `python3 scripts/aggregate_reports.py <folder>` merges
  shared reports into paper tables. See `docs/validation-protocol.md`.
Never upload reports or results anywhere; the user shares them by hand.

## Checkpointing notes to give the user (do not act on them)

- GROMACS writes `state.cpt` every `-cpt` minutes and continues with `mdrun -cpi state.cpt`;
  `MDS_CKPT_INTERVAL_MIN` holds the interval the user chose.
- Vina and AutoDock4 have no internal checkpoints. A docking batch recovers by skipping
  ligands whose output already exists in `MDS_CKPT_DIR`; that logic belongs to the user's
  analysis code, not to this skill.
- Cloud modes write locally and sync, because writing checkpoints straight to a network
  mount is slow and a disconnect mid-write can corrupt the only copy.

## Changing a version

Edit `config/tools.yaml` and the matching `envs/*.yml`, then run `python tests/check_pins.py`
and `python tests/solve_envs.py` (needs `pip install py-rattler pyyaml`). Do not hand a user
an environment that has not passed `solve_envs.py`.
