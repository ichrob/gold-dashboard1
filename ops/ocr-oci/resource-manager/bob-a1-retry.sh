#!/usr/bin/env bash
# The shared Cloudflare worker owns bounded Apply retries for this stack.
# This historical Cloud Shell entry point now only reconciles existing state.
set -euo pipefail
if (( $# < 1 || $# > 2 )); then
  echo "Usage: $0 <existing Zurich stack OCID> [reviewed plan job OCID]" >&2
  exit 2
fi
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
exec python3 "$here/../../oracle_a1_retry/cloudshell_preflight.py" "$@"
