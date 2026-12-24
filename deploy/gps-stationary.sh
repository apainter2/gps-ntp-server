#!/bin/bash
# Set up the receiver each time gpsd starts.
# Tell the u-blox receiver that its antenna never moves, and confirm that it agrees.
# The receiver may forget this when it loses power, so ntpdash-gps-mode.service runs it whenever gpsd starts.
set -u
# Ask for the antenna state (UBX-MON-HW) every 10 fixes, for the dashboard. Not essential, so no check.
timeout 10 ubxtool -P 15 -p CFG-MSG,10,9,10 -w 2 >/dev/null 2>&1
for _ in 1 2 3 4 5 6; do
  timeout 10 ubxtool -P 15 -p MODEL,2 -w 2 >/dev/null 2>&1
  answer=$(timeout 10 ubxtool -P 15 -p CFG-NAV5 -w 3 2>/dev/null)
  if [[ $answer == *"dynModel 2 "* ]]; then
    echo "The receiver is in stationary mode."
    exit 0
  fi
  sleep 5
done
echo "The receiver did not confirm stationary mode." >&2
exit 1
