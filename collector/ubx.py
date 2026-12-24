"""Reads the antenna state from u-blox MON-HW messages. gpsd passes them through in its raw stream
but leaves them out of its JSON. The receiver sends one every 10 s (deploy/gps-stationary.sh)."""
import struct

MON_HW = b"\xb5\x62\x0a\x09"
LENGTH = 60
STATUS = {0: "starting", 1: "unknown", 2: "ok", 3: "short", 4: "open"}


def checksum(data):
    a = b = 0
    for byte in data:
        a = (a + byte) & 0xFF
        b = (b + a) & 0xFF
    return bytes((a, b))


def antenna(buf):
    """Return (antenna or None, bytes to keep). The antenna is from the last whole message in buf."""
    found, start = None, 0
    while True:
        i = buf.find(MON_HW, start)
        if i < 0:
            return found, buf[max(start, len(buf) - len(MON_HW) + 1):]
        end = i + 6 + LENGTH + 2
        if len(buf) < i + 6:
            return found, buf[i:]
        if struct.unpack_from("<H", buf, i + 4)[0] != LENGTH:
            start = i + 2
            continue
        if len(buf) < end:
            return found, buf[i:]
        if checksum(buf[i + 2:end - 2]) == buf[end - 2:end]:
            payload = buf[i + 6:end - 2]
            found = {"status": STATUS.get(payload[20], "unknown"), "power": {0: False, 1: True}.get(payload[21])}
            start = end
        else:
            start = i + 2
