#!/usr/bin/env python3
"""Detect where this skill is running and what hardware is available.

Read-only: inspects the system and prints a report. Installs nothing.
Standard library only, so it runs before any environment exists (Python >= 3.8).
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys


def run(cmd, timeout=10):
    try:
        out = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return out.returncode, out.stdout.strip()
    except Exception:
        return 1, ""


def read(path):
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return ""


def detect_platform():
    """Return (platform, evidence). Order matters: most specific first."""
    if "google.colab" in sys.modules or os.environ.get("COLAB_RELEASE_TAG") or os.path.isdir("/content/sample_data"):
        return "colab", "COLAB_RELEASE_TAG or /content present"
    rc, cvirt = run("systemd-detect-virt --container 2>/dev/null")
    if rc == 0 and cvirt not in ("", "none") and "wsl" not in cvirt:
        return "docker", "container runtime ({})".format(cvirt)
    if os.path.exists("/.dockerenv") or re.search(r"docker|containerd|kubepods|podman", read("/proc/1/cgroup")) \
            or os.environ.get("container"):
        return "docker", "/.dockerenv, container cgroup or $container"
    system = platform.system()
    if system == "Linux":
        # WSL first: systemd-detect-virt reports "wsl" there, which must not read as a VM.
        pv = read("/proc/version").lower()
        if "microsoft" in pv:
            return "local", "WSL2 on Windows" if "wsl2" in pv or "microsoft-standard" in pv else "WSL1 on Windows (unsupported: convert to WSL2)"
        rc, virt = run("systemd-detect-virt 2>/dev/null")
        virt = virt if rc == 0 else ""
        vendor = (read("/sys/class/dmi/id/sys_vendor") + read("/sys/class/dmi/id/product_name")).lower()
        cloud = re.search(r"amazon|google|microsoft|digitalocean|hetzner|linode|vultr|ovh|openstack", vendor)
        if not virt and re.search(r"kvm|qemu|vmware|virtualbox|xen|hyper-v", vendor):
            virt = "detected-from-dmi"
        if virt and virt != "none":
            # A cloud or headless VM is treated as a VPS: no display, remote access.
            headless = not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")
            if cloud or headless:
                return "vps", "virtualised ({}) {}".format(virt, "cloud vendor" if cloud else "headless")
            return "vm", "virtualised ({}) with display".format(virt)
        return "local", "bare-metal Linux"
    if system == "Darwin":
        return "local", "macOS"
    if system == "Windows":
        return "local", "native Windows (unsupported: install WSL2, see references/windows-wsl2.md)"
    return "local", "unknown system {}".format(system)


def detect_cpu():
    arch = platform.machine().lower()
    info = {"arch": arch, "cores_logical": os.cpu_count()}
    flags = ""
    if platform.system() == "Linux":
        cpuinfo = read("/proc/cpuinfo")
        m = re.search(r"^flags\s*:\s*(.*)$", cpuinfo, re.M) or re.search(r"^Features\s*:\s*(.*)$", cpuinfo, re.M)
        flags = m.group(1) if m else ""
        m = re.search(r"^model name\s*:\s*(.*)$", cpuinfo, re.M)
        info["model"] = m.group(1) if m else platform.processor()
    elif platform.system() == "Darwin":
        _, flags = run("sysctl -n machdep.cpu.features machdep.cpu.leaf7_features 2>/dev/null")
        flags = flags.lower()
        _, info["model"] = run("sysctl -n machdep.cpu.brand_string")
    fl = set(flags.lower().split())
    # Map to GROMACS GMX_SIMD values.
    if arch in ("x86_64", "amd64"):
        if {"avx512f", "avx512bw"} <= fl:
            simd = "AVX_512"
        elif "avx2" in fl and "fma" in fl:
            simd = "AVX2_256"
        elif "avx" in fl:
            simd = "AVX_256"
        else:
            simd = "SSE4.1"
    elif arch in ("aarch64", "arm64"):
        simd = "ARM_SVE" if "sve" in fl else "ARM_NEON_ASIMD"
    else:
        simd = "None"
    info["gmx_simd"] = simd
    return info


def detect_memory_gb():
    m = re.search(r"MemTotal:\s+(\d+) kB", read("/proc/meminfo"))
    if m:
        return round(int(m.group(1)) / 1024 / 1024, 1)
    rc, out = run("sysctl -n hw.memsize 2>/dev/null")
    return round(int(out) / 1024 ** 3, 1) if rc == 0 and out.isdigit() else None


def detect_gpu():
    gpu = {"nvidia": False, "devices": [], "driver": None, "driver_cuda": None, "apple_metal": False}
    smi = shutil.which("nvidia-smi") or ("/usr/lib/wsl/lib/nvidia-smi" if os.path.exists("/usr/lib/wsl/lib/nvidia-smi") else None)
    if smi:
        rc, out = run(smi + " --query-gpu=name,memory.total,compute_cap,driver_version --format=csv,noheader")
        if rc == 0 and out:
            gpu["nvidia"] = True
            for line in out.splitlines():
                parts = [p.strip() for p in line.split(",")]
                gpu["devices"].append({"name": parts[0], "memory": parts[1] if len(parts) > 1 else None,
                                       "compute_cap": parts[2] if len(parts) > 2 else None})
                gpu["driver"] = parts[3] if len(parts) > 3 else None
            _, banner = run(smi)
            m = re.search(r"CUDA Version:\s*([\d.]+)", banner)
            gpu["driver_cuda"] = m.group(1) if m else None
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        gpu["apple_metal"] = True  # GROMACS has no Metal backend; CPU build is used
    return gpu


def detect_tools():
    names = ["conda", "mamba", "micromamba", "docker", "apptainer", "git", "cmake", "gcc", "nvcc",
             "gmx", "vina", "autodock4", "obabel", "pymol", "chimerax"]
    return {n: shutil.which(n) for n in names}


def detect_privileges():
    root = hasattr(os, "geteuid") and os.geteuid() == 0
    sudo = False
    if not root and shutil.which("sudo"):
        rc, _ = run("sudo -n true 2>/dev/null")
        sudo = rc == 0
    return {"root": root, "passwordless_sudo": sudo}


def detect_wsl():
    pv = read("/proc/version").lower()
    if "microsoft" not in pv:
        return None
    cwd = os.getcwd()
    return {"version": 2 if ("wsl2" in pv or "microsoft-standard" in pv) else 1,
            "cwd_on_windows_drive": bool(re.match(r"^/mnt/[a-z](/|$)", cwd)),
            "wslg": os.path.exists("/mnt/wslg"),
            "gpu_bridge": os.path.exists("/usr/lib/wsl/lib/libcuda.so") or os.path.exists("/usr/lib/wsl/lib/nvidia-smi")}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true", help="print JSON only")
    args = ap.parse_args()

    plat, why = detect_platform()
    report = {
        "schema": "mds-env-report/1",
        "platform": plat,
        "platform_evidence": why,
        "os": {"system": platform.system(), "release": platform.release(),
               "distro": (re.search(r'^PRETTY_NAME="?(.*?)"?$', read("/etc/os-release"), re.M) or [None, None])[1]},
        "python": sys.version.split()[0],
        "cpu": detect_cpu(),
        "memory_gb": detect_memory_gb(),
        "gpu": detect_gpu(),
        "privileges": detect_privileges(),
        "tools_on_path": detect_tools(),
        "persistent_storage": plat != "colab",
        "wsl": detect_wsl(),
    }
    if args.json:
        print(json.dumps(report, indent=2))
        return
    g = report["gpu"]
    print("Platform : {} ({})".format(plat, why))
    print("OS       : {} {}".format(report["os"]["distro"] or report["os"]["system"], report["os"]["release"]))
    print("CPU      : {} | {} threads | GROMACS SIMD {}".format(report["cpu"].get("model"), report["cpu"]["cores_logical"], report["cpu"]["gmx_simd"]))
    print("Memory   : {} GB".format(report["memory_gb"]))
    print("GPU      : {}".format(", ".join(d["name"] for d in g["devices"]) + " (driver CUDA {})".format(g["driver_cuda"]) if g["nvidia"] else "none (CPU build)"))
    print("Root     : {} | sudo: {}".format(report["privileges"]["root"], report["privileges"]["passwordless_sudo"]))
    if report["wsl"] and report["wsl"]["cwd_on_windows_drive"]:
        print("WARNING  : running from a Windows drive (/mnt/...). Move to your Linux home (~) for speed.")
    if platform.system() == "Windows":
        print("NEXT     : install WSL2 first. Guide: references/windows-wsl2.md")
    managers = [k for k in ("micromamba", "mamba", "conda") if report["tools_on_path"][k]]
    print("Managers : " + (", ".join(managers) or "none"))


if __name__ == "__main__":
    main()
