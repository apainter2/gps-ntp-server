"""The values that differ between installations: names, addresses and networks.

They are kept in site.conf, which is not in the repository. deploy.sh copies it to
/etc/ntpdash/site.conf. See site.example.conf."""
import ipaddress
import os
import re

PATH = os.environ.get("NTPDASH_SITE", "/etc/ntpdash/site.conf")
KEYS = ("NAME", "ADDRESS", "LAN", "NTP_ONLY")
MAX_NTP_ONLY = 15
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
_NAME = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")


class SiteError(ValueError):
    pass


def _network(key, text):
    try:
        net = ipaddress.IPv4Network(text)
    except ValueError:
        raise SiteError(f"{key}: {text!r} is not a network in the form 10.0.0.0/24") from None
    if not any(net.subnet_of(p) for p in PRIVATE):
        raise SiteError(f"{key}: {net} is not a private network")
    return net


def parse(text):
    """Every value ends up in nginx, nftables and systemd files, so nothing unusual is let through."""
    raw = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or key not in KEYS or key in raw:
            raise SiteError(f"line {n}: expected each of {', '.join(KEYS)} once, as KEY=value")
        raw[key] = value.strip()
    missing = [k for k in KEYS if k not in raw]
    if missing:
        raise SiteError("missing: " + ", ".join(missing))
    if not _NAME.fullmatch(raw["NAME"]):
        raise SiteError("NAME must be a full host name in lower case, such as ntp.example.com")
    try:
        address = ipaddress.IPv4Address(raw["ADDRESS"])
    except ValueError:
        raise SiteError("ADDRESS must be an IPv4 address") from None
    lan = _network("LAN", raw["LAN"])
    if address not in lan:
        raise SiteError("ADDRESS must be inside LAN")
    ntp_only = [_network("NTP_ONLY", x) for x in raw["NTP_ONLY"].split()]
    if len(ntp_only) > MAX_NTP_ONLY:
        raise SiteError(f"NTP_ONLY: there can be at most {MAX_NTP_ONLY} networks")
    every = [lan, *ntp_only]
    if any(a.overlaps(b) for i, a in enumerate(every) for b in every[:i]):
        raise SiteError("NTP_ONLY: the networks must not overlap each other or LAN")
    return {"name": raw["NAME"], "address": str(address), "lan": lan, "ntp_only": ntp_only}


def load(path=None):
    path = path or PATH
    try:
        with open(path) as fh:
            return parse(fh.read())
    except FileNotFoundError:
        raise SystemExit(f"{path} is missing. Copy site.example.conf to site.conf, change it, and deploy again.") from None
    except SiteError as e:
        raise SystemExit(f"{path}: {e}") from None


def render(template, site):
    """Fill in a file from deploy/ or config/pi/."""
    nets = ", ".join(map(str, site["ntp_only"]))
    values = {"NAME": site["name"], "ADDRESS": site["address"], "LAN": str(site["lan"]),
              "ALLOW": "\n".join(f"allow {n}" for n in [site["lan"], *site["ntp_only"]]),
              "NTP_ONLY_RULE": f"ip saddr {{ {nets} }} udp dport 123 accept # NTP only" if nets else "# no networks with NTP only"}

    def value(m):
        if m[1] not in values:
            raise SiteError(f"unknown placeholder {m[0]}")
        return values[m[1]]
    return re.sub(r"@([A-Z_]+)@", value, template)
