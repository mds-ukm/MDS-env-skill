#!/usr/bin/env python3
"""Set up where checkpoints are kept so interrupted runs can recover and continue.

Setup only: creates directories, mounts or configures storage, writes config and helper
scripts, and round-trips one small test file. It never starts, resumes or inspects a run.

Modes
  local   checkpoints on this machine's disk (a directory you choose)
  gdrive  Google Drive. In Colab: mounted with google.colab.drive. Elsewhere: an rclone remote.
  rclone  any rclone remote you have configured (S3, GCS, Azure Blob, OneDrive, Dropbox, Box,
          SFTP, ...). Create one first with `micromamba run -n mds-storage rclone config`.

For cloud modes, runs write checkpoints to fast local scratch and `mds-sync` copies them to
the cloud; `mds-restore` copies them back before a run is continued. Writing GROMACS
checkpoints straight onto a network/FUSE mount is avoided because it is slow and a partial
write during a disconnect can corrupt the only copy.

Usage
  python3 scripts/setup_storage.py                       # interactive: asks the user
  python3 scripts/setup_storage.py --mode local --path ~/mds-checkpoints
  python3 scripts/setup_storage.py --mode gdrive [--path MyDrive/mds-checkpoints]
  python3 scripts/setup_storage.py --mode rclone --remote s3lab: --path bucket/mds-checkpoints
  python3 scripts/setup_storage.py --show                # print current config
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(HERE, "config", "storage.json")
BIN_DIR = os.path.join(HERE, "bin")
COLAB_ROOT = os.environ.get("MDS_COLAB_ROOT", "/content")  # override only for testing


def sh(cmd, check=False):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if check and p.returncode != 0:
        sys.exit("command failed: {}\n{}".format(cmd, p.stderr.strip()))
    return p.returncode, (p.stdout + p.stderr).strip()


def platform_name():
    rpt = os.path.join(HERE, "env_report.json")
    if os.path.exists(rpt):
        return json.load(open(rpt)).get("platform", "local")
    rc, out = sh("{} {} --json".format(sys.executable, os.path.join(HERE, "scripts", "detect_env.py")))
    return json.loads(out).get("platform", "local") if rc == 0 else "local"


def ask(prompt, choices=None, default=None):
    if not sys.stdin.isatty():
        sys.exit("No terminal to ask on. Pass --mode (and --path/--remote); Claude should ask the user first.")
    hint = " [{}]".format("/".join(choices)) if choices else ""
    hint += " (default {})".format(default) if default else ""
    while True:
        ans = input("{}{}: ".format(prompt, hint)).strip() or (default or "")
        if not choices or ans in choices:
            return ans


def rclone_cmd():
    if shutil.which("rclone"):
        return "rclone"
    if shutil.which("micromamba"):
        rc, out = sh("micromamba env list")
        if "mds-storage" not in out:
            print("Installing rclone into env mds-storage (envs/storage.yml) ...")
            sh("micromamba create -y -n mds-storage -f {}".format(os.path.join(HERE, "envs", "storage.yml")), check=True)
        return "micromamba run -n mds-storage rclone"
    sys.exit("rclone not found and micromamba unavailable. Run setup.sh --apply first.")


def mount_colab_drive():
    try:
        from google.colab import drive  # noqa: only importable inside a Colab kernel
    except ImportError:
        if os.path.isdir(os.path.join(COLAB_ROOT, "drive", "MyDrive")):
            return os.path.join(COLAB_ROOT, "drive")
        sys.exit("Google Drive is not mounted. In a Colab cell run:\n"
                 "  from google.colab import drive; drive.mount('/content/drive')\n"
                 "then re-run this script (the mount needs the notebook's sign-in prompt).")
    drive.mount(os.path.join(COLAB_ROOT, "drive"))
    return os.path.join(COLAB_ROOT, "drive")


def roundtrip_local(path):
    os.makedirs(path, exist_ok=True)
    probe = os.path.join(path, ".mds-probe-{}".format(uuid.uuid4().hex[:8]))
    with open(probe, "w") as fh:
        fh.write("ok")
    ok = open(probe).read() == "ok"
    os.remove(probe)
    return ok


def roundtrip_rclone(rc_cmd, target):
    name = ".mds-probe-{}".format(uuid.uuid4().hex[:8])
    tmp = os.path.join(os.path.expanduser("~"), name)
    open(tmp, "w").write("ok")
    rc1, out1 = sh("{} copyto {} {}/{}".format(rc_cmd, tmp, target, name))
    rc2, out2 = sh("{} cat {}/{}".format(rc_cmd, target, name))
    sh("{} deletefile {}/{}".format(rc_cmd, target, name))
    os.remove(tmp)
    return rc1 == 0 and out2.strip().endswith("ok"), (out1 or out2)[-300:]


def write_helpers(cfg):
    """mds-sync / mds-restore move checkpoint files only. They never start or resume a run."""
    os.makedirs(BIN_DIR, exist_ok=True)
    scratch, dest, kind = cfg["scratch"], cfg["destination"], cfg["transport"]
    if kind == "none":
        sync = 'echo "Checkpoints are written directly to {}; nothing to sync."'.format(dest)
        restore = sync
    elif kind == "rsync" and shutil.which("rsync"):
        sync = 'mkdir -p "{d}" && rsync -a --partial --exclude "*.tmp" "{s}/" "{d}/"'.format(s=scratch, d=dest)
        restore = 'rsync -a "{d}/" "{s}/"'.format(s=scratch, d=dest)
    elif kind == "rsync":  # no rsync: plain copy (keeps timestamps, no *.tmp filter)
        sync = 'mkdir -p "{d}" && cp -a "{s}/." "{d}/"'.format(s=scratch, d=dest)
        restore = 'cp -a "{d}/." "{s}/"'.format(s=scratch, d=dest)
    else:
        rc = cfg["rclone_cmd"]
        sync = '{rc} copy "{s}" "{d}" --exclude "*.tmp" --transfers 4 --checksum'.format(rc=rc, s=scratch, d=dest)
        restore = '{rc} copy "{d}" "{s}" --checksum'.format(rc=rc, s=scratch, d=dest)
    helpers = {
        "mds-sync": """#!/usr/bin/env bash
# Copy checkpoints from local scratch to {dest}. Safe to run while a run is going:
# GROMACS writes state.cpt atomically (via state_prev.cpt), and *.tmp files are skipped.
#   mds-sync            copy once
#   mds-sync --watch N  copy every N seconds (default 600) until stopped
set -euo pipefail
once() {{ {sync}; echo "[mds-sync] $(date -u +%FT%TZ) synced"; }}
if [[ "${{1:-}}" == "--watch" ]]; then
  while true; do once || echo "[mds-sync] sync failed, will retry" >&2; sleep "${{2:-600}}"; done
else once; fi
""".format(dest=dest, sync=sync),
        "mds-restore": """#!/usr/bin/env bash
# Copy checkpoints from {dest} back to local scratch ({scratch}) so a run can be continued
# (for GROMACS: mdrun -cpi state.cpt). This script only copies files; it starts nothing.
set -euo pipefail
mkdir -p "{scratch}"
{restore}
echo "[mds-restore] checkpoints restored to {scratch}"
""".format(dest=dest, scratch=scratch, restore=restore),
    }
    for name, body in helpers.items():
        p = os.path.join(BIN_DIR, name)
        open(p, "w").write(body)
        os.chmod(p, 0o755)
    env_file = os.path.join(HERE, "config", "storage.env")
    with open(env_file, "w") as fh:
        fh.write("# source this file: exports where runs should keep checkpoints\n")
        fh.write('export MDS_CKPT_DIR="{}"\n'.format(scratch))
        fh.write('export MDS_CKPT_DEST="{}"\n'.format(dest))
        fh.write('export MDS_CKPT_INTERVAL_MIN="{}"\n'.format(cfg["checkpoint_interval_min"]))
        fh.write('export PATH="{}:$PATH"\n'.format(BIN_DIR))
    return env_file


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["local", "gdrive", "rclone"])
    ap.add_argument("--path", help="directory (local), folder under Drive, or path on the remote")
    ap.add_argument("--remote", help="rclone remote name, e.g. s3lab: or gdrive:")
    ap.add_argument("--scratch", help="local scratch dir for cloud modes")
    ap.add_argument("--interval", type=int, default=15,
                    help="suggested checkpoint interval in minutes, recorded for runs (GROMACS -cpt). Default 15")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    if args.show:
        print(open(CONFIG).read() if os.path.exists(CONFIG) else "No storage configured yet.")
        return

    plat = platform_name()
    mode = args.mode or ask("Where should checkpoints be saved? local disk, Google Drive, or another cloud via rclone",
                            ["local", "gdrive", "rclone"], "gdrive" if plat == "colab" else "local")
    if plat == "colab" and mode == "local":
        print("WARNING: Colab's local disk is wiped when the runtime resets; checkpoints there will not survive.")

    default_scratch = os.path.join(COLAB_ROOT, "mds-work") if plat == "colab" else os.path.expanduser("~/mds-work")
    scratch = os.path.abspath(os.path.expanduser(args.scratch or default_scratch))
    cfg = {"schema": "mds-storage/1", "platform": plat, "mode": mode, "host": socket.gethostname(),
           "configured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "checkpoint_interval_min": args.interval}

    if mode == "local":
        path = os.path.abspath(os.path.expanduser(args.path or (ask("Checkpoint directory", default="~/mds-checkpoints")
                                                               if sys.stdin.isatty() and not args.mode else "~/mds-checkpoints")))
        cfg.update(scratch=path, destination=path, transport="none")
        ok, detail = roundtrip_local(path), ""
    elif mode == "gdrive" and plat == "colab":
        root = mount_colab_drive()
        dest = os.path.join(root, args.path or "MyDrive/mds-checkpoints")
        os.makedirs(scratch, exist_ok=True)
        cfg.update(scratch=scratch, destination=dest, transport="rsync")
        ok, detail = roundtrip_local(dest), ""
    else:
        rc = rclone_cmd()
        remote = args.remote or ("gdrive:" if mode == "gdrive" else None)
        if not remote:
            remote = ask("rclone remote name (see `rclone listremotes`)")
        remote = remote if remote.endswith(":") else remote + ":"
        code, remotes = sh("{} listremotes".format(rc))
        if remote not in remotes.split():
            sys.exit("rclone remote '{r}' is not configured. Create it with:\n  {rc} config\n"
                     "(choose 'drive' for Google Drive, 's3', 'google cloud storage', 'azureblob', 'onedrive', ...)\n"
                     "On a headless VPS/Docker, use `rclone authorize` on a machine with a browser.".format(r=remote, rc=rc))
        dest = remote + (args.path or "mds-checkpoints")
        os.makedirs(scratch, exist_ok=True)
        cfg.update(scratch=scratch, destination=dest, transport="rclone", rclone_cmd=rc)
        sh("{} mkdir {}".format(rc, dest))
        ok, detail = roundtrip_rclone(rc, dest)

    if not ok:
        sys.exit("Storage check FAILED: could not write and read back a test file at {}\n{}".format(cfg["destination"], detail))
    cfg["verified_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    env_file = write_helpers(cfg)
    json.dump(cfg, open(CONFIG, "w"), indent=2)

    print("Checkpoint storage ready ({}).".format(mode))
    print("  runs write to : {}".format(cfg["scratch"]))
    print("  kept at       : {}".format(cfg["destination"]))
    print("  test file     : written and read back OK")
    print("  use           : source {}   (sets MDS_CKPT_DIR, adds mds-sync / mds-restore to PATH)".format(env_file))
    if cfg["transport"] != "none":
        print("  sync          : mds-sync --watch 600   (copies checkpoints every 10 min)")
        print("  after a reset : mds-restore, then continue the run from the restored checkpoint")


if __name__ == "__main__":
    main()
