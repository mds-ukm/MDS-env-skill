#!/usr/bin/env python3
"""Merge run reports from many machines into tables for the paper.

Collect each machine's results/<run_id>/ folder (shared by hand) under one directory, then:
  python3 scripts/aggregate_reports.py path/to/collected_results [--out paper_tables]

Writes CSV + Markdown:
  install.csv          one row per run: platform, hardware, install time, peak RAM, disk, failures
  steps.csv            per-step timings (long format) for plots
  failures.csv         every failed step or verify check, with a log excerpt
  benchmark.csv        GROMACS ns/day, CPU vs GPU, speed-up
  resume.csv           checkpoint-resume self-test results
  reproducibility.csv  runs grouped by (platform subdir, env): identical fingerprints = identical env
  tables.md            the same as Markdown tables, ready to paste
Standard library only.
"""
import argparse
import csv
import glob
import json
import os
from collections import defaultdict

SUBDIR = {("Linux", "x86_64"): "linux-64", ("Linux", "aarch64"): "linux-aarch64",
          ("Darwin", "x86_64"): "osx-64", ("Darwin", "arm64"): "osx-arm64"}


def load(root):
    reports = []
    for p in sorted(glob.glob(os.path.join(root, "**", "report.json"), recursive=True)):
        r = json.load(open(p))
        r["_dir"] = os.path.dirname(p)
        reports.append(r)
    return reports


def write(path, rows, fields=None):
    if not rows:
        return
    fields = fields or list(rows[0])
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def md_table(rows, fields):
    if not rows:
        return "_no data_\n"
    out = "| " + " | ".join(fields) + " |\n|" + "---|" * len(fields) + "\n"
    for r in rows:
        out += "| " + " | ".join(str(r.get(f, "")) for f in fields) + " |\n"
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out", default="paper_tables")
    a = ap.parse_args()
    reports = load(a.root)
    if not reports:
        raise SystemExit("no report.json found under " + a.root)
    os.makedirs(a.out, exist_ok=True)

    install, steps, failures, bench, resume = [], [], [], [], []
    groups = defaultdict(list)
    for r in reports:
        env = r.get("environment", {})
        cpu, gpu = env.get("cpu", {}), env.get("gpu", {})
        subdir = SUBDIR.get((env.get("os", {}).get("system"), cpu.get("arch")), cpu.get("arch"))
        label = r.get("label") or r["run_id"]
        install.append({
            "run": label, "platform": env.get("platform"), "subdir": subdir,
            "cpu_threads": cpu.get("cores_logical"), "simd": cpu.get("gmx_simd"), "ram_gb": env.get("memory_gb"),
            "gpu": ";".join(d["name"] for d in gpu.get("devices", [])) or "none",
            "install_min": round(r.get("total_install_s", 0) / 60, 1), "peak_rss_mb": r.get("peak_rss_mb"),
            "env_disk_gb": round(sum((r.get("env_disk_mb") or {}).values()) / 1024, 2),
            "failures": len(r.get("failures", [])),
            "verify_pass": sum(1 for v in (r.get("verify") or {}).values() if v == "PASS"),
            "verify_total": len(r.get("verify") or {}),
            "gromacs_simd_build": ((r.get("gromacs_build") or {}).get("SIMD instructions")),
            "gromacs_gpu_build": ((r.get("gromacs_build") or {}).get("GPU support")),
            "storage": (r.get("storage") or {}).get("mode", "")})
        for s in r.get("steps", []):
            steps.append({"run": label, "platform": env.get("platform"), "step": s["step"],
                          "wall_s": s["wall_s"], "exit_code": s["exit_code"], "peak_rss_mb": s.get("peak_rss_mb"),
                          "env_disk_mb_delta": s.get("env_disk_mb_delta")})
        for f in r.get("failures", []):
            failures.append({"run": label, "platform": env.get("platform"), "step": f["step"],
                             "exit_code": f.get("exit_code"), "excerpt": (f.get("log_tail") or "").replace("\n", " ")[-300:]})
        b = r.get("benchmark")
        if b:
            by = {x["name"]: x for x in b.get("runs", [])}
            bench.append({"run": label, "platform": env.get("platform"), "atoms": b["system"]["atoms"],
                          "threads": b.get("threads"), "gpu": ";".join(d["name"] for d in gpu.get("devices", [])) or "none",
                          "cpu_ns_day": by.get("cpu", {}).get("ns_per_day"), "gpu_ns_day": by.get("gpu", {}).get("ns_per_day"),
                          "gpu_speedup": b.get("gpu_speedup")})
        rs = r.get("resume_selftest")
        if rs:
            resume.append({"run": label, "platform": env.get("platform"), "storage": rs.get("storage_kind"),
                           "phase": rs.get("phase"), "passed": rs.get("passed"),
                           "resumed_from_step": rs.get("resumed_from_step"), "steps_lost": rs.get("steps_lost", ""),
                           "restore_and_finish_s": rs.get("restore_and_finish_s")})
        for env_name, l in (r.get("lock") or {}).items():
            groups[(subdir, env_name)].append((label, l["fingerprint"], l["packages"]))

    repro = []
    for (subdir, env_name), runs in sorted(groups.items()):
        fps = {fp for _, fp, _ in runs}
        repro.append({"subdir": subdir, "env": env_name, "runs": len(runs),
                      "distinct_envs": len(fps), "identical": len(fps) == 1 and len(runs) > 1,
                      "packages": runs[0][2], "fingerprint": runs[0][1][:16] if len(fps) == 1 else "differs",
                      "members": ";".join(lbl for lbl, _, _ in runs)})

    write(os.path.join(a.out, "install.csv"), install)
    write(os.path.join(a.out, "steps.csv"), steps)
    write(os.path.join(a.out, "failures.csv"), failures, ["run", "platform", "step", "exit_code", "excerpt"])
    write(os.path.join(a.out, "benchmark.csv"), bench)
    write(os.path.join(a.out, "resume.csv"), resume)
    write(os.path.join(a.out, "reproducibility.csv"), repro)

    md = "# Paper tables (generated by aggregate_reports.py from {} runs)\n\n".format(len(reports))
    md += "## Table 1. Installation by platform\n\n" + md_table(install, ["run", "platform", "subdir", "cpu_threads", "ram_gb", "gpu", "install_min", "peak_rss_mb", "env_disk_gb", "failures", "verify_pass", "verify_total"])
    md += "\n## Table 2. GROMACS performance (synthetic water box)\n\n" + md_table(bench, ["run", "platform", "atoms", "threads", "gpu", "cpu_ns_day", "gpu_ns_day", "gpu_speedup"])
    md += "\n## Table 3. Environment reproducibility\n\n" + md_table(repro, ["subdir", "env", "runs", "distinct_envs", "identical", "packages", "fingerprint"])
    md += "\n## Table 4. Checkpoint resume\n\n" + md_table(resume, ["run", "platform", "storage", "phase", "passed", "resumed_from_step", "steps_lost", "restore_and_finish_s"])
    md += "\n## Failures\n\n" + md_table(failures, ["run", "platform", "step", "exit_code", "excerpt"])
    open(os.path.join(a.out, "tables.md"), "w").write(md)
    print("Wrote {} tables from {} runs to {}/".format(6, len(reports), a.out))


if __name__ == "__main__":
    main()
