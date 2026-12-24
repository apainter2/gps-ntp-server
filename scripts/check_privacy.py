#!/usr/bin/env python3
"""Fail if files to be published contain likely secrets or details of a real network.

Checks every tracked file, except those that .gitattributes keeps out of the export.
Outside a Git repository it checks every file. It never prints what it found.

The patterns are generic. To look for your own names and addresses too, it reads
site.conf, and privacy.local.txt with one text per line. Git ignores both.
Use --private FOLDER to read them from another folder. It cannot read images.
"""
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
IPV4 = rb"(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}"
PATTERNS = {
    "private key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40}"),
    "access token": re.compile(rb"\b(?:glpat-|ghp_|github_pat_|xox[bap]-|sk-(?:ant-|proj-)?)[A-Za-z0-9_-]{16,}"),
    "Telegram token": re.compile(rb"\b\d{8,10}:AA[A-Za-z0-9_-]{33}\b"),
    "private address": re.compile(rb"(?<![\d.])" + IPV4 + rb"(?![\d.]*\d)"),
    "MAC address": re.compile(rb"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])"),
    "home directory": re.compile(rb"(?:/home/|/Users/|C:\\Users\\)(?!operator\b)[A-Za-z0-9_.-]+"),
    "email address": re.compile(rb"\b[A-Za-z0-9_.+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b"),
}
# The example networks 10.0.0.0/24 to 10.0.50.0/24, and the definitions of the private ranges,
# example mail domains, and systemd units such as name@instance.service
EXAMPLES = {
    "private address": re.compile(rb"10\.0\.(?:0|20|30|40|50)\.\d{1,3}$|10\.0\.0\.0$|172\.16\.0\.0$|192\.168\.0\.0$"),
    "email address": re.compile(rb"@(?:[a-z0-9-]+\.)*(?:example(?:\.(?:com|org|net|invalid))?|test|invalid|localhost|service)$"),
}
VENDOR = "static/vendor/"  # authors' addresses in licences are meant to be public


def files(root):
    if not (root / ".git").exists():
        return [str(p.relative_to(root)) for p in sorted(root.rglob("*")) if p.is_file()], []
    git = lambda *args, **kw: subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, **kw).stdout
    listed = git("ls-files", "-z")
    fields = git("check-attr", "-z", "--stdin", "export-ignore", input=listed).decode().split("\0")
    skipped = {name for name, value in zip(fields[0::3], fields[2::3]) if value == "set"}
    return [n for n in listed.decode().split("\0") if n and n not in skipped], sorted(skipped)


def private_texts(folder):
    found = set()
    site, extra = folder / "site.conf", folder / "privacy.local.txt"
    if site.exists():
        for line in site.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = (part.strip() for part in line.split("=", 1))
                for item in value.split():
                    found.add(item)
                    if key == "NAME":
                        found.add(item.partition(".")[2])  # the domain
    if extra.exists():
        found.update(line.strip() for line in extra.read_text().splitlines())
    return sorted(t.lower().encode() for t in found if len(t) > 3)


def scan(name, data, private):
    for label, pattern in PATTERNS.items():
        if label == "email address" and name.startswith(VENDOR):
            continue
        for match in pattern.finditer(data):
            if label not in EXAMPLES or not EXAMPLES[label].search(match.group()):
                yield match.start(), label
    lower = name.lower().encode() + b"\n" + data.lower()
    for text in private:
        at = lower.find(text)
        if at >= 0:
            yield max(0, at - len(name) - 1), "private text"


def main():
    args = sys.argv[1:]
    private = private_texts(Path(args[args.index("--private") + 1]) if "--private" in args else HERE)
    names, skipped = files(HERE)
    failures = 0
    for name in names:
        path = HERE / name
        if not path.is_file():
            continue
        data = path.read_bytes()
        for start, label in scan(name, data, private):
            print(f"{name}:{data.count(b'\n', 0, start) + 1}: possible {label}")
            failures += 1
    if skipped:
        print("not checked, because they are not published: " + ", ".join(skipped))
    print(f"privacy check: {len(names)} files, {len(private)} private texts, {failures} finding(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
