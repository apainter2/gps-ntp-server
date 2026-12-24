# Specification

## Purpose
Serve accurate time to the home LAN from GPS with pulse-per-second (PPS), keep working if GPS fails, and show the server's health on a web page.

## Requirements

| # | Requirement | Status | Notes |
|---|---|---|---|
| 1 | Current supported OS | Done | trixie, 64-bit, fresh image |
| 2 | Admin user, SSH key only | Done | Passwordless sudo is optional |
| 3 | Static address | Done | NetworkManager |
| 4 | Stratum 1 from GPS + PPS | Done | chrony locked to PPS, offset under 1 µs |
| 5 | NTP service for the LAN, and other networks that get NTP only | Done | 123/udp. Set in `site.conf` |
| 6 | Internet sources as cross-check and fallback | Done | `authselectmode ignore`; every source votes. Rejection of a bad GPS not tested |
| 7 | LAN-only firewall | Done | nftables, default drop |
| 8 | Dashboard: time statistics | Done | |
| 8a | Dashboard: PPS state | Done | Locked, Pulsing or No pulse; offset, jitter, pulse count |
| 9 | Dashboard: client count and list | Done | |
| 10 | Dashboard: satellites seen and used, sky view | Done | |
| 11 | Rotating globe with location and satellites | Done | Positions from CelesTrak orbits. Heights not to scale |
| 12 | Reboot-needed notice | Done | Both pages. Not yet seen with a real pending reboot |
| 13 | Admin: edit time sources and settings | Done | Sources, offsets, client ranges, revert, service restart |
| 14 | Admin: list, install updates, reboot | Partial | Checking and rebooting work. Install is built but not run |
| 15 | HTTPS for both pages, login for admin | Done | HTTP redirects. Self-signed certificate by default, separate password |
| 16 | CelesTrak orbit data | Done | Downloaded once a day, never more than every 2 hours. Includes the ISS and its next pass |
| 17 | British English and plain descriptions on both pages | Done | |
| 18 | Admin: manage the certificate | Done | Upload, request (CSR), self-sign, download. A certificate that nginx refuses is rolled back |
| 19 | Admin: change your own password | Done | Ends your other sessions |
| 20 | Admin: download and restore settings | Done | Not passwords or the certificate |
| 21 | Dashboard: show faults at the top | Done | Clock, GPS, PPS, sources, temperature, disk |
| 22 | Alerts by Telegram when a fault starts and ends | Done | Connected to a real bot. A simulated fault and its recovery were delivered to Telegram |
| 23 | Alerts by email, as a second path | Partial | Optional. Tested against a stand-in. No real mailbox set up yet |
| 24 | Telegram: answer commands | Done | Connected chat only. Cannot change the server |
| 25 | Dashboard: history for 3 hours, 24 hours and 7 days | Done | Kept through restarts. Saved every 15 minutes |
| 26 | Dashboard: client names beside addresses | Done | Reverse lookup. A dash where the network has no name |
| 27 | Dashboard: signal strength per satellite | Done | Bars under the sky view |
| 28 | Dashboard: antenna status | Partial | Short circuit and power only. The receiver cannot detect an unplugged antenna |
| 29 | Admin: Let's Encrypt by DNS challenge, renewed automatically | Done | ECDSA P-256. Cloudflare and 245 other DNS providers. Issued by Let's Encrypt through Cloudflare. Renewal tested with a private authority only |
| 30 | Admin: stay logged in for 30 days | Done | "Remember me" on the login page. Off unless ticked |
| 31 | Dashboard: list of satellites | Done | Closed until opened. Every satellite that the receiver reports |
| 32 | Admin: fuller Overview, and a UTC clock on every page | Done | Time service, GPS receiver, server and service states |
| 33 | Admin: graphs of CPU temperature, CPU use and memory | Done | 3 hours, 24 hours and 7 days. |
| 34 | Admin: power off | Done | Needs the password. A power off cancels a scheduled reboot |
| 35 | Admin: stop and start chrony and gpsd | Done | Stop needs the password. Both tested on the real Pi |
| 36 | Site values in one private file, and a demonstration server | Done | `site.conf`, `scripts/demo_server.cjs` |

## Constraints
- 1 GB RAM, SD card storage.
- No CDN: all page assets are served by the Pi.
- LAN only. Nothing is exposed to the internet. Browsers contact only the Pi.
