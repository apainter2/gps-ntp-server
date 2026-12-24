#!/bin/bash
# Copy the committed files that may be published into a new folder, without Git history, and check them.
# Usage: scripts/export_public.sh NEW_FOLDER. It uploads nothing.
set -euo pipefail
OUT=${1:?Usage: scripts/export_public.sh NEW_FOLDER}; D=$(cd "$(dirname "$0")/.." && pwd)
[ ! -e "$OUT" ] || { echo "$OUT already exists" >&2; exit 1; }
mkdir -p "$OUT"
git -C "$D" archive HEAD | tar -x -C "$OUT"
python3 -B -I "$OUT/scripts/check_privacy.py" --private "$D"
echo "Exported to $OUT. Look at every image before publishing."
