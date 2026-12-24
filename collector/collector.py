#!/usr/bin/env python3
"""ntpdash collector. Runs as the _chrony user (needs chronyd's unix socket for
`clients`/`serverstats`). Writes JSON snapshots to /run/ntpdash for the
unprivileged web process. Read-only: it never changes any configuration."""
import glob, json, os, signal, socket, subprocess, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from history import History  # noqa: E402
from names import Names  # noqa: E402
import ubx  # noqa: E402
from problems import Watch  # noqa: E402

OUT = os.environ.get("NTPDASH_RUN", "/run/ntpdash")
LOC_DECIMALS = int(os.environ.get("NTPDASH_LOC_DECIMALS", "2"))  # 2 ~ 1 km
GPSD = ("127.0.0.1", 2947)
GNSS = {0: "GPS", 1: "SBAS", 2: "Galileo", 3: "BeiDou", 4: "IMES", 5: "QZSS", 6: "GLONASS", 7: "NavIC"}

gps = {"tpv": {}, "sky": {}, "ts": 0, "connected": False, "antenna": None, "antenna_ts": 0}
ANTENNA_FRESH = 60  # s. A message is due every 10
lock = threading.Lock()
hostnames = Names()


def gpsd_reader():
    while True:
        try:
            s = socket.create_connection(GPSD, timeout=10)
            s.sendall(b'?WATCH={"enable":true,"json":true};\n')
            f = s.makefile("r")
            with lock:
                gps["connected"], gps["sky"] = True, {}
            s.settimeout(30)
            for line in f:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                with lock:
                    if m.get("class") == "TPV":
                        gps["tpv"] = m
                        gps["ts"] = time.time()
                    elif m.get("class") == "SKY" and "satellites" in m:
                        gps["sky"] = m
        except Exception:
            pass
        with lock:
            gps["connected"], gps["sky"] = False, {}  # do not show old satellites as current
        time.sleep(3)


def antenna_reader():
    """A second connection for the raw stream, which would corrupt the JSON lines of the first."""
    while True:
        try:
            with socket.create_connection(GPSD, timeout=10) as s:
                s.sendall(b'?WATCH={"enable":true,"raw":2};\n')
                s.settimeout(30)
                buf = b""
                while data := s.recv(4096):
                    found, buf = ubx.antenna(buf + data)
                    if found:
                        with lock:
                            gps["antenna"], gps["antenna_ts"] = found, time.monotonic()
        except OSError:
            pass
        time.sleep(3)


def chronyc(*args, names="-n"):
    """names: -n gives addresses, -N the names used in the configuration."""
    try:
        r = subprocess.run(["chronyc", names, "-c", *args], capture_output=True, text=True, timeout=5)
        return [l.split(",") for l in r.stdout.strip().splitlines()] if r.returncode == 0 else []
    except Exception:
        return []


def f(x, d=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def source_names(rows):
    """Map address to configured name. The two chronyc calls list sources in the same order; if a
    source came or went between them, show addresses until the next snapshot."""
    named = chronyc("sources", names="-N")
    if [r[:1] + r[3:4] for r in named] != [r[:1] + r[3:4] for r in rows]:
        return {}
    return {r[2]: n[2] for r, n in zip(rows, named)}


def chrony_state():
    out = {}
    t = chronyc("tracking")
    if t:
        v = t[0]
        out["tracking"] = {
            "refid": v[0], "ref_name": v[1], "stratum": int(v[2]), "ref_time": f(v[3]),
            "system_offset": f(v[4]), "last_offset": f(v[5]), "rms_offset": f(v[6]),
            "freq_ppm": f(v[7]), "resid_freq_ppm": f(v[8]), "skew_ppm": f(v[9]),
            "root_delay": f(v[10]), "root_dispersion": f(v[11]), "update_interval": f(v[12]),
            "leap": v[13],
        }
    stats = {r[0]: r for r in chronyc("sourcestats") if len(r) >= 8}
    src = []
    rows = chronyc("sources")
    names = source_names(rows)
    if t:
        out["tracking"]["ref_name"] = names.get(t[0][1], t[0][1])
    for r in rows:
        if len(r) < 10:
            continue
        s = stats.get(r[2], [])
        src.append({
            "mode": r[0], "state": r[1], "name": names.get(r[2], r[2]), "address": r[2], "stratum": int(r[3]), "poll": int(r[4]),
            "reach": int(r[5], 8) if r[5].isdigit() else 0, "last_rx": f(r[6]),
            "adj_offset": f(r[7]), "meas_offset": f(r[8]), "error": f(r[9]),
            "std_dev": f(s[7]) if len(s) > 7 else None,
        })
    out["sources"] = src
    ss = chronyc("serverstats")
    if ss:
        v = ss[0]
        out["server"] = {"ntp_rx": int(v[0]), "ntp_drop": int(v[1]), "cmd_rx": int(v[2]),
                         "log_drop": int(v[4]) if len(v) > 4 else 0}
    cl = []
    for r in chronyc("clients"):
        if len(r) >= 6 and r[0] not in ("127.0.0.1", "::1"):
            cl.append({"addr": r[0], "ntp": int(r[1]), "ntp_drop": int(r[2]), "interval": int(r[3]) if r[3] != "127" else None,
                       "last": int(r[5]) if r[5].lstrip("-").isdigit() else None})
    cl = [c for c in cl if c["ntp"] > 0]
    cl.sort(key=lambda c: (c["last"] is None, c["last"] or 0))
    out["clients"] = {"total": len(cl), "active_1h": sum(1 for c in cl if c["last"] is not None and c["last"] <= 3600),
                      "list": cl[:50]}
    for x in out["clients"]["list"]:
        x["name"] = hostnames.get(x["addr"])
    return out


def gps_state():
    with lock:
        tpv, sky, ts, conn = dict(gps["tpv"]), dict(gps["sky"]), gps["ts"], gps["connected"]
        antenna = gps["antenna"] if time.monotonic() - gps["antenna_ts"] < ANTENNA_FRESH else None
    sats = []
    for s in sky.get("satellites", []):
        sats.append({"prn": s.get("PRN"), "gnss": GNSS.get(s.get("gnssid"), "?"), "az": s.get("az"),
                     "el": s.get("el"), "snr": s.get("ss"), "used": bool(s.get("used"))})
    pos = None
    if "lat" in tpv and "lon" in tpv:
        pos = {"lat": round(tpv["lat"], LOC_DECIMALS), "lon": round(tpv["lon"], LOC_DECIMALS),
               "alt": round(tpv.get("altMSL", tpv.get("alt", 0)) or 0)}
    return {
        "connected": conn, "age": round(time.time() - ts, 1) if ts else None,
        "mode": tpv.get("mode", 0) if conn else 0, "time": tpv.get("time"), "pos": pos,
        "hdop": sky.get("hdop"), "pdop": sky.get("pdop"), "vdop": sky.get("vdop"),
        "sats_seen": len(sats), "sats_used": sum(1 for s in sats if s["used"]), "sats": sats,
        "antenna": antenna,
    }


def read(path, default=None):
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return default


def update_summary():
    """Counts only, written by ntpdash-check. The package list is for the admin page."""
    try:
        return json.loads(read("/run/ntpdash-public/summary.json", "") or "{}")
    except ValueError:
        return {}


def pps_state():
    """Kernel record of the last PPS edge: 'seconds.nanoseconds#sequence'."""
    raw = read("/sys/class/pps/pps0/assert")
    if not raw or "#" not in raw:
        return {"present": False}
    ts, seq = raw.split("#", 1)
    ns = int(ts.split(".")[1])
    return {"present": True, "sequence": int(seq), "age": round(time.time() - float(ts), 1),
            "edge_offset": (ns if ns < 500_000_000 else ns - 1_000_000_000) / 1e9}


cpu_last = None  # (busy, total) from the last reading of /proc/stat


def cpu_percent(stat):
    """Processor use over all cores since the last call. None the first time."""
    global cpu_last
    v = [int(x) for x in stat.partition("\n")[0].split()[1:9]]
    if len(v) < 5:
        return None
    now, last = (sum(v) - v[3] - v[4], sum(v)), cpu_last  # columns 3 and 4 are idle, and waiting for the disk
    cpu_last = now
    if last is None or now[1] <= last[1]:
        return None
    return round(min(100, max(0, 100 * (now[0] - last[0]) / (now[1] - last[1]))), 1)


def low_voltage():
    """True if the Pi's own monitor has just seen too low a supply voltage, None if there is no monitor."""
    for path in glob.glob("/sys/class/hwmon/hwmon*/in0_lcrit_alarm"):
        return read(path) == "1"
    return None


def system_state():
    mem = {}
    for l in read("/proc/meminfo", "").splitlines():
        k, _, v = l.partition(":")
        mem[k] = int(v.split()[0]) if v.split() else 0
    temp = read("/sys/class/thermal/thermal_zone0/temp")
    osr = dict(l.split("=", 1) for l in read("/etc/os-release", "").splitlines() if "=" in l)
    pkgs = read("/var/run/reboot-required.pkgs", "")
    disk = os.statvfs("/")
    upd = update_summary()
    return {
        "hostname": socket.gethostname(), "os": osr.get("PRETTY_NAME", "").strip('"'),
        "kernel": os.uname().release, "arch": os.uname().machine,
        "model": (read("/proc/device-tree/model", "") or "").strip("\x00"),
        "uptime": f((read("/proc/uptime", "0") or "0").split()[0], 0),
        "load": os.getloadavg(), "temp_c": round(int(temp) / 1000, 1) if temp else None,
        "mem_total_mb": mem.get("MemTotal", 0) // 1024, "mem_avail_mb": mem.get("MemAvailable", 0) // 1024,
        "cpu_pct": cpu_percent(read("/proc/stat", "") or ""), "cpus": os.cpu_count(), "low_voltage": low_voltage(),
        "disk_free": disk.f_bavail * disk.f_frsize, "disk_total": disk.f_blocks * disk.f_frsize,
        "disk_free_pct": round(100 * disk.f_bavail / disk.f_blocks, 1),
        "reboot_required": os.path.exists("/var/run/reboot-required") or bool(upd.get("reboot")),
        "reboot_pkgs": [p for p in pkgs.splitlines() if p],
        "updates": upd.get("updates"), "security_updates": upd.get("security"),
    }


def write(name, obj):
    tmp = os.path.join(OUT, "." + name + ".tmp")
    with open(tmp, "w") as fh:
        json.dump(obj, fh)
    os.replace(tmp, os.path.join(OUT, name))


def history_point(st, have_sky, cpu=()):
    """cpu: the readings since the last point. Satellite counts are null, not zero, until gpsd has described the sky."""
    tr, g = st["chrony"].get("tracking", {}), st["gps"]
    known = have_sky and g["connected"]
    sy = st.get("system", {})
    total = sy.get("mem_total_mb")
    return {"t": round(st["now"]), "off": tr.get("system_offset"), "freq": tr.get("freq_ppm"),
            "used": g["sats_used"] if known else None, "seen": g["sats_seen"] if known else None,
            "clients": st["chrony"].get("clients", {}).get("active_1h", 0),
            "temp": sy.get("temp_c"), "cpu": round(sum(cpu) / len(cpu), 1) if cpu else None,
            "mem": round(100 * (1 - sy["mem_avail_mb"] / total), 1) if total else None}


def synchronised(st):
    tr = st["chrony"].get("tracking", {})
    return 0 < tr.get("stratum", 0) < 16 and tr.get("leap") != "Not synchronised"


def main():
    os.makedirs(OUT, exist_ok=True)
    threading.Thread(target=gpsd_reader, daemon=True).start()
    threading.Thread(target=antenna_reader, daemon=True).start()
    hostnames.start()
    folder = os.environ.get("STATE_DIRECTORY")
    hist = History(os.path.join(folder, "history.json.gz") if folder else None)
    hist.saved = time.monotonic()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    clock_good = False  # the Pi has no clock battery: record nothing until the time has been set
    last_hist, cpu = 0, []
    watch = Watch()
    try:
        while True:
            t0 = time.time()
            st = {"now": t0, "chrony": chrony_state(), "gps": gps_state(), "pps": pps_state(), "system": system_state()}
            st["problems"], st["clear"] = watch.update(st, time.monotonic())
            write("state.json", st)
            if st["system"]["cpu_pct"] is not None:
                cpu = [*cpu, st["system"]["cpu_pct"]][-5:]
            clock_good = clock_good or synchronised(st)
            if clock_good and t0 - last_hist >= 10:
                last_hist = t0
                with lock:
                    have_sky = bool(gps["sky"])
                hist.add(history_point(st, have_sky, cpu))
                cpu = []
                write("history.json", hist.recent)
                write("history-day.json", hist.series("day"))
                write("history-week.json", hist.series("week"))
                hist.save_if_due(time.monotonic())
            time.sleep(max(0.2, 2 - (time.time() - t0)))
    finally:
        hist.save(time.monotonic())

if __name__ == "__main__":
    main()
