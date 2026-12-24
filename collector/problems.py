"""Decides what counts as a fault. The dashboard banner and the alert messages both use the result,
so they always agree. A fault must last for its hold time before it is reported, and must be gone
for CLEAR seconds before it counts as over."""
CLEAR = 120
HOLD = {"clock": 120, "gps": 300, "pulse": 120, "pps": 600, "disagree": 900, "internet": 900, "heat": 60, "disk": 60}
HOT, COOL = 75, 70          # °C. The Pi 3B+ slows down a little at 60 and a lot at 80
FULL, ROOMY = 10, 12        # % of the disk free
USABLE = "*+-"


def check(state, active=()):
    """Return {id: text if faulty, "" if fine, None if it cannot be judged}."""
    c, gps, pps, sy = state["chrony"], state["gps"], state["pps"], state["system"]
    t, sources = c.get("tracking"), c.get("sources") or []
    net = [s for s in sources if s["mode"] != "#"]
    out = dict.fromkeys(HOLD, "")

    if not t:
        out["clock"] = "The time service is not running."
    elif not 0 < t["stratum"] < 16 or t["leap"] == "Not synchronised":
        out["clock"] = "The clock is not synchronised, so other devices may ignore this server."

    if not gps["connected"]:
        out["gps"] = "The GPS service is not running."
    elif gps["age"] is None or gps["age"] > 30:
        out["gps"] = "The GPS receiver is not sending data."
    elif gps["mode"] < 2:
        out["gps"] = "The GPS receiver has no position fix. Check the antenna."

    if not pps["present"] or pps["age"] > 5:
        out["pulse"] = "There is no PPS signal from the GPS receiver."

    if not sources:
        out["pps"] = out["disagree"] = out["internet"] = None  # chrony is not answering
    else:
        if out["gps"] or out["pulse"]:
            out["pps"] = None  # that fault is already reported
        elif not any(s["name"] == "PPS" and s["state"] == "*" for s in sources):
            out["pps"] = "PPS is working, but the clock is not following it."
        bad = sorted({s["name"] for s in sources if s["state"] == "x"})
        if bad:
            out["disagree"] = "The time from " + ", ".join(bad) + " disagrees with the other sources."
        if net and not any(s["state"] in USABLE for s in net):
            out["internet"] = "None of the internet time sources can be used, so nothing is checking the GPS time."

    temp, free = sy.get("temp_c"), sy.get("disk_free_pct")
    out["heat"] = None if temp is None else \
        f"The processor is too hot: {temp:.0f} °C." if temp >= (COOL if "heat" in active else HOT) else ""
    out["disk"] = None if free is None else \
        f"The SD card is nearly full: {free:.0f}% is free." if free < (ROOMY if "disk" in active else FULL) else ""
    return out


class Watch:
    def __init__(self):
        self.active = {}      # id -> {"id", "text", "since"}
        self.changed = {}     # id -> (faulty?, monotonic time it became so)

    def update(self, state, mono):
        """Return the current faults, and the ids that are known to be fine."""
        clear = []
        for name, text in check(state, self.active).items():
            if text is None:
                self.changed.pop(name, None)
                continue
            bad = bool(text)
            if self.changed.get(name, (None,))[0] != bad:
                self.changed[name] = (bad, mono)
            lasted = mono - self.changed[name][1]
            if bad and name in self.active:
                self.active[name]["text"] = text
            elif bad and lasted >= HOLD[name]:
                self.active[name] = {"id": name, "text": text, "since": round(state["now"] - lasted)}
            elif not bad and lasted >= CLEAR:
                self.active.pop(name, None)
                clear.append(name)
        return list(self.active.values()), clear
