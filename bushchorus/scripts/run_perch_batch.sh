#!/usr/bin/env bash
# Starts one background step02_run_birdnet.py process per deployment (PROFILE, default perch).
# Each process logs to its own timestamped file in logs/ and appends a timing row to
# logs/perf.csv. Its stdout is discarded and its stderr is appended to logs/launch_errors.log.
#
# Usage:
#   scripts/run_perch_batch.sh                          # the default deployments
#   scripts/run_perch_batch.sh <site>/<location> ...    # the deployments named
#   PYTHON=<interpreter> PROFILE=<profile> scripts/run_perch_batch.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-python}"
PROFILE="${PROFILE:-perch}"

deps=("$@")
if [ ${#deps[@]} -eq 0 ]; then
  # Default: the deployments in config.DEPLOYMENTS, less the skipped and ad-hoc ones.
  read -r -a deps <<<"$($PY -c 'import config; print(" ".join(d["id"] for d in config.DEPLOYMENTS if not d["skip"] and d["source"] != "ad-hoc"))')"
fi
if [ ${#deps[@]} -eq 0 ]; then
  echo "no deployment to run: config.DEPLOYMENTS holds none that is not skipped or ad-hoc" >&2
  exit 1
fi

mkdir -p logs
for dep in "${deps[@]}"; do
  nohup "$PY" scripts/step02_run_birdnet.py --dep "$dep" --profile "$PROFILE" \
      >/dev/null 2>>logs/launch_errors.log &
  echo "launched $PROFILE $dep (pid $!)"
done
echo "all launched — per-run logs: bushchorus/logs/${PROFILE}_*.log ; perf: bushchorus/logs/perf.csv"
echo "watch one with:  tail -f \$(ls -t bushchorus/logs/${PROFILE}_*.log | head -1)"
