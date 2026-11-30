# mds-env-setup

A Claude skill that detects where it is running (local, VM, VPS, Google Colab, Docker) and
sets up a reproducible, hardware-tuned environment for molecular dynamics and docking:
GROMACS, AutoDock Vina, AutoDock4, Meeko (or legacy MGLTools), Open Babel, RDKit, PyMOL,
with ChimeraX detected but never redistributed.

**Setup only.** The skill never prepares structures, docks, simulates or analyses.

## Quick start
```bash
python3 scripts/detect_env.py              # where am I, what hardware?
bash scripts/setup.sh --plan               # what will be installed, and why
bash scripts/setup.sh --apply              # install (no root needed)
python3 scripts/setup_storage.py            # where checkpoints go: local, Google Drive, other cloud
micromamba run -n mds-dock python scripts/verify.py --report verify_report.json
bash scripts/freeze.sh                     # lock files for the paper / archive
# optional, opt-in evidence (local only, never uploaded):
bash scripts/setup.sh --apply --report --label my-laptop   # timings, disk, RAM, failures, lock hashes
bash scripts/mds_benchmark.sh                              # GROMACS ns/day, CPU vs GPU
bash scripts/mds_resume_selftest.sh                        # interrupt + restore test
python3 scripts/aggregate_reports.py collected/            # merge reports into paper tables
```
Windows: install WSL2 first, see [references/windows-wsl2.md](references/windows-wsl2.md).
Docker: `docker build -f docker/Dockerfile -t mds-env:cpu .` (or `Dockerfile.gpu`).

## Layout
| Path | Purpose | Main reviewer |
|---|---|---|
| `SKILL.md` | Instructions Claude follows | both |
| `config/tools.yaml` | Pins, routes, verify commands (single source of truth) | both |
| `envs/` | conda env files + pip requirements | data scientist |
| `docker/` | CPU and CUDA images | data scientist |
| `scripts/detect_env.py` | platform + hardware detection | data scientist |
| `scripts/setup.sh`, `install_*.sh` | install routes | data scientist |
| `scripts/setup_storage.py` | checkpoint storage + sync/restore helpers | both |
| `scripts/verify.py` | per-tool installation checks | bioinformatician |
| `references/` | platform matrix, known issues | bioinformatician |
| `scripts/mds_report.py`, `aggregate_reports.py` | opt-in run reports and paper tables | both |
| `scripts/mds_benchmark.sh`, `mds_resume_selftest.sh` | opt-in benchmark and resume test | bioinformatician |
| `docs/validation-protocol.md` | how each paper claim is measured | both |
| `tests/` | pin consistency, cross-platform solve check | data scientist |

## Licence and citation
MIT (see `LICENSE`; installed tools keep their own licences). Cite via `CITATION.cff`; a Zenodo DOI is minted from GitHub releases using `.zenodo.json`.

## Status
Draft, 30 Nov 2026. Environment files are verified to solve on linux-64, linux-aarch64,
osx-64 and osx-arm64 (`tests/solve_envs.py`). End-to-end installs on each platform, the
Docker builds, and Colab have not been run yet.
