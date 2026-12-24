"""Input rules. Everything that reaches a config file or a command line passes here first."""
import ipaddress
import math
import re

from . import siteconf

MAX_SOURCES = 32
MAX_RANGES = 16
FLAGS = ("enabled", "nts", "prefer", "trust", "noselect")
# What nftables admits to port 123. After a change in site.conf, render /etc/nftables.conf again.
_SITE = siteconf.load()
LAN, NTP_ONLY = _SITE["lan"], tuple(_SITE["ntp_only"])
FIREWALL_RANGES = (LAN, *NTP_ONLY)
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]{1,127}")
_USER = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


class Invalid(ValueError):
    """The message is safe to show to the admin."""


def exact_keys(obj, required, optional=()):
    if not isinstance(obj, dict):
        raise Invalid("Expected an object")
    unknown = set(obj) - set(required) - set(optional)
    missing = set(required) - set(obj)
    if unknown:
        raise Invalid("Unknown field: " + ", ".join(sorted(map(str, unknown)))[:100])
    if missing:
        raise Invalid("Missing field: " + ", ".join(sorted(missing)))


def _ip(text):
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def hostname(value):
    """An address, but not an IP address."""
    name = address(value, "a mail domain")
    if _ip(name):
        raise Invalid("Enter a hostname, not an IP address.")
    return name


def address(value, use="a time source"):
    """Return a normalised IP address or hostname."""
    if not isinstance(value, str) or not 1 <= len(value) <= 253 or not value.isascii():
        raise Invalid("Enter a hostname or an IP address.")
    ip = None if "%" in value else _ip(value)
    if ip is not None:
        if ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_link_local:
            raise Invalid(f"{ip} cannot be used as {use}.")
        return str(ip)
    labels = value.split(".")
    if not all(_LABEL.fullmatch(x) for x in labels) or labels[-1].isdigit():
        raise Invalid("That is not a valid hostname or IP address.")
    if labels[-1].lower() == "localhost":
        raise Invalid(f"localhost cannot be used as {use}.")
    return value.lower()


def sources(value):
    if not isinstance(value, list) or len(value) > MAX_SOURCES:
        raise Invalid(f"There can be at most {MAX_SOURCES} sources.")
    out, seen = [], set()
    for item in value:
        exact_keys(item, ("type", "address") + FLAGS)
        if item["type"] not in ("server", "pool"):
            raise Invalid("Source type must be server or pool")
        for flag in FLAGS:
            if not isinstance(item[flag], bool):
                raise Invalid(f"{flag} must be true or false")
        addr = address(item["address"])
        if _ip(addr) and item["type"] == "pool":
            raise Invalid(f"{addr}: a pool needs a hostname, not an IP address.")
        if _ip(addr) and item["nts"]:
            raise Invalid(f"{addr}: NTS needs a hostname, so that the certificate can be checked.")
        if item["noselect"] and (item["prefer"] or item["trust"]):
            raise Invalid(f"{addr}: “Monitor only” cannot be combined with “Prefer” or “Trust”.")
        if addr in seen:
            raise Invalid(f"{addr} is listed twice.")
        seen.add(addr)
        out.append({"type": item["type"], "address": addr, **{f: item[f] for f in FLAGS}})
    if not any(s["enabled"] for s in out):
        raise Invalid("At least one internet source must stay enabled.")
    return out


def _number(value, limit, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid(f"{name} must be a number.")
    if not math.isfinite(value) or abs(value) > limit:
        raise Invalid(f"{name} must be between -{limit} and {limit} seconds.")
    return round(float(value), 9) + 0.0


def refclocks(value):
    exact_keys(value, ("gps_offset", "pps_offset"))
    return {"gps_offset": _number(value["gps_offset"], 1, "GPS offset"),
            "pps_offset": _number(value["pps_offset"], 0.1, "PPS offset")}


def allow(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_RANGES:
        raise Invalid(f"Enter between 1 and {MAX_RANGES} client networks.")
    out = []
    for item in value:
        if not isinstance(item, str) or len(item) > 18:
            raise Invalid("Enter client networks in the form 10.0.0.0/24.")
        try:
            net = ipaddress.IPv4Network(item, strict=False)
        except ValueError:
            raise Invalid("Enter client networks in the form 10.0.0.0/24.") from None
        if "/" in item and item.split("/")[0] != str(net.network_address):
            raise Invalid(f"{item} is an address within a network, not a network. Did you mean {net}?")
        if not any(net.subnet_of(p) for p in siteconf.PRIVATE):
            raise Invalid(f"{net} is not a private network.")
        if str(net) in out:
            raise Invalid(f"{net} is listed twice.")
        out.append(str(net))
    return out


def allow_warnings(ranges):
    admitted = ", ".join(map(str, FIREWALL_RANGES))
    return [f"{r} is allowed by chrony, but the firewall admits only {admitted}"
            for r in ranges if not any(ipaddress.ip_network(r).subnet_of(f) for f in FIREWALL_RANGES)]


def _match(regex, value, message):
    if not isinstance(value, str) or not regex.fullmatch(value):
        raise Invalid(message)
    return value


def package(value):
    return _match(_PACKAGE, value, "That is not a valid package name.")


def username(value):
    return _match(_USER, value, "User names use a-z, 0-9, _ and -, and must start with a letter.")


def clock_time(value):
    return _match(_CLOCK, value, "Enter the time in the form 03:30.")
