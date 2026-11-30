# Installing WSL2 on Windows for mds-env-setup

GROMACS, AutoDock4 and the conda-forge docking stack are not supported natively on Windows
by this skill. Instead, it runs inside **WSL2** (Windows Subsystem for Linux), which gives
you a real Linux kernel. Inside WSL2 the skill treats the machine as `local` Linux.

The skill **does not install WSL for you**. Installing it changes Windows features and
needs a restart, so you do it yourself by following the steps below. Run
`scripts/check_windows.ps1` first and again at the end to see what's done (it only reads).

---

## 0. Check your Windows version

WSL2 needs **Windows 11**, or **Windows 10 version 2004 (build 19041) or later**. GPU
(CUDA) support and Linux GUI apps (for PyMOL/ChimeraX windows) need Windows 11, or Windows 10
21H2 (build 19044) or later.

Press `Win + R`, type `winver`, and press Enter to see your version and build.

## 1. Install WSL and Ubuntu

1. Open **PowerShell as Administrator** (Start menu, type "PowerShell", right-click,
   **Run as administrator**).
2. See which Linux distributions are available:
   ```powershell
   wsl --list --online
   ```
3. Install WSL with Ubuntu 24.04 LTS (recommended; this is what the skill is tested against):
   ```powershell
   wsl --install -d Ubuntu-24.04
   ```
   This turns on the "Windows Subsystem for Linux" and "Virtual Machine Platform" features,
   downloads the WSL kernel, and installs Ubuntu.
4. **Restart Windows** when asked.
5. After the restart, Ubuntu opens and asks you to create a Linux **username and password**.
   These are separate from your Windows login. Remember the password: `sudo` asks for it.

## 2. Make sure it's WSL2 and up to date

In PowerShell (normal, not admin, is fine):

```powershell
wsl --update                     # latest WSL and kernel; needed for GPU support
wsl --set-default-version 2
wsl --list --verbose             # the VERSION column must say 2
```

If Ubuntu shows VERSION 1, convert it:

```powershell
wsl --set-version Ubuntu-24.04 2
```

WSL1 is not supported by this skill (no real Linux kernel, very slow file access).

## 3. (NVIDIA GPU only) Set up CUDA for GROMACS

1. On **Windows**, install or update the normal **NVIDIA Game Ready or Studio driver** from
   nvidia.com (version 576 or newer, which supports CUDA 12.9). This one Windows
   driver serves WSL too.
2. **Do not install an NVIDIA Linux driver inside Ubuntu.** It overwrites the WSL GPU
   bridge and breaks CUDA. The skill installs the CUDA libraries GROMACS needs through conda.
3. Run `wsl --update`, then `wsl --shutdown`, and open Ubuntu again.
4. Inside Ubuntu, check:
   ```bash
   nvidia-smi
   ```
   It should list your GPU and a "CUDA Version" of 12.9 or higher. If it says
   "command not found", check that `/usr/lib/wsl/lib/nvidia-smi` exists. If it doesn't, the
   Windows driver is too old or WSL needs updating.

The skill's detection will then pick the CUDA build of GROMACS automatically.

## 4. Give WSL enough memory and CPUs (optional)

By default WSL2 uses up to half of your RAM. For MD you may want more. Create the file
`C:\Users\<you>\.wslconfig` (in Notepad) with, for example:

```ini
[wsl2]
memory=24GB        # leave at least 4 GB for Windows
processors=12      # number of CPU threads WSL may use
swap=8GB
```

Then run `wsl --shutdown` in PowerShell and reopen Ubuntu.

## 5. Keep your files on the Linux side

This matters a lot for speed.

- **Do:** keep the skill, your projects and your checkpoints under your Linux home folder,
  for example `~/mds-env-setup` and `~/projects`. This is a native Linux filesystem.
- **Avoid:** working in `/mnt/c/...` (your Windows C: drive seen from Linux). File access
  there goes through a translation layer and is many times slower. GROMACS writing
  trajectories or checkpoints there can be dramatically slower.
- You can still open Linux files from Windows: type `\\wsl$\Ubuntu-24.04\home\<you>` in
  File Explorer, or run `explorer.exe .` inside Ubuntu.

The skill warns you if it is started from a `/mnt/<drive>` folder.

## 6. Run the skill inside Ubuntu

```bash
sudo apt update && sudo apt install -y git curl bzip2
git clone <the skill's repository URL> ~/mds-env-setup
cd ~/mds-env-setup
python3 scripts/detect_env.py      # should say: Platform : local (WSL2 on Windows)
bash scripts/setup.sh --plan
```

Then continue with the normal workflow in `SKILL.md`.

## Optional extras

- **GUI apps (PyMOL, ChimeraX windows):** Windows 11 and recent Windows 10 include WSLg,
  so Linux GUI windows just open. Test with `pymol` after setup.
- **ChimeraX:** you can also use the native Windows ChimeraX installer from UCSF. The skill
  only detects ChimeraX inside Linux, so a Windows install shows as SKIPPED. That's fine.
- **Docker:** if you prefer the Docker route, install Docker Desktop and enable
  "Use the WSL 2 based engine". Then build the images from inside Ubuntu.
- **Checkpoints to Google Drive or OneDrive:** use the rclone option in
  `setup_storage.py`. Avoid pointing checkpoints at a synced folder under `/mnt/c`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `0x80370102` or "virtualization not enabled" | Turn on virtualization (Intel VT-x / AMD-V, sometimes "SVM") in your BIOS/UEFI, then retry `wsl --install`. |
| `wsl --install` only prints help text | WSL is partly installed. Run `wsl --install -d Ubuntu-24.04` explicitly, or turn on "Virtual Machine Platform" in *Turn Windows features on or off*. |
| `0x800701bc` | Kernel out of date: `wsl --update`. |
| No internet inside Ubuntu (often on VPN) | Add `networkingMode=mirrored` under `[wsl2]` in `.wslconfig` (Windows 11), then `wsl --shutdown`. |
| `nvidia-smi` missing or no GPU | Update the Windows NVIDIA driver, `wsl --update`, `wsl --shutdown`. Never install a Linux NVIDIA driver inside WSL. |
| Everything is slow | You are probably in `/mnt/c`. Move the work to `~`. |
| Work laptop blocks WSL | Company policy may disable it. Ask IT, or use Colab or a VPS route instead. |

## Undoing it

To remove Ubuntu and everything inside it: `wsl --unregister Ubuntu-24.04` (this deletes
the Linux files permanently). WSL itself can be removed from *Settings, Apps*.
