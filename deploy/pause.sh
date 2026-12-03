#!/usr/bin/env bash
# The overload switch: pause C++ runs, Python runs or both, with a clear message for visitors, instead of letting runs
# wait in the queue until they time out. It takes effect within a second, with no restart, and survives updates.
#
#   sudo deploy/pause.sh cpp                    pause C++ runs; Python keeps working
#   sudo deploy/pause.sh python                 pause Python runs
#   sudo deploy/pause.sh all                    pause both; saved recordings and the examples still open
#   sudo deploy/pause.sh cpp "Back at 14:00."   visitors see this message instead of the standard one
#   sudo deploy/pause.sh off                    run everything again
#   deploy/pause.sh                             show what is paused
set -euo pipefail
FILE=/var/lib/codeviz/control/pause           # the app containers read it (CODEVIZ_PAUSE_FILE, deploy/compose.yaml)

case "${1:-}" in
  "")
    if [ -s "$FILE" ]; then
      echo "Paused: $(head -n 1 "$FILE")"
      tail -n +2 "$FILE" | sed 's/^/Message: /'
    else
      echo "Nothing is paused."
    fi
    ;;
  off|cpp|python|all)
    [ "$(id -u)" = 0 ] || { echo "Run it with sudo: sudo $0 $*" >&2; exit 1; }
    [ -d "$(dirname "$FILE")" ] || { echo "No $(dirname "$FILE"): run sudo deploy/setup.sh first." >&2; exit 1; }
    if [ "$1" = off ]; then
      rm -f "$FILE"
      echo "Nothing is paused."
      exit 0
    fi
    what=$1
    shift
    tmp=$(mktemp "$FILE.XXXXXX")
    {
      echo "$what"
      if [ $# -gt 0 ]; then echo "$*"; fi
    } > "$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$FILE"
    echo "Paused: $what. sudo $0 off runs everything again."
    ;;
  *)
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
