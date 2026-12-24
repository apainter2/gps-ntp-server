# Configuration

## site.conf
The values that differ between installations are in one file, `site.conf`, in the root of the repository. Git ignores it. `site.example.conf` shows the format.

| Key | Meaning | Used in |
|---|---|---|
| `NAME` | Full host name of the site | nginx, the certificate, allowed origins |
| `ADDRESS` | IPv4 address of the server, inside `LAN` | The same |
| `LAN` | Network that may use everything | nginx, the firewall, the admin page |
| `NTP_ONLY` | Other networks that may use NTP and nothing else. Can be empty | The firewall, the admin page |

`deploy.sh` checks the file, copies it to `/etc/ntpdash/site.conf`, and fills in the placeholders in `deploy/ntpdash.nginx` and `deploy/systemd/ntpdash-admin.service`. It does **not** change the firewall or the client ranges in chrony. After changing `LAN` or `NTP_ONLY`:

1. Deploy.
2. Fill in `config/pi/etc/nftables.conf` with `deploy/render.py`, copy it to `/etc/nftables.conf`, and load it. Set a rollback timer first, as in [BUILD.md](BUILD.md#5-services-on-the-pi).
3. Change the client networks on the admin page.

After changing `NAME` or `ADDRESS`, deploy and then replace the certificate, which still has the old values.

## Files on the Pi
Their sources are in `config/pi/` unless the table says otherwise.

| Path on the Pi | Purpose |
|---|---|
| `/etc/chrony/chrony.conf` | Leap seconds, stepping, logging. Edit by hand |
| `/etc/chrony/sources.d/ntpdash.sources` | Internet time sources. **Written by the admin page** |
| `/etc/chrony/conf.d/ntpdash.conf` | GPS and PPS clocks, `authselectmode`, client ranges. **Written by the admin page** |
| `/etc/default/gpsd` | Serial device and `-n` (read the GPS without waiting for a client) |
| `/etc/udev/rules.d/80-gps-to-ntp.rules` | Device permissions, `/dev/gps0` and `/dev/gpspps0` |
| `/etc/modules-load.d/ntp-gps.conf` | `pps-gpio`, `i2c-dev` |
| `/boot/firmware/config.txt` | UART on, Bluetooth off, PPS on GPIO18, I2C |
| `/boot/firmware/cmdline.txt` | Serial console removed. Not in the repository |
| `/etc/nftables.conf` | Firewall. The source has placeholders |
| `/etc/ntpdash/site.conf` | Copy of `site.conf` |
| `/etc/nginx/sites-available/ntpdash` | Source: `deploy/ntpdash.nginx` |
| `/etc/nginx/ntpdash/proxy.conf` | Source: `deploy/ntpdash-proxy.conf` |
| `/etc/nginx/ntpdash/cert.pem`, `key.pem` | HTTPS certificate and key. **Written by the admin page** or `helper/makecert.py` ([OPERATIONS.md](OPERATIONS.md#certificate)). Never copied here |
| `/etc/systemd/system/ntpdash-*` | Source: `deploy/systemd/` |
| `/opt/ntpdash/gps-stationary.sh` | Source: `deploy/gps-stationary.sh`. Run by `ntpdash-gps-mode.service` whenever gpsd starts |
| `/opt/ntpdash/cert-apply.sh` | Source: `deploy/cert-apply.sh`. Run by `ntpdash-cert-apply.service` after a certificate change |
| `/etc/logrotate.d/ntpdash` | Source: `deploy/ntpdash.logrotate` |
| `/usr/local/sbin/ntpdash-passwd` | Source: `deploy/ntpdash-passwd` |

The two files written by the admin page change whenever an admin saves, so the copies here are only a starting point.

## Admin state on the Pi (root only, not in this repository)
| Path | Contents |
|---|---|
| `/var/lib/ntpdash/config.json` | Saved settings, including disabled sources |
| `/var/lib/ntpdash/config.prev.json` | Settings before the last change, for revert |
| `/var/lib/ntpdash/users.json` | Admin users and scrypt password hashes |
| `/var/lib/ntpdash/telegram.json` | Telegram bot token and chat. **Secret** |
| `/var/lib/ntpdash/email.json` | Mail server, login and addresses for alerts. **Secret** |
| `/var/lib/ntpdash/telegram-pending.json`, `email-pending.json` | The same during setup |
| `/var/lib/ntpdash/acme.json` | DNS provider and credentials for Let's Encrypt, and the fingerprint of the certificate it renews. **Secret** |
| `/var/lib/ntpdash/acme-pending.json`, `acme-job.json`, `acme-last.json` | The same during a request (**secret**), and the last result |
| `/var/lib/ntpdash/request.key`, `request.csr` | A certificate request that is waiting for its certificate |
| `/var/lib/ntpdash/sessions.json` | Logins with "Remember me", as hashes. Delete it and restart `ntpdash-helper` to log everyone out |
| `/var/lib/ntpdash/updates.json`, `jobs/` | Pending updates and job logs |
| `/var/lib/ntpdash/backup-*` | chrony files as they were before the migration |
| `/var/log/ntpdash/audit.log` | Audit log, rotated monthly, 24 kept (two years) |

`/var/lib/ntpdash-acme/` holds the Let's Encrypt account and the last answer, readable by the `ntpdash-acme` user only. `/opt/ntpdash/bin/lego` is pinned in `deploy/install.sh`.

`/var/lib/ntpdash-alert/` holds what has been sent and the last result, readable by the `ntpdash-alert` user only.

Not secret: `/var/lib/ntpdash-history/history.json.gz` holds the chart history (`_chrony`, rewritten every 15 minutes). Delete it, with the collector stopped, to clear the charts.

Not secret: `/var/lib/ntpdash-orbits/orbits.json` holds the orbits downloaded each day by `ntpdash-orbits.timer`.

## Settings not held in files above
- NetworkManager connection `Wired connection 1`: static address, gateway and DNS ([BUILD.md](BUILD.md#4-static-address-on-the-pi)).
- sshd: password and keyboard-interactive login off; root by key only.
- `/etc/sudoers.d/010_operator-nopasswd`, named after your user: only with the optional [passwordless sudo](BUILD.md#optional-passwordless-sudo-on-the-pi).
- `unattended-upgrades` on (daily).

## GPS receiver
u-blox M8, firmware ROM 2.01, protocol 15.00. Read with `ubxtool`.

| Setting | Value |
|---|---|
| Dynamic model | 2, stationary (the default is 0, portable). Set by `ntpdash-gps-mode.service` |
| Systems on | GPS, GLONASS, SBAS, QZSS. At most two main systems at once |
| Systems off | BeiDou |
| Antenna message | UBX-MON-HW every 10 fixes. Set by `ntpdash-gps-mode.service` |
| Antenna supervisor | Short-circuit detection on, open-circuit detection off (`CFG-ANT` flags 0x1b, factory setting, not changed) |
| Not supported | Galileo |
| Flash memory | None (`UBX-LOG-INFO` reports a capacity of 0), so no firmware updates and settings may be lost without power |

## Internet sources
One server from each of four operators, plus the pool (two servers): NPL, JANET, Cambridge and Cloudflare (NTS). That is six votes from independent places, enough to outvote a bad GPS. More servers from the same operators add little.

## Tunables
| Setting | Where | Default |
|---|---|---|
| GPS and PPS offset, client ranges, sources | Admin page | GPS 0.150 s, tuned against PPS. Yours can differ: the admin page suggests a value |
| Host name, address and networks | `site.conf` | None: you must set them |
| Fault limits and hold times | `HOLD`, `HOT`, `FULL` and so on in `collector/problems.py` | 75 °C, 10% free, 1 to 15 minutes. The table on the Alerts page repeats them |
| Location rounding on the page | `NTPDASH_LOC_DECIMALS` | 2 (about 1 km) |
| Snapshot directory | `NTPDASH_RUN` | `/run/ntpdash` |
