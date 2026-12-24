#!/usr/bin/env python3
"""Record pending updates and whether a reboot is needed. Root, hourly and after each apt job.
Full list: /var/lib/ntpdash/updates.json (helper only). Counts: /run/ntpdash-public/summary.json."""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from ntpdash_helper.chronyconf import read_text, run, write_atomic  # noqa: E402


def packages():
    import apt
    _, out = run(["/usr/bin/apt-get", "-s", "--with-new-pkgs", "upgrade"], timeout=120)
    installable = set(re.findall(r"^Inst (\S+)", out, re.M))
    found = []
    for p in apt.Cache():
        if p.is_upgradable:
            found.append({"name": p.shortname, "current": p.installed.version, "new": p.candidate.version,
                          "summary": p.candidate.summary,
                          "security": any(o.label == "Debian-Security" for o in p.candidate.origins),
                          "held": p.shortname not in installable})
    return sorted(found, key=lambda x: (not x["security"], x["name"]))


def restart_state():
    _, out = run(["/usr/sbin/needrestart", "-b", "-r", "l"], timeout=120)
    kernel = re.search(r"^NEEDRESTART-KSTA: (\d)", out, re.M)
    pkgs = (read_text("/run/reboot-required.pkgs") or "").split()
    reasons = [f"updated {p}" for p in sorted(set(pkgs))]
    if kernel and kernel.group(1) in "23":
        reasons.append("a newer kernel is installed")
    return {"reboot": bool(reasons) or os.path.exists("/run/reboot-required"), "reboot_reasons": reasons,
            "services": re.findall(r"^NEEDRESTART-SVC: (\S+)", out, re.M)}


def lists_age():
    try:
        return int(os.stat("/var/lib/apt/lists").st_mtime)
    except OSError:
        return None


pending = {"checked": int(time.time()), "lists_updated": lists_age(), "packages": packages(), **restart_state()}
write_atomic("/var/lib/ntpdash/updates.json", json.dumps(pending), 0o600)
write_atomic("/run/ntpdash-public/summary.json", json.dumps({
    "checked": pending["checked"], "updates": len(pending["packages"]),
    "security": sum(p["security"] for p in pending["packages"]), "reboot": pending["reboot"]}))
