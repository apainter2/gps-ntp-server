#!/usr/bin/env python3
"""Download navigation-satellite and ISS orbits from CelesTrak for the dashboard globe.

Runs once a day as an unprivileged user. CelesTrak is a free service that blocks clients which
download too often, so each group is skipped if the saved copy is less than two hours old, and the
previous copy is kept when a download fails."""
import json
import os
import sys
import time
import urllib.request

OUT = os.environ.get("NTPDASH_ORBITS", "/var/lib/ntpdash-orbits/orbits.json")
URL = "https://celestrak.org/NORAD/elements/gp.php?{}&FORMAT=json"
GROUPS = {"GPS": "GROUP=gps-ops", "GLONASS": "GROUP=glo-ops", "Galileo": "GROUP=galileo",
          "BeiDou": "GROUP=beidou", "SBAS": "GROUP=sbas", "ISS": "CATNR=25544"}
FIELDS = ("OBJECT_NAME", "OBJECT_ID", "EPOCH", "MEAN_MOTION", "ECCENTRICITY", "INCLINATION", "RA_OF_ASC_NODE",
          "ARG_OF_PERICENTER", "MEAN_ANOMALY", "EPHEMERIS_TYPE", "CLASSIFICATION_TYPE", "NORAD_CAT_ID",
          "ELEMENT_SET_NO", "REV_AT_EPOCH", "BSTAR", "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT")
MIN_AGE = 2 * 3600
MAX_BYTES = 2_000_000


def clean(rows):
    """Keep the orbit fields only, and only from rows that look like orbits."""
    out = []
    for r in rows:
        if isinstance(r, dict) and all(isinstance(r.get(k), (str, int, float)) for k in FIELDS):
            out.append({k: r[k][:60] if isinstance(r[k], str) else r[k] for k in FIELDS})
    return out


def download(query):
    req = urllib.request.Request(URL.format(query), headers={"User-Agent": "ntp-dashboard/1.0 (daily fetch, cached)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return clean(json.loads(r.read(MAX_BYTES)))


def update(saved, now, get=download):
    """Return (new data, names of groups that failed)."""
    data, failed = dict(saved), []
    for name, query in GROUPS.items():
        if now - data.get(name, {}).get("fetched", 0) < MIN_AGE:
            continue
        try:
            rows = get(query)
            if not rows:
                raise ValueError("no usable orbits")
            data[name] = {"fetched": int(now), "sats": rows}
            print(f"{name}: {len(rows)} orbits")
        except Exception as e:
            failed.append(name)
            print(f"{name}: kept the previous copy ({e})", file=sys.stderr)
    return data, failed


def main():
    try:
        with open(OUT) as fh:
            saved = json.load(fh)
    except (OSError, ValueError):
        saved = {}
    data, failed = update(saved, time.time())
    with open(OUT + ".tmp", "w") as fh:
        json.dump(data, fh, separators=(",", ":"))
    os.replace(OUT + ".tmp", OUT)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
