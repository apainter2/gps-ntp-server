<img src="docs/images/project-icon.png" alt="Project icon: a clock with a satellite signal" width="96">

# GPS NTP Server

A GPS-disciplined stratum 1 NTP server on a Raspberry Pi 3B+, with a LAN-only web dashboard and an admin site.

![Dashboard with invented data](docs/images/dashboard-full.png)

*All screenshots show invented data from the [demonstration server](CONTRIBUTING.md#demonstration-server). The names, addresses, position and satellites are not real.*

| Item | Value |
|---|---|
| Hardware | Raspberry Pi 3 Model B+, u-blox GPS HAT, PPS on GPIO18 |
| OS | Raspberry Pi OS Lite 64-bit (Debian 13 trixie) |
| Time | chrony 4.6.1, gpsd 3.25 |
| Dashboard | `https://<your server>/`, from your LAN only. HTTP redirects to it |
| Admin | `https://<your server>/admin/`, from your LAN only, login required |

## Status

| Part | State |
|---|---|
| OS rebuild, GPS + PPS time, firewall, key-only SSH | Done |
| Read-only dashboard | Done |
| Charts over 3 hours, 24 hours and 7 days, kept through restarts | Done |
| Client names beside addresses | Done |
| Signal strength per satellite, and antenna state | Done (an unplugged antenna cannot be detected) |
| List of every satellite the receiver reports | Done |
| Admin interface: login, HTTPS, time sources, offsets, client ranges, audit log | Done |
| Admin interface: rebooting, now or scheduled | Done |
| Admin interface: powering off | Done |
| Admin interface: stopping and starting chrony and gpsd | Done |
| Admin interface: change your password, download and restore settings | Done |
| HTTPS for both pages, with certificate upload, requests and self-signing | Done |
| Let's Encrypt certificates by DNS challenge, renewed automatically | Done. An automatic renewal by Let's Encrypt itself has not been seen yet |
| Admin interface: stay logged in for 30 days ("Remember me") | Done |
| Admin interface: Overview with time, GPS, server and service figures, and server graphs | Done |
| Admin interface: installing updates | Done. Used for one small update so far ([details](docs/OPERATIONS.md#not-yet-verified)) |
| Fault warnings on the dashboard | Done |
| Alerts by Telegram, and commands such as `/status` | Done, connected |
| Alerts by email | Built, optional, not yet set up with a real mailbox |
| Live satellite tracking with CelesTrak orbits, including the ISS | Done |

See [known issues](docs/OPERATIONS.md#known-issues).

## Documentation

- [Hardware](docs/HARDWARE.md): the Pi and GPS board, with photos
- [Specification](docs/SPEC.md): requirements and their status
- [Architecture](docs/ARCHITECTURE.md): components and data flow
- [Build from scratch](docs/BUILD.md): SD card to working server
- [Configuration](docs/CONFIGURATION.md): every file on the Pi
- [Operations](docs/OPERATIONS.md): deploy, verify, troubleshoot, known issues
- [API](docs/API.md): the dashboard JSON and the admin operations
- [Security](docs/SECURITY.md): exposure and hardening
- [Admin interface design](docs/admin-design.md): privileged helper and login
- [Security policy](SECURITY.md): how to report a problem
- [Contributing](CONTRIBUTING.md): tests, demonstration server, screenshots
- [Changelog](CHANGELOG.md)

## Quick start

Try the pages with invented data, without a Pi (needs Node.js):

```bash
node scripts/demo_server.cjs
```

Install on a Pi that was prepared as in [Build from scratch](docs/BUILD.md):

```bash
cp site.example.conf site.conf          # then enter your name, address and networks
./deploy/deploy.sh ntp                  # "ntp" is the SSH name of the Pi
ssh -t ntp sudo ntpdash-passwd <name>   # first time only: create an admin user
```

## Layout

```
collector/   Python collector, runs on the Pi
static/      Dashboard page, script, styles, vendored globe assets, and the chart code and logo for both sites
helper/      Root helper: login, chrony config, updates, reboot
web/         Unprivileged web process (Flask) between nginx and the helper
admin-static/  Admin page, script, styles
deploy/      systemd units, nginx site, deploy and other scripts
orbits/      Daily orbit download from CelesTrak
alerts/      Telegram and email messages when a fault starts and ends
acme/        Let's Encrypt requests by DNS challenge, and the list of DNS providers
tests/       Unit tests
config/pi/   Configuration files, at their paths on the Pi
scripts/     Demonstration server, screenshots, privacy check, public export
docs/        Documentation and screenshots
site.example.conf  Your names, addresses and networks: copy it to site.conf
```

## Admin interface

| | |
|---|---|
| ![Overview](docs/images/admin-overview.png) | ![Time sources](docs/images/admin-sources.png) |
| ![GPS and clients](docs/images/admin-clock.png) | ![Updates](docs/images/admin-updates.png) |
| ![Reboot confirmation](docs/images/admin-reboot.png) | ![Login](docs/images/admin-login.png) |
| ![Audit log](docs/images/admin-audit.png) | ![Certificate](docs/images/admin-certificate.png) |
| ![Change password](docs/images/admin-account.png) | ![Alerts](docs/images/admin-alerts.png) |

## Mobile view

<img src="docs/images/dashboard-mobile.png" width="300" alt="Mobile view"> <img src="docs/images/admin-mobile.png" width="300" alt="Admin on mobile">

## Licence

[MIT](LICENSE). The files in `static/vendor/` have [their own licences](static/vendor/README.md). The globe shows a night image of the Earth by NASA.
