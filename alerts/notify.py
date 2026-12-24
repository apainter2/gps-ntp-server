#!/usr/bin/env python3
"""Sends faults and recoveries by Telegram or email. Runs as its own unprivileged user.

  notify.py CHANNEL              watch state.json and send changes (ntpdash-alert@CHANNEL)
  notify.py --once CHANNEL       send a test message (ntpdash-alert-once@CHANNEL)
  notify.py --once CHANNEL-pending   the same with settings that are not saved yet. For Telegram,
                                 first find the chat that sent the setup code

CHANNEL is telegram or email. Each runs as a separate process, so a problem with one never delays
the other. systemd passes the settings, with their secrets, as a credential. Secrets must never be
printed: errors are reduced to fixed text, because the token is part of every Telegram address and
mail servers can repeat what they were sent."""
import hashlib
import json
import os
import smtplib
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

API = os.environ.get("NTPDASH_TELEGRAM", "https://api.telegram.org")
STATE = os.environ.get("NTPDASH_STATE", "/run/ntpdash/state.json")
OUT = os.environ.get("STATE_DIRECTORY", "/nonexistent")
RETRY_FOR, RETRY_GAP, LISTEN_WAIT = 12, 1, 5  # seconds. About one connection in 20 to Telegram was reset on 2026-12-22
EVERY, STALE, FIRST_WAIT, LAST_WAIT, LOGIN_WAIT = 10, 180, 30, 600, 3600
STOPPED = {"id": "monitor", "since": None,
           "text": "The dashboard has stopped collecting data, so other faults will go unnoticed."}
CONNECTED = "Alerts are now connected. You will get a message when a fault starts and when it is over."
TEST = "This is a test. Alerts are working."


class SendError(Exception):
    def __init__(self, message, wait=0):
        super().__init__(message)
        self.wait = wait


# ---- Telegram ----
def call(token, method, args, timeout=10):
    req = urllib.request.Request(f"{API}/bot{token}/{method}", json.dumps(args).encode(),
                                 {"Content-Type": "application/json"})
    started = time.monotonic()
    try:
        while True:
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read(2_000_000))["result"]
            except urllib.error.HTTPError:
                raise
            except urllib.error.URLError:  # not connected, so nothing was sent and trying again cannot repeat a message
                if time.monotonic() - started > RETRY_FOR:
                    raise
                time.sleep(RETRY_GAP)
    except urllib.error.HTTPError as e:
        wait = 0
        if e.code == 429:
            try:
                wait = min(3600, int(json.loads(e.read(10000))["parameters"]["retry_after"]))
            except (ValueError, KeyError, TypeError, OSError):
                pass
        raise SendError({401: "Telegram does not recognise the bot token.", 404: "Telegram does not recognise the bot token.",
                         403: "The bot is not allowed to message you. Open the bot in Telegram and press Start.",
                         409: "The bot is already used by another program.",
                         429: "Telegram asked this server to wait before sending more."}
                        .get(e.code, f"Telegram refused the request (error {e.code})."), wait) from None
    except (OSError, ValueError, KeyError, TypeError):
        raise SendError("Telegram could not be reached.") from None


def telegram(cred, subject, body):
    call(cred["token"], "sendMessage", {"chat_id": cred["chat"], "text": f"{subject}\n{body}", "disable_web_page_preview": True})


def find_chat(cred, get=call):
    """The setup code proves that the chat belongs to the admin, because anyone can message a bot."""
    bot = get(cred["token"], "getMe", {})["username"]
    for u in reversed(get(cred["token"], "getUpdates", {"offset": -100, "timeout": 0, "allowed_updates": ["message"]})):
        m = u.get("message") or {}
        chat = m.get("chat") or {}
        if chat.get("type") == "private" and (m.get("text") or "").split()[-1:] == [cred["code"]]:
            name = " ".join(filter(None, (chat.get("first_name"), chat.get("last_name")))) or chat.get("username") or "you"
            return {"bot": bot, "chat": chat["id"], "to": name[:64]}
    raise SendError(f"The code has not reached @{bot} yet. Send it to the bot in Telegram, then try again.")


# ---- questions from Telegram ----
OLD = 120  # seconds. Messages sent while this service was down are not answered later


def short(s):
    if s is None:
        return "unknown"
    a = abs(s)
    return f"{s * 1e9:.0f} ns" if a < 1e-6 else f"{s * 1e6:.1f} µs" if a < 1e-3 else f"{s * 1e3:.1f} ms" if a < 1 else f"{s:.1f} s"


def duration(s):
    m = int(s // 60)
    return f"{m // 1440} d {m % 1440 // 60} h" if m >= 1440 else f"{m // 60} h {m % 60} min"


def synced(s):
    t = s["chrony"].get("tracking")
    return bool(t) and 0 < t["stratum"] < 16 and t["leap"] != "Not synchronised"


def internet(s):
    return [x for x in s["chrony"].get("sources", []) if x["mode"] != "#"]


def clock_line(s):
    t = s["chrony"].get("tracking")
    return f"Clock: following {t['ref_name']}, stratum {t['stratum']}, offset {short(t['system_offset'])}" if synced(s) else "Clock: not synchronised"


def gps_line(s):
    g = s["gps"]
    return f"GPS: {['no fix', 'no fix', '2D fix', '3D fix'][g['mode']]}, {g['sats_used']} of {g['sats_seen']} satellites in use"


def update_lines(s):
    y = s["system"]
    n, security = y.get("updates"), y.get("security_updates")
    first = "The server has not checked for updates yet." if n is None else "Everything is up to date." if not n else \
        f"Updates available: {n}" + (f", including {security} for security" if security else "")
    return [first] + (["A reboot is needed."] if y.get("reboot_required") else [])


def show_status(s):
    y = s["system"]
    return [f"⚠️ {p['text']} Since {clock(p['since'])}." for p in s.get("problems", [])] or ["✅ No faults."], [
        clock_line(s), gps_line(s),
        f"Internet sources: {sum(x['state'] in '*+-' for x in internet(s))} of {len(internet(s))} usable",
        f"Clients in the last hour: {s['chrony'].get('clients', {}).get('active_1h', 0)}",
        f"Processor: {y['temp_c']} °C", *(update_lines(s) if y.get("updates") or y.get("reboot_required") else [])]


def show_clock(s):
    t, p = s["chrony"].get("tracking"), s["pps"]
    pulse = f"PPS signal: {'present' if p['present'] and p['age'] < 5 else 'missing'}"
    return [clock_line(s)], [pulse] + ([f"Average offset: {short(t['rms_offset'])}", f"Frequency error: {t['freq_ppm']:.3f} ppm",
                                        f"Largest likely error: {short(t['root_delay'] / 2 + t['root_dispersion'])}"] if t else [])


def show_gps(s):
    g, kinds = s["gps"], {}
    for x in g.get("sats", []):
        used, seen = kinds.get(x["gnss"], (0, 0))
        kinds[x["gnss"]] = used + x["used"], seen + 1
    best = sorted((x["snr"] for x in g.get("sats", []) if x["used"] and x["snr"]), reverse=True)
    return [gps_line(s)], [f"{k}: {used} of {seen}" for k, (used, seen) in sorted(kinds.items())] + \
        ([f"Signal of those in use: {best[-1]:.0f} to {best[0]:.0f} dB-Hz"] if best else []) + \
        ([f"Accuracy (HDOP): {g['hdop']}, lower is better"] if g.get("hdop") else [])


def show_sources(s):
    words = {"*": "in use", "+": "in use, combined", "-": "standby", "x": "disagrees", "~": "too variable", "?": "no reply"}
    rows = sorted(s["chrony"].get("sources", []), key=lambda x: (x["state"] != "*", x["mode"] != "#", x["name"]))
    return [f"{x['name']}: {words.get(x['state'], 'unknown')}" + (f", {short(x.get('adj_offset'))}" if x["state"] != "?" else "") for x in rows] or ["The time service is not running."], []


def show_clients(s):
    c, r = s["chrony"].get("clients", {}), s["chrony"].get("server", {})
    return [f"In the last hour: {c.get('active_1h', 0)}", f"Since the time service started: {c.get('total', 0)}"], \
        [f"Requests: {r.get('ntp_rx', 0):,}, {r.get('ntp_drop', 0):,} dropped"]


def show_system(s):
    y = s["system"]
    return [f"Processor: {y['temp_c']} °C", f"Load: {y['load'][0]:.2f} (this server has 4 cores)",
            f"Memory free: {y['mem_avail_mb']} of {y['mem_total_mb']} MB", f"SD card free: {y['disk_free_pct']:.0f}%",
            f"Running for {duration(y['uptime'])}"], []


# Read-only. Anything that changes the server belongs on the admin page, which asks for a password.
SHOW = {"status": ("Faults and a summary", show_status), "clock": ("Clock accuracy and PPS", show_clock),
        "gps": ("Fix, satellites and signal", show_gps), "sources": ("Every time source", show_sources),
        "clients": ("How many devices use this server", show_clients), "system": ("Temperature, memory, SD card", show_system),
        "updates": ("Pending updates and reboot", lambda s: (update_lines(s), []))}
MENU = {**{k: v[0] for k, v in SHOW.items()}, "mute": "Pause alerts here, for example /mute 2 for 2 hours",
        "unmute": "Start alerts again", "help": "This list"}
MUTE_HOURS, MAX_MUTE = 1, 72


def commands():
    return "\n".join(f"/{k}: {v}" for k, v in MENU.items())


def welcome():
    """Sent when the chat is connected, and in answer to /start."""
    return ("👋 Welcome. This bot watches your GPS time server.\n\n"
            "You will get a message here when a fault starts, and another when it is over. "
            "Short glitches are ignored.\n\n"
            f"You can also ask at any time:\n{commands()}\n\n"
            "The bot answers only this chat and cannot change the server. "
            "If the server loses power or its network connection, it cannot send a message.")


def answer(name, s, now):
    """Like the alerts, answers leave out this server's address, its clients' addresses and the location."""
    if not s or now - s["now"] > 60:
        return "⚠️ " + STOPPED["text"] + (f" The last data is from {clock(s['now'])}." if s else "")
    top, rest = SHOW[name][1](s)
    return "\n".join(top + rest)


def muted_until():
    until = (read(f"{OUT}/mute.json") or {}).get("until", 0)
    return until if until > time.time() else 0


def mute(words):
    try:
        hours = float(words[0]) if words else MUTE_HOURS
    except ValueError:
        hours = 0
    if not 0 < hours <= MAX_MUTE:  # also refuses nan
        return f"Give a number of hours up to {MAX_MUTE}, for example /mute 2."
    until = time.time() + hours * 3600
    write("mute.json", {"until": until})
    return f"Telegram alerts are paused until {clock(until)}. Any fault that is still there will be sent then. Email alerts are not affected. Send /unmute to start again."


def unmute(words):
    write("mute.json", {"until": 0})
    return "Telegram alerts are on."


class Listener:
    """Answers questions, only from the connected chat. It can read the status and pause its own alerts, nothing else."""
    def __init__(self, cred, get=call, now=time.time):
        self.cred, self.get, self.now, self.offset = cred, get, now, None

    def poll(self, wait=50):
        args = {"timeout": wait, "allowed_updates": ["message"], **({"offset": self.offset} if self.offset else {})}
        for u in self.get(self.cred["token"], "getUpdates", args, timeout=wait + 10):
            self.offset = u["update_id"] + 1  # before answering, so a bad message is never read twice
            m = u.get("message") or {}
            if (m.get("chat") or {}).get("id") != self.cred["chat"] or self.now() - m.get("date", 0) > OLD:
                continue
            words = (m.get("text") or "").split() or [""]
            name = words[0].split("@")[0].lower().removeprefix("/")
            if name in SHOW:
                text = answer(name, read(STATE), self.now())
                if name == "status" and muted_until():
                    text += f"\nAlerts are paused here until {clock(muted_until())}."
            elif name in ("mute", "unmute"):
                text = (mute if name == "mute" else unmute)(words[1:])
            elif name == "start":
                name, text = "welcome", welcome()
            else:
                name, text = "help", commands()
            telegram(self.cred, f"NTP server: {name}", text)
            print(f"answered /{name}", flush=True)

    def run(self):
        wait, named = LISTEN_WAIT, False
        while True:
            try:
                if not named:  # shows the commands in Telegram's menu
                    self.get(self.cred["token"], "setMyCommands", {"commands": [{"command": k, "description": v} for k, v in MENU.items()]})
                    named = True
                self.poll()
                wait = LISTEN_WAIT
            except Exception as e:  # must never stop, and never print details that could hold the token
                print("not listening, will retry: " + (str(e) if isinstance(e, SendError) else type(e).__name__), file=sys.stderr, flush=True)
                time.sleep(max(wait, getattr(e, "wait", 0)))
                wait = min(LAST_WAIT, wait * 2)


# ---- email ----
def login(s, user, password):
    """One method only. smtplib's login() tries every method in turn, and when a server hangs up after
    the first refusal, as Gmail does, it reports a lost connection instead of a wrong password."""
    s.ehlo_or_helo_if_needed()
    offered = s.esmtp_features.get("auth", "").upper().split()
    s.user, s.password = user, password
    for method, answer in (("PLAIN", s.auth_plain), ("LOGIN", s.auth_login)):
        if method in offered:
            s.auth(method, answer)
            return
    s.login(user, password)


def email(cred, subject, body):
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, cred["from"], ", ".join(cred["to"])
    m["Date"], m["Message-ID"] = formatdate(localtime=True), make_msgid(domain=cred["from"].split("@")[1])
    m["Auto-Submitted"] = "auto-generated"
    m.set_content(body, cte="quoted-printable")  # works with servers that accept only ASCII
    where, sent = (cred["host"], cred["port"]), False
    try:
        tls = ssl.create_default_context()
        s = smtplib.SMTP_SSL(*where, timeout=15, context=tls) if cred["security"] == "tls" else smtplib.SMTP(*where, timeout=15)
        try:
            if cred["security"] == "starttls":
                s.starttls(context=tls)  # raises if the server does not offer it, so the login is never sent in the clear
            if cred["username"]:
                login(s, cred["username"], cred["password"])
            refused = s.send_message(m)
            sent = True
        finally:
            try:
                s.quit()
            except (smtplib.SMTPException, OSError):
                pass
        if refused:
            raise SendError("The mail server refused some of the recipients.")
    except SendError:
        raise
    except ssl.SSLCertVerificationError:
        raise SendError("The mail server's certificate is not trusted, or is for another name.") from None
    except ssl.SSLError:
        raise SendError("The secure connection failed. Check that the port and the security setting match.") from None
    except smtplib.SMTPAuthenticationError:
        raise SendError("The mail server refused the user name or password. Some providers need an app password.", LOGIN_WAIT) from None
    except smtplib.SMTPNotSupportedError:
        raise SendError("The mail server does not support that security or login setting.", LOGIN_WAIT) from None
    except smtplib.SMTPRecipientsRefused:
        raise SendError("The mail server refused the recipient.") from None
    except smtplib.SMTPSenderRefused:
        raise SendError("The mail server refused the “From” address, or needs a login.") from None
    except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError):
        raise SendError("The mail server closed the connection. Check that the port and the security setting match.") from None
    except smtplib.SMTPException:
        raise SendError("The mail server refused the message.") from None
    except (OSError, UnicodeError):
        if not sent:
            raise SendError("The mail server could not be reached. Check its name and port.") from None


SEND = {"telegram": telegram, "email": email}


# ---- files ----
def read(path, default=None):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write(name, obj):
    path = f"{OUT}/{name}"
    with open(path + ".tmp", "w") as fh:
        json.dump(obj, fh)
    os.replace(path + ".tmp", path)


# ---- watching ----
def clock(t):
    return time.strftime("%H:%M on %-d %B", time.localtime(t))


def compose(new, over):
    """Never add this server's address or location: the provider can read these messages."""
    lines = [f"⚠️ {p['text']}" + (f" Since {clock(p['since'])}." if p.get("since") else "") for p in new]
    lines += [f"✅ Over: {p['text']}" for p in over]
    return "NTP server: " + ("fault" if new else "fault over"), "\n".join(lines)


class Notifier:
    def __init__(self, cred, sender, now=time.time):
        self.cred, self.send, self.now = cred, sender, now
        self.key = hashlib.sha256(json.dumps([cred.get(k) for k in ("token", "chat", "host", "from", "to")]).encode()).hexdigest()[:16]
        saved = read(f"{OUT}/sent.json", {})
        self.sent = saved.get("sent", {}) if saved.get("key") == self.key else {}
        self.stamp, self.fresh, self.retry, self.wait = None, None, 0, FIRST_WAIT

    def step(self, state, mono):
        stamp = state and state.get("now")
        if self.fresh is None or (stamp and stamp != self.stamp):
            self.stamp, self.fresh = stamp, mono
        if mono - self.fresh > STALE:
            now, clear = {"monitor": STOPPED}, []  # what the old snapshot says no longer counts
        elif stamp:
            now = {p["id"]: p for p in state.get("problems", [])}
            clear = state.get("clear", []) + ["monitor"]
        else:
            return
        new = [p for i, p in now.items() if i not in self.sent]
        over = [p for i, p in self.sent.items() if i in clear and i not in now]
        if not (new or over) or mono < self.retry or muted_until():
            return
        try:
            self.send(self.cred, *compose(new, over))
        except SendError as e:
            self.retry, self.wait = mono + max(self.wait, e.wait), min(LAST_WAIT, self.wait * 2)
            print(f"not sent, will retry: {e}", file=sys.stderr, flush=True)
            self.status(error=str(e))
            return
        self.retry, self.wait = 0, FIRST_WAIT
        for p in new:
            self.sent[p["id"]] = p
        for p in over:
            del self.sent[p["id"]]
        write("sent.json", {"key": self.key, "sent": self.sent})
        self.status()
        print("sent: " + ", ".join([p["id"] for p in new] + [p["id"] + " over" for p in over]), flush=True)

    def status(self, error=None):
        write("status.json", {"time": int(self.now()), "error": error})


def once(name, cred):
    channel, _, pending = name.partition("-")
    try:
        out = find_chat(cred) if name == "telegram-pending" else {}
        text = TEST if not pending else welcome() if channel == "telegram" else CONNECTED
        SEND[channel]({**cred, **out}, "NTP server: " + ("alerts connected" if pending else "test"), text)
        return {"ok": True, **out}
    except SendError as e:
        return {"ok": False, "message": str(e)}


def main():
    cred, name = read(os.environ["CREDENTIALS_DIRECTORY"] + "/channel"), sys.argv[-1]
    if "--once" in sys.argv:
        write("result.json", {"name": name, "time": time.time(), **once(name, cred)})
        return
    if name == "telegram":  # in its own thread, so that waiting for questions never delays an alert
        threading.Thread(target=Listener(cred).run, daemon=True).start()
    n = Notifier(cred, SEND[name])
    while True:
        n.step(read(STATE), time.monotonic())
        time.sleep(EVERY)


if __name__ == "__main__":
    main()
