# Validation protocol for the paper

How to collect the evidence for each claim in the paper. Every run writes a local report to
`results/<run_id>/` (never uploaded); collect the folders by hand and aggregate them.

| Paper item | How it is collected | Output |
|---|---|---|
| 1. Install on Colab free tier, low-cost VPS, laptop, WSL2, Docker: time, disk, RAM, failures | `bash scripts/setup.sh --apply --report --label <name>` on each | `report.json`, `summary.csv` per run |
| 2. Lock files; two machines rebuild identical environments | `--report` runs `freeze.sh` and fingerprints each explicit lock file. Run on two machines of the same platform, or rebuild the second from the first's lock: `micromamba create -n mds-dock -f lock/<ts>/mds-dock.explicit.txt` | `reproducibility.csv` (identical = True) |
| 3. GROMACS benchmark, ns/day, CPU vs GPU | `bash scripts/mds_benchmark.sh` (opt-in, separate from setup) | `benchmark.json`, `benchmark.csv` |
| 4. CI install tests, licence, CITATION.cff, Zenodo | `.github/workflows/install.yml` (weekly + tags), `LICENSE` (MIT), `CITATION.cff`, `.zenodo.json` | CI artifacts `results-*`, `paper-tables` |
| 5. Checkpoint resume after killing a Colab session | `mds_resume_selftest.sh --phase start`, kill the runtime, new session, `--phase resume` | `resume_selftest.json`, `resume.csv` |

## Suggested labels and platforms

| Label | Platform | Notes |
|---|---|---|
| `colab-free-cpu` | Colab free, CPU runtime | |
| `colab-free-t4` | Colab free, T4 GPU runtime | GPU only if driver CUDA >= 12.9 (recorded either way) |
| `vps-<provider>-<size>` | e.g. a 2 vCPU / 4 GB VPS | expect CPU-only GROMACS |
| `laptop-<os>` | your own laptop | macOS Apple Silicon exercises the ARM route |
| `wsl2-<gpu>` | Windows 11 + WSL2 | follow references/windows-wsl2.md first |
| `docker-cpu`, `docker-gpu` | images from docker/ | add `-v $PWD/results:/opt/mds-env-setup/results` to keep reports |

## Per-platform run (copy into a notebook cell or terminal)

```bash
git clone https://github.com/nuraqilamurshid94/MDS-env-skill && cd MDS-env-skill
bash scripts/setup.sh --apply --report --label <label>        # Colab: prefix with !
python3 scripts/setup_storage.py --mode <local|gdrive|rclone>   # asks if run without flags
bash scripts/mds_benchmark.sh                                  # ~5 min; skip with care on free tiers
bash scripts/mds_resume_selftest.sh                            # automatic interrupt + restore
# copy results/<run_id>/ somewhere you can share (Drive, email). Nothing is sent automatically.
```

## Colab kill test (item 5, real interruption)

1. Session 1: setup, `setup_storage.py --mode gdrive`, then `bash scripts/mds_resume_selftest.sh --phase start`.
2. Wait about 2 minutes (several syncs), then *Runtime > Disconnect and delete runtime*.
3. Session 2 (fresh runtime): setup again (or restore with `--colab-cache`), `setup_storage.py --mode gdrive`,
   then `bash scripts/mds_resume_selftest.sh --phase resume`. PASS means the run continued from the Drive copy.

## Aggregate

```bash
python3 scripts/aggregate_reports.py collected_results/ --out paper_tables
```
Produces `install.csv`, `steps.csv`, `failures.csv`, `benchmark.csv`, `resume.csv`,
`reproducibility.csv` and `tables.md` (Markdown tables 1 to 4, ready for the manuscript).

## What the reports contain (for the ethics/data statement)

Platform, OS, CPU model and flags, RAM, GPU model and driver, install step timings, disk use,
peak memory, failure log excerpts, tool versions, lock files and hashes, storage *mode* (not
paths or remote names), a short SHA-256 hash of the hostname (not the hostname itself). No user
data, no credentials, no network upload.
