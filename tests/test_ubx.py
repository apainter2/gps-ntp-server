import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))
import ubx  # noqa: E402


def message(status=2, power=1, length=60):
    payload = bytearray(length)
    payload[20], payload[21] = status, power
    body = ubx.MON_HW[2:] + struct.pack("<H", length) + bytes(payload)
    return ubx.MON_HW[:2] + body + ubx.checksum(body)


class Antenna(unittest.TestCase):
    def test_found_among_other_data(self):
        found, _ = ubx.antenna(b"$GPGGA,1\r\n" + message() + b"$GPRMC\r\n")
        self.assertEqual(found, {"status": "ok", "power": True})

    def test_short_circuit(self):
        self.assertEqual(ubx.antenna(message(status=3, power=0))[0], {"status": "short", "power": False})

    def test_split_between_reads(self):
        m = message(status=4)
        for cut in (1, 3, 5, 6, 40, len(m) - 1):
            found, rest = ubx.antenna(b"noise" + m[:cut])
            self.assertIsNone(found)
            self.assertEqual(ubx.antenna(rest + m[cut:])[0]["status"], "open", cut)

    def test_damaged_message_is_ignored(self):
        bad = bytearray(message())
        bad[26] ^= 0xFF
        self.assertIsNone(ubx.antenna(bytes(bad))[0])

    def test_buffer_does_not_grow(self):
        buf = b""
        for _ in range(100):
            _, buf = ubx.antenna(buf + b"x" * 500)
        self.assertLess(len(buf), 4)


if __name__ == "__main__":
    unittest.main()
