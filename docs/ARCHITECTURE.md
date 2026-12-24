# Architecture

```mermaid
flowchart LR
  GPS[u-blox GPS HAT] -- serial /dev/ttyAMA0 --> gpsd
  GPS -- PPS GPIO18 /dev/pps0 --> chrony
  gpsd -- shared memory SHM 0 --> chrony
  NET[Internet NTP servers] --> chrony
  chrony -- NTP 123/udp --> LAN[LAN clients]
  chrony -- chronyc --> collector
  gpsd -- JSON 2947 localhost --> collector
  collector -- state.json, history*.json --> run[/run/ntpdash/]
  run --> nginx
  CT[CelesTrak] -- HTTPS, daily --> orbits[ntpdash-orbits] -- orbits.json --> nginx
  nginx -- HTTPS 443 --> browser
  nginx -- ntpdash-admin.sock --> web[ntpdash-admin, unprivileged]
  web -- ntpdash-helper.sock --> helper[ntpdash-helper, root]
  helper -- config files, chronyc, systemctl --> chrony
  helper -- systemctl start --> jobs[apt and check units]
  jobs -- update counts --> collector
  run --> alert[ntpdash-alert, one per path] -- HTTPS --> TG[Telegram]
  alert -- SMTP --> MAIL[Mail server]
```

## Time chain
- gpsd reads NMEA/UBX from the receiver and writes coarse time to shared memory.
- The kernel timestamps the PPS edge. chrony uses it (`refclock PPS ... lock GPS`): GPS says which second, PPS says exactly when.
- `ntpdash-gps-mode.service` puts the receiver in stationary mode and asks for antenna messages each time gpsd starts, because the receiver has no flash memory to keep settings.

## Dashboard
- **Collector** (`collector/collector.py`): runs as `_chrony`, because `chronyc clients` and `serverstats` need chronyd's Unix socket. It writes a snapshot every 2 s and a history point every 10 s.
- **Antenna state** (`collector/ubx.py`): gpsd leaves the receiver's MON-HW message out of its JSON, so the collector reads it from gpsd's raw stream on a second connection. `gps-stationary.sh` asks the receiver for one every 10 fixes.
- **Client names** (`collector/names.py`): a reverse lookup of each client address, through the Pi's own resolver (hosts file, mDNS, then DNS). Lookups run in their own thread and are kept for an hour.
- **History** (`collector/history.py`): the clock, satellites, clients, CPU temperature, CPU use and memory, for 3 hours at 10 s, 24 hours at 2 minutes and 7 days at 15 minutes. It is held in memory and saved, compressed, to `/var/lib/ntpdash-history` every 15 minutes and when the collector stops. That is about 70 KB a time, under 7 MB a day. A power cut loses at most 15 minutes. Nothing is recorded until the clock has been synchronised once, because the Pi has no clock battery.
- **nginx**: serves `static/` and the JSON files. Browsers check for a new page on every visit; only `vendor/` is cached, for 7 days. The dashboard has no application process and cannot change anything.
- **Browser**: draws the cards, tables, charts, sky view and globe (globe.gl). The chart code (`static/chart.js`) also draws the graphs on the admin Overview, from the same history files.

## Satellite tracking
- **Download** (`orbits/fetch.py`, `ntpdash-orbits.timer`): once a day, at a random time in the six hours after midnight, the user `ntpdash-orbits` fetches GPS, GLONASS, Galileo, BeiDou, SBAS (with QZSS) and ISS orbits from CelesTrak. It uses the JSON format, because newer catalogue numbers do not fit the older TLE format. A group is skipped if its copy is under two hours old, and a failed download keeps the old copy.
- **Positions** (`static/orbits.js`): the browser computes them with the SGP4 model in `satellite.js`, every 4 seconds. Orbits more than 30 days old are ignored.
- **Matching with the receiver**: GPS and SBAS satellites are paired by number. The others are paired with the nearest orbit of the same system within 6 degrees of the direction the receiver reports. On 2026-12-22 all GPS numbers agreed and GLONASS directions agreed within 1 degree.
- **Fallback**: a satellite that the receiver hears but CelesTrak does not list is placed from its direction and a nominal height. If there is no orbit file, every satellite in view is placed this way.
- Only satellites in use, the ISS and a selected satellite are labelled. Each label moves to a free side of its dot, so labels do not cover each other.
- Heights on the globe are compressed so that everything fits.

## Faults and alerts
- **Rules** (`collector/problems.py`): the collector checks each snapshot for faults. A fault must last for a set time before it counts, and be gone for 2 minutes before it is over. The result goes into `state.json`, so the dashboard banner and the messages always agree.
- **Sender** (`alerts/notify.py`, `ntpdash-alert@telegram` and `ntpdash-alert@email`, user `ntpdash-alert`): each path has its own process and gets every message, so trouble with one does not affect the other. It reads `state.json` every 10 s and sends only changes. It remembers what it sent, so a restart does not repeat messages. A failed message is tried again after 30 s, rising to 10 minutes. A refused mail login waits an hour, so that the account is not locked. It also reports when the collector itself stops.
- **Questions**: the Telegram process also waits for messages in a second thread, by asking Telegram (long polling), so nothing connects in to the Pi. It answers commands from `state.json`, and anything else with the list of commands. `/mute` holds back Telegram messages only: a fault that is still there afterwards is sent then.
- **Setup and test** run as `ntpdash-alert-once@`, because the helper has no network access.
- Each service is skipped until its path is set up. Both are optional.
- The server cannot report its own loss of power or network. That needs something else to watch it.

## Admin path
- **nginx** (443): TLS, LAN filter, login rate limit, both pages and the JSON files. Port 80 only redirects. The two pages share one address, so response headers keep the dashboard's third-party scripts away from the admin site ([SECURITY.md](SECURITY.md#dashboard)).
- **ntpdash-admin** (`web/app.py`, gunicorn, user `ntpdash-web`): checks `Origin` and JSON, handles the cookie, and forwards. It has no network access.
- **ntpdash-helper** (`helper/`, root): checks the session, CSRF token and password on every request, then runs one of a fixed list of operations.
- **Job units**: `ntpdash-apt-update`, `ntpdash-apt-upgrade`, `ntpdash-changelog@`, and `ntpdash-check` (hourly and after each apt job). `ntpdash-cert-apply` reloads nginx and checks that it serves the new certificate. They run outside the helper, so an upgrade survives a restart of it.

**Let's Encrypt**: `ntpdash-cert-renew` (root, no network) makes the key and a signing request, and starts `ntpdash-acme`. That unit runs lego as its own user with network access. It gets the request and the DNS provider's credentials, never the key, and brings back the certificate, which then passes the same checks and rollback as an upload. The admin page starts the first request, and a daily timer renews when a third of the lifetime is left.

`ntpdash-check` writes the full package list for the helper only, and the counts for the public dashboard.

Reasons and trade-offs: [admin-design.md](admin-design.md).
