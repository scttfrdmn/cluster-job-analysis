#!/bin/bash
#
# Export HTCondor Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# How many days back to query (default 365). It goes into the condor_history
# constraint expression, so only a plain number is accepted.
DAYS_AGO="${1:-365}"
if ! validate_days_back "${DAYS_AGO}"; then
    log_validation_failure "days" "${DAYS_AGO}"
    exit 1
fi
DAYS_AGO=$((10#${DAYS_AGO}))
OUTPUT_FILE="htcondor_jobs_with_users_$(date +%Y%m%d).csv"
log_export_start "HTCondor" "days=${DAYS_AGO} output=${OUTPUT_FILE}"

echo "Exporting HTCondor job data with user/group information..."
echo "Querying last ${DAYS_AGO} days"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check if condor_history is available
if ! command -v condor_history &> /dev/null; then
    echo "ERROR: condor_history command not found. Is HTCondor installed?"
    exit 1
fi

CONDOR_VERSION=$(condor_version 2>/dev/null | awk '/CondorVersion/{print $2}' || echo "unknown")
echo "Detected HTCondor version: ${CONDOR_VERSION}"
echo "Querying HTCondor history (this may take several minutes)..."

# Use condor_history to export job history
# -long format gives all attributes
# We'll convert to CSV

TEMP_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE"' EXIT

# Export with condor_history
# -constraint 'JobStatus == 4' means completed jobs
# Add -file option if using file-based history

condor_history -constraint "CompletionDate > (time() - (${DAYS_AGO} * 86400))" \
    -af:ht \
    Owner \
    AcctGroup \
    AccountingGroup \
    ClusterId \
    ProcId \
    JobStatus \
    JobPrio \
    RequestCpus \
    RequestMemory \
    RequestGPUs \
    NumJobStarts \
    LastRemoteHost \
    QDate \
    JobStartDate \
    CompletionDate \
    ExitCode \
    MemoryUsage \
    RemoteSysCpu \
    RemoteUserCpu \
    RemoteWallClockTime \
    CumulativeRemoteSysCpu \
    CumulativeRemoteUserCpu \
    > "${TEMP_FILE}"

if [[ "${VERBOSE:-0}" = "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Raw condor_history output (first 5 lines):" >&2
    head -5 "${TEMP_FILE}" >&2
    echo "  ... ($(wc -l < "${TEMP_FILE}") total lines)" >&2
    echo "================================================================" >&2
fi

echo "Parsing HTCondor output into CSV format..."

# Parse condor_history output into CSV
sje_python htcondor_jobs "${TEMP_FILE}" "${OUTPUT_FILE}" "htcondor" "${CONDOR_VERSION}"

sje_finish_export "HTCondor" "${OUTPUT_FILE}"
sje_next_steps "${OUTPUT_FILE}" "htcondor"
