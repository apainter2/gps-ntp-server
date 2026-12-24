"""Chart history: three hours in 10 s steps, a day in 2 minute steps and a week in 15 minute steps.

The longer ranges average the 10 s points. Everything is held in memory and saved to the SD card
every 15 minutes and when the collector stops, so a power cut loses at most 15 minutes."""
import gzip, json, os

RECENT_SPAN = 3 * 3600
LONG = {"day": (120, 24 * 3600), "week": (900, 7 * 24 * 3600)}  # step, span
SAVE_EVERY = 900
MEAN = ("off", "freq", "used", "seen", "temp", "cpu", "mem")
EXTREMES = ("off", "cpu")


def summarise(start, step, points):
    """One point for a bucket. Averages alone would hide spikes, so keep some extremes."""
    out = {"t": start + step // 2}
    for k in MEAN:
        v = [p[k] for p in points if p.get(k) is not None]
        out[k] = sum(v) / len(v) if v else None
    for k in EXTREMES:
        v = [p[k] for p in points if p.get(k) is not None]
        out[k + "_min"], out[k + "_max"] = (min(v), max(v)) if v else (None, None)
    out["clients"] = max((p.get("clients") or 0 for p in points), default=0)
    return out


def trim(points, now, span):
    """Drop points that are too old, or newer than now if the clock was put back."""
    while points and points[-1]["t"] >= now:
        points.pop()
    keep = next((i for i, p in enumerate(points) if p["t"] >= now - span), len(points))
    del points[:keep]


class History:
    def __init__(self, path=None):
        self.path, self.saved = path, 0
        self.recent = []
        self.long = {name: [] for name in LONG}
        self.open = {name: [] for name in LONG}  # 10 s points of the bucket not yet finished
        if path:
            self._load()

    def _load(self):
        try:
            with gzip.open(self.path, "rt") as fh:
                d = json.load(fh)
            recent = list(d["recent"])
            long = {n: list(d["long"][n]) for n in LONG}
            opened = {n: list(d["open"][n]) for n in LONG}
        except FileNotFoundError:
            return
        except (OSError, EOFError, ValueError, KeyError, TypeError) as e:
            print(f"history not loaded: {type(e).__name__}", flush=True)
            return
        self.recent, self.long, self.open = recent, long, opened

    def add(self, point):
        now = point["t"]
        trim(self.recent, now, RECENT_SPAN)
        self.recent.append(point)
        for name, (step, span) in LONG.items():
            bucket = self.open[name]
            if bucket and bucket[0]["t"] // step != now // step:
                start = bucket[0]["t"] // step * step
                trim(self.long[name], start + step // 2, span)
                self.long[name].append(summarise(start, step, bucket))
                bucket.clear()
            bucket.append(point)

    def series(self, name):
        """The finished points of a longer range, plus the bucket still being filled."""
        step, span = LONG[name]
        bucket = self.open[name]
        out = list(self.long[name])
        if bucket:
            out.append(summarise(bucket[0]["t"] // step * step, step, bucket))
            now = bucket[-1]["t"]
            out = [p for p in out if p["t"] >= now - span]
        return out

    def save(self, now):
        if not self.path:
            return
        self.saved = now
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "wb") as raw:
                with gzip.GzipFile(fileobj=raw, mode="wb") as fh:
                    fh.write(json.dumps({"recent": self.recent, "long": self.long, "open": self.open}).encode())
                raw.flush()
                os.fsync(raw.fileno())  # or a power cut could leave an empty file
            os.replace(tmp, self.path)
        except OSError as e:
            print(f"history not saved: {e.strerror}", flush=True)

    def save_if_due(self, mono):
        if mono - self.saved >= SAVE_EVERY:
            self.save(mono)
