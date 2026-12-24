#!/usr/bin/env python3
"""Set, list or delete admin-page users. Run as root: sudo ntpdash-passwd <name>"""
import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from ntpdash_helper import validate  # noqa: E402
from ntpdash_helper.auth import Users  # noqa: E402

p = argparse.ArgumentParser(prog="ntpdash-passwd", description="Admin-page users (separate from Linux accounts)")
p.add_argument("name", nargs="?")
p.add_argument("--delete", action="store_true", help="remove the user and end their sessions")
p.add_argument("--list", action="store_true")
a = p.parse_args()
if os.geteuid():
    sys.exit("Run with sudo")
users = Users()
if a.list:
    print("\n".join(sorted(users.load())) or "No users. Login is disabled.")
    sys.exit()
if not a.name:
    p.error("give a user name")
try:
    name = validate.username(a.name)
    if a.delete:
        users.delete(name)
        print(f"Deleted {name}")
        sys.exit()
    if sys.stdin.isatty():
        first = getpass.getpass(f"New admin-page password for {name}: ")
        if first != getpass.getpass("Again: "):
            sys.exit("Passwords differ. Nothing changed.")
    else:
        first = sys.stdin.readline().rstrip("\n")
    users.set(name, first)
    print(f"Password set for {name}. Any open sessions for this user have ended.")
except KeyError:
    sys.exit("No such user")
except ValueError as e:
    sys.exit(str(e))
