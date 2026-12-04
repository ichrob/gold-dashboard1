#!/data/data/com.termux/files/usr/bin/bash
# Run locally on the Samsung to register with Android JobScheduler.
set -eu
mode=${1:-register}
case "$mode" in
  register|--entry-only) ;;
  *)
    echo 'Usage: register-termux.sh [--entry-only]' >&2
    exit 2
    ;;
esac
repo=$(cd "$(dirname "$0")/../.." && pwd)
test -f "$HOME/.config/bob-research/dispatch-pairing.pem"
dir="$HOME/.local/lib/bob-research"
mkdir -p "$dir"
umask 077
entry="$dir/daily"
printf '#!%s\ncd %q || exit 1\nexport BOB_INTRADAY_RESEARCH_ENABLED=1\nexport BOB_RESEARCH_INVOCATION_SOURCE=registered-entry-2251\nexec %q -m gold_research_external\n' \
  "$(command -v bash)" "$repo" "$(command -v python)" > "$entry.tmp"
chmod 700 "$entry.tmp"
mv "$entry.tmp" "$entry"
if [ "$mode" = "--entry-only" ]; then
  echo 'Updated existing JobScheduler entry without registering a job.'
  exit 0
fi
command -v termux-job-scheduler >/dev/null || {
  echo 'Termux:API und das Termux-Paket termux-api werden benötigt.' >&2
  exit 1
}
termux-job-scheduler --job-id 2251 --script "$entry" --period-ms 900000 \
  --network unmetered --charging false --persisted true
