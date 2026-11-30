#!/usr/bin/env python3
"""Opt-in run report: evidence for comparing installs across platforms.

Everything is written locally under results/<run_id>/ and is NEVER uploaded. The user
decides whether to share it (by hand) with co-authors or a paper's supplement.

Subcommands (setup.sh calls these when started with --report):
  start                         create results/<run_id>/ and record platform + hardware
  step NAME -- CMD [ARGS...]    run CMD, record wall time, exit code, peak RAM, disk delta
  finalize                      add verify report, lock files + hashes, storage mode; write report.json + summary.csv

Run id is kept in results/.current_run between calls. Standard library only.
"""
import argparse
import csv
import glob
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import uuid

try:
    import resource  # not on native Windows (unsupported anyway)
except ImportError:
    resource = None

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.environ.get("MDS_RESULTS_DIR", os.path.join(HERE, "results"))
CURRENT = os.path.join(RESULTS, ".current_run")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def run_dir():
    if not os.path.exists(CURRENT):
        sys.exit("no active report: run `mds_report.py start` first")
    return os.path.join(RESULTS, open(CURRENT).read().strip())


def dir_size_mb(path):
    path = os.path.expanduser(path)
    if not os.path.isdir(path):
        return 0.0
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return round(total / 1024 / 1024, 1)


def mamba_root():
    return os.environ.get("MAMBA_ROOT_PREFIX", os.path.expanduser("~/micromamba"))


def free_disk_gb(path):
    try:
        return round(shutil.disk_usage(path).free / 1024 ** 3, 2)
    except OSError:
        return None


def cmd_start(args):
    os.makedirs(RESULTS, exist_ok=True)
    run_id = time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:6]
    d = os.path.join(RESULTS, run_id)
    os.makedirs(d)
    open(CURRENT, "w").write(run_id)
    rc = subprocess.run([sys.executable, os.path.join(HERE, "scripts", "detect_env.py"), "--json"],
                        capture_output=True, text=True)
    env = json.loads(rc.stdout) if rc.returncode == 0 else {"error": rc.stderr[-500:]}
    meta = {"schema": "mds-run-report/1", "run_id": run_id, "started_utc": now(),
            "label": args.label, "consent": "local-only; user opted in with --report",
            "host_hash": hashlib.sha256(socket.gethostname().encode()).hexdigest()[:12],  # no raw hostname
            "skill_version": skill_version(), "argv": args.setup_args,
            "free_disk_gb_before": free_disk_gb(mamba_root() if os.path.isdir(mamba_root()) else os.path.expanduser("~")),
            "env_size_mb_before": dir_size_mb(os.path.join(mamba_root(), "envs")),
            "environment": env}
    json.dump(meta, open(os.path.join(d, "meta.json"), "w"), indent=2)
    print("[report] recording to {}".format(d))


def skill_version():
    rc = subprocess.run("git -C '{}' describe --tags --always --dirty".format(HERE), shell=True,
                        capture_output=True, text=True)
    return rc.stdout.strip() or "untracked"


def cmd_step(args):
    d = run_dir()
    cmd = args.cmd[1:] if args.cmd and args.cmd[0] == "--" else args.cmd
    env_dir = os.path.join(mamba_root(), "envs")
    before = dir_size_mb(env_dir)
    t0 = time.time()
    log_path = os.path.join(d, "step-{}.log".format(args.name))
    with open(log_path, "w") as log:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:          # tee: user still sees progress
            sys.stdout.write(line)
            log.write(line)
        code = p.wait()
    wall = round(time.time() - t0, 1)
    # Peak RSS of the largest process in this step (Linux: kB, macOS: bytes).
    peak_mb = None
    if resource:
        r = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        peak_mb = round(r / 1024 / (1024 if platform.system() == "Darwin" else 1), 1)
    rec = {"step": args.name, "cmd": " ".join(cmd), "exit_code": code, "wall_s": wall,
           "peak_rss_mb": peak_mb, "env_disk_mb_delta": round(dir_size_mb(env_dir) - before, 1),
           "finished_utc": now()}
    if code != 0:
        rec["log_tail"] = open(log_path).read()[-2000:]
    with open(os.path.join(d, "steps.jsonl"), "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    print("[report] step {} took {}s, exit {}".format(args.name, wall, code))
    sys.exit(code)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def env_fingerprint(explicit_path):
    """Hash of the sorted package URLs in an explicit spec, ignoring comments and order.
    Two machines on the same platform with the same fingerprint have identical environments."""
    lines = sorted(l.strip() for l in open(explicit_path)
                   if l.strip() and not l.startswith("#") and not l.startswith("@"))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest(), len(lines)


def cmd_finalize(args):
    d = run_dir()
    meta = json.load(open(os.path.join(d, "meta.json")))
    steps = [json.loads(l) for l in open(os.path.join(d, "steps.jsonl"))] if os.path.exists(os.path.join(d, "steps.jsonl")) else []
    report = dict(meta)
    report["finished_utc"] = now()
    report["steps"] = steps
    report["failures"] = [{"step": s["step"], "exit_code": s["exit_code"], "log_tail": s.get("log_tail", "")[-500:]}
                          for s in steps if s["exit_code"] != 0]
    report["total_install_s"] = round(sum(s["wall_s"] for s in steps), 1)
    report["peak_rss_mb"] = max([s["peak_rss_mb"] or 0 for s in steps] or [0])
    env_root = os.path.join(mamba_root(), "envs")
    report["env_disk_mb"] = {e: dir_size_mb(os.path.join(env_root, e)) for e in
                             ("mds-md", "mds-dock", "mds-mgltools", "mds-storage") if os.path.isdir(os.path.join(env_root, e))}
    report["free_disk_gb_after"] = free_disk_gb(env_root if os.path.isdir(env_root) else os.path.expanduser("~"))

    vr = os.path.join(HERE, "verify_report.json")
    if os.path.exists(vr):
        v = json.load(open(vr))
        shutil.copy(vr, d)
        report["verify"] = {r["tool"]: r["status"] for r in v.get("results", [])}
        report["failures"] += [{"step": "verify:" + r["tool"], "exit_code": None,
                                "log_tail": json.dumps(r.get("checks", []))[-500:]}
                               for r in v.get("results", []) if r["status"] == "FAIL"]
        gmx = next((r for r in v.get("results", []) if r["tool"] == "gromacs"), None)
        if gmx:
            report["gromacs_build"] = next((c.get("captured") for c in gmx["checks"] if c.get("captured")), None)
            report["gromacs_notes"] = gmx.get("notes", [])

    locks = sorted(glob.glob(os.path.join(HERE, "lock", "*", "")))
    report["lock"] = {}
    if locks:
        latest = locks[-1]
        dest = os.path.join(d, "lock")
        shutil.copytree(latest, dest, dirs_exist_ok=True)
        for f in sorted(glob.glob(os.path.join(dest, "*.explicit.txt"))):
            fp, n = env_fingerprint(f)
            report["lock"][os.path.basename(f).replace(".explicit.txt", "")] = {
                "file": "lock/" + os.path.basename(f), "sha256": sha256(f), "fingerprint": fp, "packages": n}

    st = os.path.join(HERE, "config", "storage.json")
    if os.path.exists(st):
        s = json.load(open(st))
        report["storage"] = {"mode": s.get("mode"), "transport": s.get("transport"),
                             "verified_utc": s.get("verified_utc")}  # no paths or remote names

    for extra in ("benchmark.json", "resume_selftest.json"):
        p = os.path.join(d, extra)
        if os.path.exists(p):
            report[extra.replace(".json", "")] = json.load(open(p))

    json.dump(report, open(os.path.join(d, "report.json"), "w"), indent=2)
    env = report.get("environment", {})
    row = {"run_id": report["run_id"], "label": report.get("label") or "",
           "platform": env.get("platform"), "arch": env.get("cpu", {}).get("arch"),
           "cpu_threads": env.get("cpu", {}).get("cores_logical"), "simd": env.get("cpu", {}).get("gmx_simd"),
           "ram_gb": env.get("memory_gb"), "gpu": ";".join(g["name"] for g in env.get("gpu", {}).get("devices", [])),
           "total_install_s": report["total_install_s"], "peak_rss_mb": report["peak_rss_mb"],
           "env_disk_mb": sum(report["env_disk_mb"].values()), "n_failures": len(report["failures"]),
           "dock_fingerprint": report["lock"].get("mds-dock", {}).get("fingerprint", "")[:16],
           "md_fingerprint": report["lock"].get("mds-md", {}).get("fingerprint", "")[:16]}
    with open(os.path.join(d, "summary.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        w.writeheader()
        w.writerow(row)
    print("[report] written: {}/report.json and summary.csv".format(d))
    print("[report] Nothing has been uploaded. Share this folder by hand if you want to.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="sub", required=True)
    s = sub.add_parser("start")
    s.add_argument("--label", default="", help="free text, e.g. 'colab-free-T4' or 'hetzner-cx22'")
    s.add_argument("--setup-args", default="")
    s = sub.add_parser("step")
    s.add_argument("name")
    s.add_argument("cmd", nargs=argparse.REMAINDER)
    sub.add_parser("finalize")
    args = ap.parse_args()
    {"start": cmd_start, "step": cmd_step, "finalize": cmd_finalize}[args.sub](args)


if __name__ == "__main__":
    main()
