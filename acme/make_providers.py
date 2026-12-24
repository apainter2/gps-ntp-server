#!/usr/bin/env python3
"""Rebuild helper/ntpdash_helper/providers.json from lego's own help. Run it after
changing the version of lego in deploy/install.sh:  python3 make_providers.py [lego] > providers.json"""
import json
import re
import subprocess
import sys

LEGO = sys.argv[1] if len(sys.argv) > 1 else "/opt/ntpdash/bin/lego"
LEFT_OUT = {"exec", "manual",  # run a program, and wait for a person
            "acmedns",         # needs a file that is kept between runs, and a CNAME made half way
            "stackpath", "versio",  # this version of lego says that they have shut down
            "hyperone"}        # takes its login only from a file in the user's home folder
SKIP = {"AWS_PROFILE", "AWS_SDK_LOAD_CONFIG", "AKAMAI_EDGERC", "AKAMAI_EDGERC_SECTION",  # name files on this server
        "AWS_SHARED_CREDENTIALS_FILE", "OCI_CONFIG_FILE", "DNSUPDATE_TSIG_GSS_KEYTAB_FILE",
        "GCE_SERVICE_ACCOUNT"}  # the last is the same as GCE_SERVICE_ACCOUNT_FILE
TIMING = re.compile(r"_(TTL|TIMEOUT|POLLING_INTERVAL|SEQUENCE_INTERVAL|MAX_RETRIES)$")
NOISE = r"^Managed by the AWS client\. |\s*\('AWS_\w+' is not supported[^)]*\)| \(since v[^)]*\)| \(Default: \)|, managed by the Akamai EdgeGrid client"
SECRET = re.compile(r"KEY|SECRET|TOKEN|PASS|PWD|CREDENTIAL|AUTH|HMAC|MAPPING|SID|OTP")
FIRST = {"cloudflare": ["CF_DNS_API_TOKEN"]}
HINT = {"cloudflare": "In Cloudflare, open My Profile, API Tokens, and create a token with the permissions “Zone, DNS, Edit” and “Zone, Zone, Read”, limited to this domain."}


def helptext(*code):
    return subprocess.run([LEGO, "dnshelp", *(("-c", code[0]) if code else ())], capture_output=True, text=True, check=True).stdout


def variables(text, title):
    block = re.search(rf"^{title}:\n((?:  - .*\n)+)", text, re.M)
    return re.findall(r'^  - "([^"]+)":\s*(.*)$', block[1], re.M) if block else []


def tidy(about):
    text = re.sub(NOISE, "", re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", about))[:200]
    return text[:1].upper() + text[1:] if not text.startswith("http") else text


def provider(code):
    text = helptext(code)
    fields = []
    options = variables(text, "Additional Configuration")
    for name, about in variables(text, "Credentials") + [o for o in options if not TIMING.search(o[0])]:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]+", name) or about.startswith("Alias to") or name in SKIP:
            continue
        kind = "file" if re.search(r"_(FILE|PATH)$", name) or "path to the" in about.lower() else "secret" if SECRET.search(name) else "text"
        fields.append({"name": name, "about": tidy(about), "kind": kind,
                       **({"extra": True} if (name, about) in options or name not in FIRST.get(code, [name]) else {})})
    first = FIRST.get(code, [])
    fields.sort(key=lambda f: f["name"] not in first)
    return {"name": re.search(r"^Configuration for (.+)\.$", text, re.M)[1], "url": f"https://go-acme.github.io/lego/dns/{code}/",
            "hint": HINT.get(code), "wait": next((n for n, _ in options if n.endswith("_PROPAGATION_TIMEOUT")), None), "fields": fields}


codes = [c.strip() for c in re.search(r"^Supported DNS providers:\n(.*)$", helptext(), re.M)[1].split(",")]
out = {c: provider(c) for c in codes if c not in LEFT_OUT}
print(json.dumps(dict(sorted(out.items(), key=lambda x: x[1]["name"].lower())), indent=1, ensure_ascii=False))
