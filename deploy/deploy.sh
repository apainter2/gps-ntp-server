#!/bin/bash
# Deploy the dashboard and admin interface to the Pi. Usage: ./deploy/deploy.sh [host]
# Safe to run again. The first run moves chrony settings into helper-owned files and restarts chrony once.
set -euo pipefail
H=${1:-ntp}; D=$(cd "$(dirname "$0")/.." && pwd)
python3 -B "$D/deploy/render.py" "$D/site.conf"  # stop here if site.conf is missing or wrong
S=$(ssh "$H" 'mktemp -d')
trap 'ssh "$H" "rm -rf $S"' EXIT
rsync -a --exclude __pycache__ "$D"/{collector,static,admin-static,helper,web,orbits,alerts,acme,deploy,site.conf} "$H:$S/"
ssh -t "$H" "sudo bash $S/deploy/install.sh $S"  # -t lets sudo ask for a password
