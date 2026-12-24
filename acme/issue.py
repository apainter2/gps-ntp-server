#!/usr/bin/env python3
"""Asks Let's Encrypt to sign a request, proving control of the name through the DNS provider.

Runs as its own unprivileged user, in ntpdash-acme.service. systemd passes the provider's credentials and
the signing request. The private key is not here: the root helper keeps it. lego does the talking, and
its messages can repeat what it was given, so credentials are cut out of everything that leaves here."""
import base64
import glob
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

LEGO = "/opt/ntpdash/bin/lego"  # the official build: Debian's leaves out Cloudflare and 30 others
SERVER = os.environ.get("NTPDASH_ACME", "https://acme-v02.api.letsencrypt.org/directory")
OUT = os.environ.get("STATE_DIRECTORY", "/nonexistent")
# DNS over HTTPS, not the LAN's resolver: it may have its own version of the domain, which Let's Encrypt cannot
# see, and a router can redirect every query on port 53 to it, whatever the address
RESOLVERS = ("https://1.1.1.1/dns-query", "https://8.8.8.8/dns-query")
TIME_LIMIT, DNS_WAIT, TXT_HOLD = 540, 300, 30  # seconds
REASONS = (  # the first match counts
    (r"rateLimited|too many (certificates|failed|requests|new orders)", "Let's Encrypt has had too many requests for this name. Wait before trying again: the limits last from an hour to a week."),
    (r"error:caa", "The domain's CAA record does not allow Let's Encrypt."),
    (r"credentials information are missing|credentials missing|missing credentials|incomplete credentials", "Some of the provider's fields are missing."),
    (r"time limit exceeded", "The DNS record was created, but did not appear in the public DNS in time. Try again later."),
    (r"error:(unauthorized|dns)|no TXT record|incorrect TXT", "Let's Encrypt did not find the DNS record. Try again in a few minutes."),
    (r"no such host|connection refused|i/o timeout|network is unreachable|deadline exceeded|connection reset", "Let's Encrypt or the DNS provider could not be reached."),
    (r"zone could not be found", "The DNS provider did not find the domain. Check that the credentials are for the right account, and that they may read the domain and change its DNS records."),
    (r"error presenting token|failed to find zone|could not find zone", "The DNS provider did not accept the request. Check the credentials, and that they may change DNS records for the domain."),
)


def name_end(query):
    end = 12
    while end < len(query) and query[end]:
        end += query[end] + 1
    return end


def ask(url, query):
    r = urllib.request.Request(url, query, {"Content-Type": "application/dns-message", "Accept": "application/dns-message"})
    with urllib.request.urlopen(r, timeout=4) as answer:
        return answer.read(65535)


class Resolver(socketserver.ThreadingUDPServer):
    """A DNS server for lego, on the loopback address only. It passes each query on by HTTPS."""
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), None)
        self.first_txt, self.txt = None, 0

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()

    def finish_request(self, request, client):
        query, sock = request
        answer = self.answer(query)
        if answer:
            sock.sendto(answer, client)

    def answer(self, query):
        if len(query) < 17:
            return None
        end = name_end(query)
        urls = list(RESOLVERS)
        if query[end + 1:end + 3] == b"\0\x10":  # TXT: lego is waiting for its new record
            # An answer of "no such record" is remembered for up to an hour, so do not ask too early
            self.first_txt = self.first_txt or time.monotonic()
            if time.monotonic() - self.first_txt < TXT_HOLD:
                return self.failure(query)
            self.txt += 1
            if self.txt % 2:
                urls.reverse()
        for url in urls:
            try:
                return ask(url, query)
            except OSError:
                continue
        return self.failure(query)

    @staticmethod
    def failure(query):
        end = name_end(query)
        return query[:2] + b"\x81\x82\0\1\0\0\0\0\0\0" + query[12:end + 5]  # SERVFAIL: lego asks again


def forms(value):
    """The ways a credential can appear in a message."""
    raw = value.encode()
    return {value, urllib.parse.quote(value, safe=""), urllib.parse.quote_plus(value), json.dumps(value)[1:-1],
            base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode().rstrip("=")}


def redact(text, values):
    parts = {line.strip() for v in values for line in (v, *v.splitlines())}
    parts = {p for p in parts if len(p) > 3}

    def encoded(m):  # a credential inside a longer base64 text, such as user:password
        for text in (m[0], m[0].partition("=")[2]):
            raw = text.rstrip("=").replace("-", "+").replace("_", "/")
            try:
                said = base64.b64decode(raw + "=" * (-len(raw) % 4)).decode(errors="replace")
            except ValueError:
                continue
            if any(p in said for p in parts):
                return "[hidden]"
        return m[0]
    text = re.sub(r"\b(Basic|Bearer)\s+[^\s\"']+", r"\1 [hidden]", text)
    text = re.sub(r"[A-Za-z0-9+/_=-]{8,}", encoded, text)
    for f in sorted({f for v in parts for f in forms(v)}, key=len, reverse=True):
        text = text.replace(f, "[hidden]")
    return text


def explain(output):
    """(fixed text, the program's own last error). Only the first is written to the audit log."""
    said = output.strip().splitlines()[-1:]
    for line in output.splitlines():
        try:
            entry = json.loads(line)
            if entry["level"] == "ERROR":
                said = [str(entry.get("error") or entry.get("msg"))]
        except (ValueError, KeyError, TypeError):
            pass  # not a log line
    said = re.sub(r"^.*?: \[[^\[\]]*?: dns01: (.*)\]$", r"\1", " ".join(said), flags=re.S)  # drop lego's own preamble
    return next((text for pattern, text in REASONS if re.search(pattern, said, re.I)), "The certificate was not issued."), said[:400]


def issue(job, run=subprocess.run):
    with tempfile.TemporaryDirectory() as d:  # mode 0700, in the unit's private /tmp
        def private(name, text):
            with open(os.open(f"{d}/{name}", os.O_WRONLY | os.O_CREAT, 0o600), "w") as fh:
                fh.write(text)
            return f"{d}/{name}"
        env = {"PATH": "/usr/bin:/bin", "HOME": d, "LC_ALL": "C.UTF-8"}
        for i, (name, value) in enumerate(job["fields"].items()):
            env[name] = private(f"field{i}", value) if name in job["files"] else value
        if job["wait"]:
            env[job["wait"]] = str(DNS_WAIT)
        if "LEGO_CA_CERTIFICATES" in os.environ:  # tests only
            env["LEGO_CA_CERTIFICATES"] = os.environ["LEGO_CA_CERTIFICATES"]
        store = f"{OUT}/lego"  # keeps the Let's Encrypt account between runs
        shutil.rmtree(f"{store}/certificates", ignore_errors=True)
        with Resolver() as dns:
            r = run([LEGO, "run", "--log.format", "json", "--accept-tos", "--account-id", "ntpdash", "--server", SERVER, "--path", store, "--csr", private("request.csr", job["csr"]),
                     "--dns", job["provider"], "--dns.resolvers", "127.0.0.1:%d" % dns.server_address[1],
                     "--dns.propagation.disable-ans"],  # that check asks the domain's own servers on port 53
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                    timeout=TIME_LIMIT, cwd=d, env=env)
        output = redact(r.stdout, job["fields"].values())
        found = [p for p in glob.glob(f"{store}/certificates/*.crt") if not p.endswith(".issuer.crt")]
        if r.returncode == 0 and len(found) == 1:
            with open(found[0]) as fh:
                return {"ok": True, "chain": fh.read()}
    print("\n".join(output.splitlines()[-20:]), file=sys.stderr, flush=True)
    message, detail = explain(output)
    return {"ok": False, "message": message, "detail": detail}


def main():
    with open(os.environ["CREDENTIALS_DIRECTORY"] + "/job") as fh:
        job = json.load(fh)
    try:
        result = issue(job)
    except subprocess.TimeoutExpired:
        result = {"ok": False, "message": "Let's Encrypt or the DNS provider took too long to answer.", "detail": ""}
    path = f"{OUT}/result.json"
    with open(path + ".tmp", "w") as fh:
        json.dump({"time": time.time(), **result}, fh)
    os.replace(path + ".tmp", path)


if __name__ == "__main__":
    main()
