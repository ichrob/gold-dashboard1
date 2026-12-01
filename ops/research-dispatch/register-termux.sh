#!/data/data/com.termux/files/usr/bin/bash
# Run locally on the Samsung to register with Android JobScheduler.
set -eu
command -v termux-job-scheduler >/dev/null || {
  echo 'Termux:API und das Termux-Paket termux-api werden benötigt.' >&2
  exit 1
}
repo=$(cd "$(dirname "$0")/../.." && pwd)
test -f "$HOME/.config/bob-research/dispatch-pairing.pem"
dir="$HOME/.local/lib/bob-research"
mkdir -p "$dir"
umask 077
entry="$dir/daily"
printf '#!%s\ncd %q || exit 1\nexport BOB_INTRADAY_RESEARCH_ENABLED=1\nexec %q -m gold_research_external\n' \
  "$(command -v bash)" "$repo" "$(command -v python)" > "$entry.tmp"
chmod 700 "$entry.tmp"
mv "$entry.tmp" "$entry"
termux-job-scheduler --job-id 2251 --script "$entry" --period-ms 900000 \
  --network unmetered --charging true --persisted true
