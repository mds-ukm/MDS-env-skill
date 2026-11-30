#!/usr/bin/env python3
"""Verify that every tool in config/tools.yaml is installed and reports the pinned version.

Runs only version/self-check commands. Never touches user data or runs a simulation.
Run:  micromamba run -n mds-dock python scripts/verify.py --report verify_report.json
Each tool's checks run inside the environment named by its `env` field in tools.yaml
(via `micromamba run -n <env>`), so one call verifies mds-md, mds-dock and mds-mgltools.
Exit code: 0 if all required tools pass, 1 otherwise. Optional tools may be SKIPPED.
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

try:
    import yaml
except ImportError:
    sys.exit("pyyaml missing: run inside mds-dock (micromamba run -n mds-dock python scripts/verify.py)")

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALIASES = {"chimerax": ["chimerax", "ChimeraX", "/Applications/ChimeraX.app/Contents/MacOS/ChimeraX"]}


def sh(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def conda_subdir():
    m = {("Linux", "x86_64"): "linux-64", ("Linux", "aarch64"): "linux-aarch64",
         ("Darwin", "x86_64"): "osx-64", ("Darwin", "arm64"): "osx-arm64"}
    return m.get((platform.system(), platform.machine()), "unknown")


def env_exists(env):
    rc, out = sh("micromamba env list")
    return rc == 0 and re.search(r"(^|\s){}(\s|$)".format(re.escape(env)), out, re.M) is not None


def in_env(env, cmd):
    """Wrap a command so it runs inside a named micromamba env (no-op if already active)."""
    if not env or os.environ.get("CONDA_DEFAULT_ENV") == env or not shutil.which("micromamba"):
        return cmd
    return "micromamba run -n {} {}".format(env, cmd)


def check_tool(name, spec):
    res = {"tool": name, "env": spec.get("env"), "pinned": spec.get("version"), "status": "PASS", "checks": []}
    optional = spec.get("optional", False)
    env = spec.get("env")
    if name == "gromacs" and os.environ.get("MDS_GMX_SYSTEM"):
        env = None  # GPU Docker image: GROMACS is a source build on PATH, not a conda env
    plats = spec.get("platforms")
    if plats and conda_subdir() not in plats and not (name == "mgltools" and conda_subdir() == "osx-arm64"):
        res["status"] = "SKIPPED"
        res["checks"].append({"check": "platform", "ok": True, "output": "no build for " + conda_subdir()})
        return res
    if env and shutil.which("micromamba") and os.environ.get("CONDA_DEFAULT_ENV") != env and not env_exists(env):
        res["status"] = "SKIPPED" if optional else "FAIL"
        res["checks"].append({"check": "env " + env, "ok": False, "output": "environment not created"})
        return res
    for chk in spec.get("verify", []):
        if "python" in chk:
            py = "python" if env and shutil.which("micromamba") else sys.executable
            rc, out = sh(in_env(env, '{} -c "{}"'.format(py, chk["python"].replace('"', '\\"'))))
            ok = rc == 0
            label = "python: " + chk["python"]
        else:
            cmd = chk["cmd"]
            exe = cmd.split()[0]
            if env and shutil.which("micromamba"):
                rc, out = sh(in_env(env, cmd))
                ok = chk.get("expect", "") in out
                label = "[{}] {}".format(env, cmd)
                entry = {"check": label, "ok": ok, "output": out[:400]}
                for key in chk.get("capture", []):
                    m = re.search(r"^\s*{}:\s*(.+)$".format(re.escape(key)), out, re.M)
                    entry.setdefault("captured", {})[key] = m.group(1).strip() if m else None
                res["checks"].append(entry)
                if not ok:
                    res["status"] = "FAIL"
                continue
            if name in ALIASES:
                found = next((a for a in ALIASES[name] if shutil.which(a) or os.path.exists(a)), None)
                if found:
                    cmd = cmd.replace(exe, '"{}"'.format(found), 1)
                exe = found
            if exe is None or (not os.path.exists(str(exe)) and not shutil.which(exe)):
                res["checks"].append({"check": cmd, "ok": False, "output": "not on PATH"})
                res["status"] = "SKIPPED" if optional else "FAIL"
                return res
            rc, out = sh(cmd)
            ok = chk.get("expect", "") in out
            label = cmd
        entry = {"check": label, "ok": ok, "output": out[:400]}
        for key in chk.get("capture", []):
            m = re.search(r"^\s*{}:\s*(.+)$".format(re.escape(key)), out, re.M)
            entry.setdefault("captured", {})[key] = m.group(1).strip() if m else None
        res["checks"].append(entry)
        if not ok:
            res["status"] = "FAIL"
    # version agreement: pinned version should appear in at least one output
    if res["status"] == "PASS" and res["pinned"]:
        major_minor = ".".join(str(res["pinned"]).split(".")[:2])
        res["version_match"] = any(major_minor in c["output"] for c in res["checks"])
        if not res["version_match"]:
            res["status"] = "WARN"
    return res


def gromacs_hardware_note(result, env_report):
    """Flag a GROMACS build that does not match the detected hardware."""
    cap = next((c.get("captured") for c in result["checks"] if c.get("captured")), None) or {}
    notes = []
    simd = cap.get("SIMD instructions")
    want = env_report.get("cpu", {}).get("gmx_simd")
    if simd and want and simd != want:
        notes.append("built for SIMD {} but CPU supports {}: consider --build-gromacs".format(simd, want))
    gpu = (cap.get("GPU support") or "").lower()
    if env_report.get("gpu", {}).get("nvidia") and "cuda" not in gpu:
        notes.append("NVIDIA GPU present but GROMACS built without CUDA")
    return notes


def storage_check():
    """Report the checkpoint storage set up by setup_storage.py, and re-test that it is writable."""
    res = {"tool": "checkpoint-storage", "env": None, "pinned": None, "status": "SKIPPED", "checks": []}
    cfg_path = os.path.join(HERE, "config", "storage.json")
    if not os.path.exists(cfg_path):
        res["checks"].append({"check": "config/storage.json", "ok": False,
                              "output": "not configured: run scripts/setup_storage.py"})
        return res
    cfg = json.load(open(cfg_path))
    res["mode"], res["destination"] = cfg.get("mode"), cfg.get("destination")
    if cfg.get("transport") == "rclone":
        rc, out = sh("{} lsd {}".format(cfg["rclone_cmd"], cfg["destination"]))
    else:
        rc = 0 if os.access(cfg["destination"], os.W_OK) else 1
        out = "writable" if rc == 0 else "not writable or not mounted"
    res["checks"].append({"check": "reach " + cfg["destination"], "ok": rc == 0, "output": out[:300]})
    res["status"] = "PASS" if rc == 0 else "FAIL"
    res["pinned"] = cfg.get("mode")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", help="write JSON report here")
    ap.add_argument("--config", default=os.path.join(HERE, "config", "tools.yaml"))
    args = ap.parse_args()

    cfg = yaml.safe_load(open(args.config))
    env_report = {}
    if os.path.exists(os.path.join(HERE, "env_report.json")):
        env_report = json.load(open(os.path.join(HERE, "env_report.json")))

    results = [check_tool(n, s) for n, s in cfg["tools"].items()]
    for r in results:
        if r["tool"] == "gromacs" and r["status"] in ("PASS", "WARN"):
            r["notes"] = gromacs_hardware_note(r, env_report)

    results.append(storage_check())
    width = max(len(r["tool"]) for r in results)
    for r in results:
        print("{:<{w}}  {:<7}  pinned {}".format(r["tool"], r["status"], r["pinned"] or "-", w=width))
        for n in r.get("notes", []):
            print("{:<{w}}           note: {}".format("", n, w=width))
        if r["status"] == "FAIL":
            bad = next(c for c in r["checks"] if not c["ok"])
            print("{:<{w}}           {} -> {}".format("", bad["check"], bad["output"][:120], w=width))

    if args.report:
        with open(args.report, "w") as fh:
            json.dump({"schema": "mds-verify-report/1",
                       "time_utc": datetime.now(timezone.utc).isoformat(),
                       "platform": env_report.get("platform"),
                       "results": results}, fh, indent=2)
    required_failed = [r for r in results if r["status"] == "FAIL"]
    sys.exit(1 if required_failed else 0)


if __name__ == "__main__":
    main()
