# Platform detection and routes

## Detection order (`scripts/detect_env.py`)
Most specific signal first, so a Colab VM is not mistaken for a generic VM.

| # | Platform | Signal |
|---|---|---|
| 1 | colab | `google.colab` imported, `$COLAB_RELEASE_TAG`, or `/content/sample_data` |
| 2 | docker | `/.dockerenv`, container names in `/proc/1/cgroup`, or `$container` (Podman) |
| 3 | vps | virtualised (`systemd-detect-virt` or DMI vendor) and cloud vendor or headless |
| 4 | vm | virtualised with a display (desktop VirtualBox/VMware/UTM) |
| 5 | local | everything else: bare-metal Linux, macOS, WSL2 (checked before VM detection) |
| - | (Windows) | native Windows or Git Bash: stop and show `references/windows-wsl2.md` |

## Routes

| | local | vm | vps | colab | docker |
|---|---|---|---|---|---|
| Package manager | micromamba (user) | micromamba (user) | micromamba (user) | micromamba in /content | micromamba in image |
| Root needed | no | no | no | (is root) | build time only |
| GROMACS | conda-forge, CPU or CUDA; optional source build | same | same, usually CPU | conda-forge CUDA if GPU runtime | CPU image: conda-forge. GPU image: source CUDA build |
| Persistence | yes | yes | yes | no; Drive cache | image layers |
| AutoDock4 | x86-64 only | x86-64 only | x86-64 only | yes | yes (x86-64 image) |
| Meeko 0.8 | conda (x86-64) or PyPI (ARM) | same | same | conda | conda |
| MGLTools opt-in | x86-64 / Rosetta | x86-64 | x86-64 | x86-64 | not in default image |
| Checkpoints (default) | local dir | local dir | local dir (or rclone) | Google Drive, sync from /content/mds-work | bind-mounted host dir |
| ChimeraX | user installs | user installs | user installs (nogui) | not supported | never in image |

## Hardware tuning summary
- **CPU SIMD** mapped to GROMACS `GMX_SIMD`: AVX_512, AVX2_256, AVX_256, SSE4.1, ARM_SVE, ARM_NEON_ASIMD.
- **GPU**: NVIDIA only (CUDA). AMD/Intel GPUs (SYCL/HIP) are out of scope for v1.
- **Threads**: reported, not set. Thread and GPU-offload choices belong to the run, not the setup.
