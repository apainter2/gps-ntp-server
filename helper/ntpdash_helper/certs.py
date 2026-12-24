"""The HTTPS certificate: inspect, upload, request (CSR) and self-sign.

Private keys are never returned, logged, or passed on a command line. A change is applied by
ntpdash-cert-apply.service, which reloads nginx and checks which certificate it serves. If that
fails, the previous files are put back."""
import binascii
import base64
import calendar
import contextlib
import fcntl
import ipaddress
import os
import re
import shutil
import tempfile
import threading
import time

from .chronyconf import ApplyError, read_text, run as real_run, write_atomic
from .siteconf import load
from .validate import Invalid

_site = load()
NAMES = (_site["name"], _site["address"])
OPENSSL = "/usr/bin/openssl"
APPLY = ["/usr/bin/systemctl", "start", "ntpdash-cert-apply.service"]
MAX_CERTS, MAX_CERT_TEXT, MAX_KEY_TEXT = 8, 20000, 10000
BLOCK = re.compile(r"-----BEGIN ([A-Z0-9 ]+)-----(.*?)-----END \1-----", re.S)
KEY_TYPES = ("PRIVATE KEY", "RSA PRIVATE KEY", "EC PRIVATE KEY")


def is_ip(name):
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def alt_names(names=NAMES):
    return ",".join(f"{'IP' if is_ip(n) else 'DNS'}:{n}" for n in names)


def facts(info):
    """What the audit log keeps about a new certificate."""
    return {"issuer": info["issuer"][:200], "fingerprint": info["fingerprint"],
            "until": time.strftime("%Y-%m-%d", time.gmtime(info["until"]))}


def pem(kind, body):
    """Rebuild a PEM block from its contents, so nothing else in the upload reaches a file."""
    try:
        raw = base64.b64decode("".join(body.split()), validate=True)
    except (binascii.Error, ValueError):
        raise Invalid("The file is damaged: its contents are not valid PEM.") from None
    text = base64.b64encode(raw).decode()
    return f"-----BEGIN {kind}-----\n" + "\n".join(text[i:i + 64] for i in range(0, len(text), 64)) + f"\n-----END {kind}-----\n"


def split_certificates(text):
    if not isinstance(text, str) or len(text) > MAX_CERT_TEXT:
        raise Invalid("The certificate is missing or too large.")
    blocks = BLOCK.findall(text)
    if any("PRIVATE KEY" in kind for kind, _ in blocks):
        raise Invalid("The certificate field contains a private key. Put the key in its own field.")
    certs = [pem("CERTIFICATE", body) for kind, body in blocks if kind == "CERTIFICATE"]
    if not certs:
        raise Invalid("No certificate was found. It must be in PEM format, starting with “-----BEGIN CERTIFICATE-----”.")
    if len(certs) > MAX_CERTS:
        raise Invalid(f"There can be at most {MAX_CERTS} certificates in the chain.")
    return certs


def clean_key(text):
    if not isinstance(text, str) or len(text) > MAX_KEY_TEXT:
        raise Invalid("The private key is missing or too large.")
    if re.search(r"BEGIN ENCRYPTED|Proc-Type:.*ENCRYPTED", text):
        raise Invalid("The private key is protected by a passphrase. Remove the passphrase first.")
    keys = [(k, b) for k, b in BLOCK.findall(text) if k in KEY_TYPES]
    if len(keys) != 1:
        raise Invalid("The key field must contain one private key in PEM format.")
    return pem(*keys[0])


def covers(name, listed):
    if name in listed:
        return True
    return any(n.startswith("*.") and "." in name and name.split(".", 1)[1] == n[2:] for n in listed)


class Certs:
    def __init__(self, run=real_run, live="/etc/nginx/ntpdash", state="/var/lib/ntpdash", tmp="/run"):
        self.run, self.live, self.state, self.tmp = run, live, state, tmp
        self.thread_lock = threading.Lock()

    @property
    @contextlib.contextmanager
    def lock(self):
        """One change at a time, also between the helper, the renewal service and makecert.py."""
        with self.thread_lock, open(f"{self.tmp}/ntpdash-cert.lock", "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield

    # ---- openssl ----
    def _ssl(self, *args):
        code, out = self.run([OPENSSL, *args])
        return out if code == 0 else None

    def _workdir(self):
        return tempfile.TemporaryDirectory(prefix="ntpdash-cert-", dir=self.tmp)  # mode 0700, in memory

    def info(self, path):
        """Facts about the first certificate in a file."""
        out = self._ssl("x509", "-in", path, "-noout", "-subject", "-issuer", "-startdate", "-enddate", "-fingerprint", "-sha256",
                        "-nameopt", "RFC2253,utf8,-esc_msb", "-ext", "subjectAltName")
        if out is None:
            raise Invalid("The certificate could not be read.")

        def field(name):
            m = re.search(rf"^{name}=(.*)$", out, re.M)
            return m.group(1).strip() if m else ""

        def date(name):
            return calendar.timegm(time.strptime(field(name), "%b %d %H:%M:%S %Y GMT"))
        subject, issuer = field("subject"), field("issuer")
        return {"subject": subject, "issuer": issuer, "self_signed": subject == issuer,
                "from": date("notBefore"), "until": date("notAfter"),
                "fingerprint": field("sha256 Fingerprint"),
                "names": [n.lower() for n in re.findall(r"(?:DNS|IP Address):([^,\s]+)", out)]}

    def describe(self):
        path = f"{self.live}/cert.pem"
        info = self.info(path)
        text = read_text(path)
        return {**info, "pem": text, "chain": text.count("BEGIN CERTIFICATE"),
                "missing": [n for n in NAMES if not covers(n, info["names"])], "wanted": list(NAMES),
                "csr": read_text(f"{self.state}/request.csr")}

    # ---- changes ----
    def _apply(self, cert, key):
        old = [(f"{self.live}/{n}", read_text(f"{self.live}/{n}"), m) for n, m in (("key.pem", 0o600), ("cert.pem", 0o644))]
        try:
            write_atomic(old[0][0], key, 0o600)
            write_atomic(old[1][0], cert, 0o644)
            code, out = self.run(APPLY, timeout=60)
            if code:
                raise RuntimeError(out)
        except Exception:
            for path, text, mode in old:
                if text is not None:
                    write_atomic(path, text, mode)
            code, _ = self.run(APPLY, timeout=60)
            raise ApplyError("failed", "The web server did not accept the certificate. The previous one "
                             + ("was restored." if code == 0 else "was put back, but the web server did not confirm it. Check the server over SSH.")) from None

    def install(self, cert_text, key_text=None, needs=None):
        """needs: a name that the certificate must cover. Without it, any of this server's names will do."""
        certs = split_certificates(cert_text)
        requested = key_text is None
        if requested:
            key = read_text(f"{self.state}/request.key")
            if key is None:
                raise Invalid("Add the private key. It can be left out only for a certificate requested from this page.")
        else:
            key = clean_key(key_text)
        with self.lock, self._workdir() as d:
            write_atomic(f"{d}/key.pem", key, 0o600)
            public = self._ssl("pkey", "-in", f"{d}/key.pem", "-pubout")
            if public is None:
                raise Invalid("The private key could not be read.")
            leaf = None
            for i, c in enumerate(certs):
                write_atomic(f"{d}/{i}.pem", c, 0o600)
                its = self._ssl("x509", "-in", f"{d}/{i}.pem", "-noout", "-pubkey")
                if its is None:
                    raise Invalid("The certificate could not be read.")
                if leaf is None and its.strip() == public.strip():
                    leaf = i
            if leaf is None:
                raise Invalid("The certificate does not belong to the key from the last request made here. Add its private key." if requested
                              else "The certificate and the private key do not belong together.")
            info, now = self.info(f"{d}/{leaf}.pem"), time.time()
            if info["until"] <= now:
                raise Invalid("The certificate has expired.")
            if info["from"] > now + 300:
                raise Invalid("The certificate is not valid yet.")
            if not any(covers(n, info["names"]) for n in ([needs] if needs else NAMES)):
                raise Invalid("The certificate is not for this server. It must list at least one of: " + ", ".join(NAMES) + ".")
            self._apply("".join([certs.pop(leaf), *certs]), key)
            if requested:
                self.forget_request()
        return info

    def forget_request(self):
        for name in ("request.key", "request.csr"):
            try:
                os.unlink(f"{self.state}/{name}")
            except FileNotFoundError:
                pass

    def _new_key(self, path, kind):
        spec = {"ec": ("EC", "ec_paramgen_curve:P-256"), "rsa": ("RSA", "rsa_keygen_bits:3072")}.get(kind) if isinstance(kind, str) else None
        if spec is None:
            raise Invalid("Choose an EC or RSA key.")
        write_atomic(path, "", 0o600)
        if self._ssl("genpkey", "-quiet", "-algorithm", spec[0], "-pkeyopt", spec[1], "-out", path) is None:
            raise ApplyError("failed", "The key could not be created.")

    def request(self, kind):
        """Make a key that stays here, and a request for a certificate authority to sign."""
        with self.lock, self._workdir() as d:
            self._new_key(f"{d}/key.pem", kind)
            if self._ssl("req", "-new", "-key", f"{d}/key.pem", "-sha256", "-subj", f"/CN={NAMES[0]}",
                         "-addext", f"subjectAltName={alt_names()}", "-out", f"{d}/csr.pem") is None:
                raise ApplyError("failed", "The request could not be created.")
            write_atomic(f"{self.state}/request.key", read_text(f"{d}/key.pem"), 0o600)
            write_atomic(f"{self.state}/request.csr", read_text(f"{d}/csr.pem"), 0o600)

    def make_request(self, names):
        """A new P-256 key and a request for these names. Returns both, and stores neither."""
        with self._workdir() as d:
            self._new_key(f"{d}/key.pem", "ec")
            if self._ssl("req", "-new", "-key", f"{d}/key.pem", "-sha256", "-subj", f"/CN={names[0]}",
                         "-addext", f"subjectAltName={alt_names(names)}", "-out", f"{d}/csr.pem") is None:
                raise ApplyError("failed", "The request could not be created.")
            return read_text(f"{d}/key.pem"), read_text(f"{d}/csr.pem")

    def make_self_signed(self, d):
        self._new_key(f"{d}/key.pem", "ec")
        if self._ssl("req", "-x509", "-new", "-key", f"{d}/key.pem", "-days", "825", "-sha256", "-subj", f"/CN={NAMES[0]}",
                     "-addext", f"subjectAltName={alt_names()}", "-addext", "basicConstraints=critical,CA:FALSE",
                     "-addext", "keyUsage=critical,digitalSignature", "-addext", "extendedKeyUsage=serverAuth",
                     "-out", f"{d}/cert.pem") is None:
            raise ApplyError("failed", "The certificate could not be created.")
        return read_text(f"{d}/cert.pem"), read_text(f"{d}/key.pem")

    def self_sign(self):
        with self.lock, self._workdir() as d:
            cert, key = self.make_self_signed(d)
            info = self.info(f"{d}/cert.pem")
            self._apply(cert, key)
        return info

    def first_time(self):
        """Used by the installer, before nginx is configured."""
        os.makedirs(self.live, mode=0o755, exist_ok=True)
        if os.path.exists(f"{self.live}/key.pem") or shutil.which(OPENSSL) is None:
            return False
        with self._workdir() as d:
            cert, key = self.make_self_signed(d)
            write_atomic(f"{self.live}/key.pem", key, 0o600)
            write_atomic(f"{self.live}/cert.pem", cert, 0o644)
        return True
