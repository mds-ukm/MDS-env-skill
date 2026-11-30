#!/usr/bin/env python3
"""Check that every environment file solves on every supported platform, without installing.

Uses the rattler solver (pip install py-rattler pyyaml) against live conda-forge/bioconda.
Mirrors setup.sh: the ARM route drops autodock/meeko and adds compilers.
Exit 1 if any case fails. Run in CI and before tagging a release.
"""
import sys
import asyncio, yaml
from rattler import solve, GenericVirtualPackage, PackageName, Version, BuildString
import os
R=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),"envs")+"/"
def vp(plat,cuda=False):
    v=[("__unix","0")]+([("__linux","5.15"),("__glibc","2.35")] if plat.startswith("linux") else [("__osx","14.0")])+([("__cuda","12.9")] if cuda else [])
    return [GenericVirtualPackage(PackageName(n),Version(x),BuildString("0")) for n,x in v]
def specs(f,strip=(),add=()):
    out=[]
    for d in yaml.safe_load(open(R+f))["dependencies"]:
        if not isinstance(d,str) or any(d.startswith(s) for s in strip): continue
        parts=d.split("=")
        out.append(f"{parts[0]}={parts[1]} {parts[2]}" if len(parts)==3 else d)
    return out+list(add)
FAILED=[]
# libmamba/micromamba strict channel priority ignores a lower-priority channel's package when a
# higher-priority channel has ANY package of that name for the platform; rattler can fall back.
# Emulate micromamba by flagging bioconda records whose name conda-forge also ships.
import json, urllib.request
def cf_names():
    with urllib.request.urlopen("https://conda.anaconda.org/conda-forge/channeldata.json") as r:
        pk = json.load(r)["packages"]
    return {n: set(m.get("subdirs") or []) for n, m in pk.items()}
CF = cf_names()
def shadowed(recs, plat):
    return sorted(f"{r.name.normalized}={r.version}" for r in recs
                  if "bioconda" in str(r.channel) and (plat in CF.get(r.name.normalized, ()) or "noarch" in CF.get(r.name.normalized, ())))
async def main():
    cases=[("md-cpu linux-64","md-cpu.yml","linux-64",(),(),False),
           ("md-gpu linux-64","md-gpu.yml","linux-64",(),(),True),
           ("md-cpu osx-arm64","md-cpu.yml","osx-arm64",(),(),False),
           ("md-cpu linux-aarch64","md-cpu.yml","linux-aarch64",(),(),False),
           ("dock linux-64","dock.yml","linux-64",(),(),False),
           ("dock osx-64","dock.yml","osx-64",(),(),False),
           ("dock osx-arm64 (ARM route)","dock.yml","osx-arm64",("autodock=","meeko="),("compilers",),False),
           ("dock linux-aarch64 (ARM route)","dock.yml","linux-aarch64",("autodock=","autogrid=","meeko="),("compilers",),False),
           ("mgltools linux-64","mgltools.yml","linux-64",(),(),False),
           ("mgltools osx-64","mgltools.yml","osx-64",(),(),False),
           ("storage linux-64","storage.yml","linux-64",(),(),False),
           ("storage osx-arm64","storage.yml","osx-arm64",(),(),False)]
    keys=["python","gromacs","cuda-version","vina","autodock","autogrid","meeko","rdkit","openbabel","pymol-open-source","numpy","libboost","mgltools","rclone","rsync"]
    for name,f,plat,strip,add,cuda in cases:
        try:
            recs=await solve(sources=["conda-forge","bioconda"],specs=specs(f,strip,add),platforms=[plat,"noarch"],virtual_packages=vp(plat,cuda))
            sh=shadowed(recs, plat)
            if sh:
                print("FAIL",name,"bioconda packages hidden by conda-forge under micromamba strict priority:",", ".join(sh)); FAILED.append(name); continue
            g={r.name.normalized:(str(r.version),str(r.build)) for r in recs}
            print("OK  ",name,f"{len(recs)} pkgs |",", ".join(f"{k}={g[k][0]}"+(f" [{g[k][1]}]" if k=="gromacs" else "") for k in keys if k in g))
        except Exception as e:
            print("FAIL",name,str(e)[-500:]); FAILED.append(name)
asyncio.run(main())
sys.exit(1 if FAILED else 0)
