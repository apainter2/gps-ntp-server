"""Host names for client addresses, by reverse lookup.

A lookup can take seconds when no one answers, so they run in their own thread: the collector asks
for a name and gets what is known now. Answers, including "no name", are kept for an hour."""
import queue, re, socket, threading, time

KEEP = 3600
LIMIT = 256
VALID = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,251}[A-Za-z0-9_])?")


def lookup(addr):
    """The name for an address, or None. The name comes from the network, so only plain ones are kept."""
    try:
        name = socket.getnameinfo((addr, 0), socket.NI_NAMEREQD)[0]
    except (OSError, UnicodeError):
        return None
    return name if VALID.fullmatch(name) else None


class Names:
    def __init__(self, resolve=lookup, clock=time.monotonic):
        self.resolve, self.clock = resolve, clock
        self.cache = {}  # address -> (name or None, time looked up)
        self.wanted = set()
        self.queue = queue.Queue()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def get(self, addr):
        name, when = self.cache.get(addr, (None, None))
        if (when is None or self.clock() - when >= KEEP) and addr not in self.wanted:
            self.wanted.add(addr)
            self.queue.put(addr)
        return name

    def resolve_next(self):
        addr = self.queue.get()
        self.cache.pop(addr, None)
        self.cache[addr] = (self.resolve(addr), self.clock())
        while len(self.cache) > LIMIT:
            self.cache.pop(next(iter(self.cache)))  # the oldest answer
        self.wanted.discard(addr)

    def _run(self):
        while True:
            self.resolve_next()
