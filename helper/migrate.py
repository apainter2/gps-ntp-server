#!/usr/bin/env python3
"""One-time: move sources, refclocks and client ranges into files the helper owns.
Does nothing if /var/lib/ntpdash/config.json exists. Restarts chrony once; restores everything on failure."""
import glob
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from ntpdash_helper.chronyconf import (ChronyConfig, parse_existing, read_text, render_conf,  # noqa: E402
                                       render_sources, run, write_atomic)

MOVED = ("refclock", "allow", "authselectmode", "server", "pool")

c = ChronyConfig()
if os.path.exists(c.state):
    sys.exit(print("Already migrated"))
others = sorted(set(glob.glob("/etc/chrony/sources.d/*.sources")) - {c.sources_file})
touched = [c.main, c.sources_file, c.conf_file, *others]
before = {p: read_text(p) for p in touched}
cfg = parse_existing("\n".join(t for t in before.values() if t))
main = "\n".join(l for l in before[c.main].splitlines() if l.split()[:1] not in [[m] for m in MOVED])
main = "# Sources, reference clocks and client ranges are in sources.d/ntpdash.sources\n" \
       "# and conf.d/ntpdash.conf, written by the admin page.\n" + main.strip() + "\n"
c.check_syntax(cfg, main)

backup = "/var/lib/ntpdash/backup-" + time.strftime("%Y%m%d-%H%M%S")
os.makedirs(backup, mode=0o700)
for p, text in before.items():
    if text is not None:
        shutil.copy2(p, backup)
print("Originals saved in", backup)
try:
    write_atomic(c.main, main)
    write_atomic(c.sources_file, render_sources(cfg))
    write_atomic(c.conf_file, render_conf(cfg))
    for p in others:
        os.unlink(p)
    warnings = c.activate(cfg, restart=True)
except Exception as e:
    for p, text in before.items():
        if text is not None:
            write_atomic(p, text)
        elif os.path.exists(p):
            os.unlink(p)
    run(["/usr/bin/systemctl", "restart", "chrony.service"])
    sys.exit(f"Migration failed and was undone: {e}")
c._save(cfg, 1)
print("Migrated", len(cfg["sources"]), "sources.", *warnings)
print(json.dumps(cfg["refclocks"]), cfg["allow"])
