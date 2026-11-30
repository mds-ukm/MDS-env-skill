#!/usr/bin/env python3
"""Fail if a version pinned in config/tools.yaml disagrees with envs/*.yml or requirements-arm.txt."""
import os, re, sys, yaml
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cfg = yaml.safe_load(open(os.path.join(ROOT, "config", "tools.yaml")))
env_text = {f: open(os.path.join(ROOT, "envs", f)).read() for f in os.listdir(os.path.join(ROOT, "envs"))}
errors = []
for name, spec in cfg["tools"].items():
    pkg = spec.get("package") or (spec.get("variants") or {}).get("cpu")
    if not pkg:
        continue
    pname, ver = pkg.split("=")[0], pkg.split("=")[1]
    hits = [(f, m) for f, t in env_text.items() for m in re.findall(r"^\s*-\s*{}[=]{{1,2}}([^\s=#]+)".format(re.escape(pname)), t, re.M)]
    if not hits:
        errors.append("{}: {} not found in any env file".format(name, pname))
    for f, v in hits:
        if v != ver:
            errors.append("{}: tools.yaml pins {} but {} has {}".format(name, ver, f, v))
arm = env_text.get("requirements-arm.txt", "")
m = re.search(r"^meeko==(\S+)", arm, re.M)
if m and m.group(1) != cfg["tools"]["meeko"]["version"]:
    errors.append("meeko: requirements-arm.txt has {}".format(m.group(1)))
gmx = cfg["tools"]["gromacs"]["version"]
for f in ("md-cpu.yml", "md-gpu.yml"):
    if "gromacs={}".format(gmx) not in env_text[f]:
        errors.append("gromacs: {} does not pin {}".format(f, gmx))
print("\n".join(errors) or "all pins consistent")
sys.exit(1 if errors else 0)
