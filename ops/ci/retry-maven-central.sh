#!/usr/bin/env bash
# Retry only Maven Central dependency resolution rate limits, not test failures.
set -euo pipefail
if (( $# == 0 )); then
  echo "Usage: $0 command [args...]" >&2
  exit 2
fi
log=$(mktemp)
trap 'rm -f "$log"' EXIT
for attempt in 1 2 3; do
  set +e
  "$@" 2>&1 | tee "$log"
  rc=${PIPESTATUS[0]}
  set -e
  if (( rc == 0 )); then exit 0; fi
  if (( attempt == 3 )); then exit "$rc"; fi
  if ! grep -Eqi 'Could not (resolve|get|download)|Could not resolve all files' "$log" ||
     ! grep -Eqi 'https://repo\.maven\.apache\.org/maven2/.*(429|Too Many Requests)' "$log" ||
     grep -Eqi 'There were failing tests|Tests failed|[1-9][0-9]* tests? (failed|completed.*, [1-9][0-9]* failed)|AssertionFailedError|AssertionError' "$log"; then
    exit "$rc"
  fi
  delay=$(( 15 * attempt * attempt ))
  echo "Maven Central dependency rate limit: retry $((attempt + 1))/3 in ${delay}s." >&2
  sleep "$delay"
done
