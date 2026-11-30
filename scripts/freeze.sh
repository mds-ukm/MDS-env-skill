#!/usr/bin/env bash
# Write a reproducibility snapshot of the installed environments to lock/<timestamp>/.
# These files are what a paper's methods section or supplement should cite.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${HERE}/lock/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$OUT"

for env in mds-md mds-dock mds-mgltools; do
  micromamba env list | grep -qE "(^|[[:space:]])${env}([[:space:]]|$)" || continue
  micromamba env export -n "$env" --explicit > "$OUT/${env}.explicit.txt"   # exact URLs + md5, same platform
  micromamba env export -n "$env"            > "$OUT/${env}.export.yml"     # readable versions + builds
done
micromamba run -n mds-dock pip freeze             > "$OUT/mds-dock.pip-freeze.txt" || true
micromamba run -n mds-md gmx -quiet --version     > "$OUT/gromacs-version.txt" 2>&1 || true
cp "${HERE}/env_report.json" "$OUT/" 2>/dev/null || python3 "${HERE}/scripts/detect_env.py" --json > "$OUT/env_report.json"
[[ -f "${HERE}/config/storage.json" ]] && cp "${HERE}/config/storage.json" "$OUT/"
[[ -f "${HERE}/verify_report.json" ]] && cp "${HERE}/verify_report.json" "$OUT/"
echo "Snapshot written to $OUT"
echo "Rebuild on the same platform with: micromamba create -n mds-dock -f $OUT/mds-dock.explicit.txt"
