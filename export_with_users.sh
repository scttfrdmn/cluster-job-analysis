#!/bin/bash
#
# Export SLURM job data WITH user/group information
# Compatible with anonymize_cluster_data.sh and all analysis tools
#
# Usage: ./export_with_users.sh [options] [START_DATE] [END_DATE]
#   START_DATE: YYYY-MM-DD (default: 1 year ago)
#   END_DATE:   YYYY-MM-DD (default: today)
#   --format csv|json|jsonl, --incremental, --state-file FILE, --reset:
#   see "Output formats and incremental exports" in README.md
#
# Examples:
#   ./export_with_users.sh                        # Last year
#   ./export_with_users.sh 2024-01-01 2024-12-31 # Full year 2024
#   ./export_with_users.sh 2024-10-01 2024-10-31 # October 2024
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Date range: the arguments, or one year ago through today
# --format, --incremental, --state-file and --reset, anywhere; the rest are dates
sje_parse_options "$@" || exit 1
set -- ${SJE_ARGS[@]+"${SJE_ARGS[@]}"}
START_DATE=$(sje_date_arg slurm start "${1:-}") || exit 1
END_DATE=$(sje_date_arg slurm end "${2:-}") || exit 1
sje_check_range slurm "${START_DATE}" "${END_DATE}"

# Output filename with timestamp
OUTPUT_FILE="slurm_jobs_with_users_$(date +%Y%m%d).csv"
TEMP_FILE=$(mktemp)
SQUEUE_FILE=$(mktemp)
trap 'rm -f "${TEMP_FILE}" "${SQUEUE_FILE}"' EXIT

echo "================================================================"
echo "SLURM Job Data Export with User Information"
echo "================================================================"
echo ""
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Log export start
log_export_start "SLURM" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

# Detect SLURM version for metadata column
SLURM_VERSION=$(sinfo --version 2>/dev/null | awk '{print $NF}' || echo "unknown")
echo "Detected SLURM version: ${SLURM_VERSION}"

# Runaway check (#26): snapshot the jobs the controller knows about BEFORE
# querying accounting, so that only jobs which started before the snapshot
# are judged. This is read-only; the exporter never calls sacctmgr.
RUNAWAY_SNAPSHOT=""
RUNAWAY_NOTE=""
SNAPSHOT_TIME=$(date '+%Y-%m-%dT%H:%M:%S')
if ! squeue --all --array --noheader --format='%A|%V' > "${SQUEUE_FILE}" 2>/dev/null; then
    RUNAWAY_NOTE="squeue failed or is not available"
elif ! SLURM_CONFIG=$(scontrol show config 2>/dev/null); then
    RUNAWAY_NOTE="could not read PrivateData from scontrol show config"
else
    PRIVATE_DATA=$(awk -F'= *' '/^PrivateData /{print $2}' <<< "${SLURM_CONFIG}")
    SLURM_USER=$(awk -F'= *' '/^SlurmUser /{print $2}' <<< "${SLURM_CONFIG}")
    SLURM_USER="${SLURM_USER%%(*}"
    CURRENT_USER=$(id -un)
    CURRENT_UID=$(id -u)
    if [[ ",${PRIVATE_DATA}," == *",jobs,"* ]] && [[ "${CURRENT_UID}" != "0" ]] \
        && [[ "${CURRENT_USER}" != "${SLURM_USER}" ]]; then
        RUNAWAY_NOTE="PrivateData=jobs hides other users' jobs from squeue"
    else
        RUNAWAY_SNAPSHOT="${SQUEUE_FILE}"
    fi
fi

# Export with sacct (pipe-separated output). Job rows and their step rows are
# both requested: memory use is recorded on the steps (#19).
#
# sacct reads a bare date as midnight at its start, so the end is given as the
# day's last second: otherwise the end day is left out (#67).
#
# Without --state, sacct returns every job in any state during the window:
# pending, running or ended. With --incremental, it asks only for jobs that
# ended (for these states sacct matches the end time), so each job is
# exported once, by the run that covers the day it ended.
SACCT_STATES=()
if [[ "${SJE_INCREMENTAL}" == 1 ]]; then
    SACCT_STATES=("--state=BF,CA,CD,DL,F,NF,OOM,PR,TO")
fi
echo "Querying SLURM accounting database..."
sacct -a \
  --format=User,Group,Account,JobID,JobIDRaw,JobName,ReqCPUS,ReqMem,NNodes,NodeList,Submit,Eligible,Start,End,ExitCode,State,Reason,MaxRSS,TRESUsageInTot,TotalCPU,Elapsed,TimelimitRaw,AllocCPUS,Partition,QOS,Priority,Reservation,AllocTRES,ReqTRES,TRESUsageInMax \
  --starttime "${START_DATE}" \
  --endtime "${END_DATE}T23:59:59" \
  ${SACCT_STATES[@]+"${SACCT_STATES[@]}"} \
  --parsable2 \
  > "${TEMP_FILE}"

if [[ "${VERBOSE:-0}" == "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Raw sacct output (first 5 lines):" >&2
    head -5 "${TEMP_FILE}" >&2
    echo "  ... ($(wc -l < "${TEMP_FILE}") total lines)" >&2
    echo "================================================================" >&2
fi

echo "Converting to standardized CSV format..."

# Convert pipe-separated sacct output to standardized comma-separated CSV
sje_python slurm_jobs "${TEMP_FILE}" "${OUTPUT_FILE}" "slurm" "${SLURM_VERSION}" "${RUNAWAY_SNAPSHOT}" "${SNAPSHOT_TIME}" "${RUNAWAY_NOTE}"

sje_finish_export "SLURM" "${OUTPUT_FILE}"
sje_save_state slurm "$(sje_day_end slurm "${END_DATE}")"
sje_next_steps "${OUTPUT_FILE}" "slurm"
