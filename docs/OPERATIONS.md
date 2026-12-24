# Operations

## Deploy
```bash
./deploy/deploy.sh ntp
```
It needs `site.conf` ([CONFIGURATION.md](CONFIGURATION.md#siteconf)). Safe to repeat. It does not touch chrony after the first run. It restarts the helper, so admins must log in again unless they ticked "Remember me". It also starts chrony if it was stopped.

## Test the code
```bash
python3 -m unittest discover -s tests
node --test tests/orbits.test.js
```
The web tests need Flask and are skipped without it. The configuration tests also use the real `chronyd -p` if it is installed.

## Admin users (on the Pi)
| Task | Command |
|---|---|
| Add a user or reset a forgotten password | `sudo ntpdash-passwd <name>` |
| List | `sudo ntpdash-passwd --list` |
| Remove, and end their sessions | `sudo ntpdash-passwd --delete <name>` |

To change your own password, select your user name at the top of the admin page.

## Alerts
Set up Telegram, email or both on the Alerts page of the admin site. It also lists what is reported and after how long. The dashboard shows the same faults even if neither is set up.

Commands for the Telegram bot, also in its menu:

| Command | Answer |
|---|---|
| `/status` | Faults and a summary |
| `/clock` | Offset, PPS, frequency error, largest likely error |
| `/gps` | Fix, satellites by system, signal strength |
| `/sources` | Every time source, its state and offset |
| `/clients` | Number of clients and requests |
| `/system` | Temperature, load, memory, SD card, uptime |
| `/updates` | Pending updates, and whether a reboot is needed |
| `/mute 2` | Pause Telegram alerts for 2 hours (1 if no number is given, 72 at most), for example during planned work |
| `/unmute` | Start them again |
| `/help` | This list |
| `/start` | The welcome message, also sent when the chat is connected |

| Email provider | Setting |
|---|---|
| Gmail | `smtp.gmail.com`, port 465 with SSL/TLS or 587 with STARTTLS. Needs 2-Step Verification and an app password |
| Outlook.com, Hotmail | Can receive alerts. Cannot send them: Microsoft no longer accepts passwords for this, only OAuth |
| Mail server on the LAN | Security "None" works without a login. TLS needs a certificate that the Pi trusts |

If the SD card is replaced, set alerts up again: the token and password are not in the settings backup.

## Certificate
The first deploy makes a self-signed certificate for the `NAME` and `ADDRESS` in `site.conf`. To replace it with one from Let's Encrypt that renews itself:

1. Create an API token at your DNS provider. In Cloudflare: My Profile, API Tokens, with the permissions "Zone, DNS, Edit" and "Zone, Zone, Read", for your domain only.
2. On the Certificate page, under Let's Encrypt, choose the provider, paste the token and select "Get certificate". It takes one or two minutes.

Then open the site by its name. The address is not on a Let's Encrypt certificate, so the browser warns there.

The server checks once a day and renews when a third of the lifetime is left, about 30 days. If a renewal fails, the certificate stays, the overview shows the reason, and it tries again the next day. Uploading or self-signing another certificate turns this off. Set it up again after replacing the SD card: the token is not in the settings backup.

| Task | Command |
|---|---|
| Next check | `systemctl list-timers ntpdash-cert-renew.timer` |
| Check now | `sudo systemctl start ntpdash-cert-renew` |
| See what went wrong | `journalctl -u ntpdash-cert-renew -u ntpdash-acme` |
| Update lego | Change the version and checksum in `deploy/install.sh`, run `acme/make_providers.py`, deploy |

Keep `NAME` pointing at `ADDRESS` in DNS.

### Other certificates
Use the Certificate page of the admin site: upload one, request one for an authority to sign, or make a new self-signed one. A self-signed certificate lasts 825 days. The overview warns 30 days before the end, or 14 days for one that renews itself. Afterwards, trust a new self-signed certificate on each device.

If the page cannot be reached, make a new self-signed certificate over SSH:
```bash
ssh ntp sudo python3 -I -B /opt/ntpdash/helper/makecert.py --renew
```

## Verify
| Check | Command (on the Pi) | Expect |
|---|---|---|
| OS | `cat /etc/os-release` | trixie |
| PPS | `sudo ppstest /dev/pps0` | one line per second |
| GPS | `cgps -s` | 3D fix |
| Stationary mode | `ubxtool -P 15 -p CFG-NAV5 -w 3 \| grep dynModel` | `dynModel 2` |
| Sources | `chronyc sources -v` | `*` on PPS |
| Sync | `chronyc tracking` | stratum 1, refid PPS |
| Selection | `sudo chronyc selectdata` | no `T` or `x` in the first column |
| Clients | `sudo chronyc clients` | LAN addresses |
| Services | `systemctl is-active chrony gpsd nginx ntpdash-collector ntpdash-helper ntpdash-admin nftables` | all active. After a restart, `ntpdash-helper` and `ntpdash-admin` are inactive until someone uses the admin page |

## Troubleshoot
| Symptom | Check |
|---|---|
| Page says "Data unavailable" | `journalctl -u ntpdash-collector`; `ls /run/ntpdash` as root |
| "Not synchronised" | `chronyc sources`; antenna view; `systemctl status gpsd` |
| No `/dev/pps0` | `dtoverlay=pps-gpio,gpiopin=18` in `config.txt`, then reboot |
| No GPS data | `sudo gpsmon /dev/ttyAMA0`; serial console must be off |
| Admin page: "The admin helper is not responding" | `journalctl -u ntpdash-helper -u ntpdash-admin` |
| Admin page: "The request came from another site" | open it by the `NAME` or `ADDRESS` in `site.conf` |
| Admin page: a file was edited by hand | saving asks before replacing it; copy the edit into the page first |
| chrony settings broken | `sudo ls /var/lib/ntpdash` for `config.prev.json` and `backup-*` |
| Orbit data missing or old | `journalctl -u ntpdash-orbits`; `sudo systemctl start ntpdash-orbits` (skips groups under two hours old) |
| No alert messages | "Send a test message" on the Alerts page; `journalctl -u 'ntpdash-alert*'`; `systemctl status 'ntpdash-alert@*'`; junk folder |
| chrony or gpsd stopped | Start it on the admin Overview, or `sudo systemctl start chrony`, or `sudo systemctl start gpsd.socket gpsd` |
| Receiver not in stationary mode | `journalctl -u ntpdash-gps-mode`; `sudo systemctl restart ntpdash-gps-mode` |
| Certificate refused by the web server | `journalctl -u ntpdash-cert-apply`. RSA keys must be at least 2048 bits |
| Page unreachable | client must be in `LAN`; `sudo nft list ruleset` |

## Known issues
1. **No Galileo.** The receiver is a u-blox M8 with firmware 2.01 in ROM and no flash memory, so it cannot be updated. Galileo needs different hardware. Timing does not need it.
2. **Restarting chrony takes about a minute to lock to PPS again.** Internet sources carry it until then. Changing offsets or client ranges restarts it.
3. **`ntp1.npl.co.uk` can be missing** from the source list when the pool hands out the same server. chrony then uses it once.
4. **Some connections to Telegram are cut off.** In one test, about 1 in 20 new connections from the Pi were reset. The sender tries again within seconds, so an alert or answer can be a little late. Google and Cloudflare had no failures in the same test, so the Pi and the LAN are not the cause.
5. **An unplugged antenna is not reported as such.** The receiver only detects a short circuit. A missing antenna shows as weak or no signals and, in time, as a GPS fault.

6. **Restarting the collector starts chrony** if it was stopped on the admin page, because the collector's unit asks for it. A deploy does this too.

## Not yet verified
- The antenna short-circuit state. Nobody has shorted the antenna, and whether this HAT's wiring supports the check is not known.
- The 24 hour and 7 day charts, on both sites, with a full day and week of real history. They were checked with made-up data.
- History surviving a sudden power cut. It survives a restart of the collector and a power off. Up to 15 minutes can be lost, because it is saved that often.
- A large update from the page, or one that restarts the admin services while its live log is open. One small security update (`sudo`) was installed this way on 2026-12-23.
- The reboot-needed notice after a real update. The page was checked with made-up data.
- A scheduled reboot actually firing. Scheduling and cancelling work.
- Rejection of a faulty GPS by the internet sources.
- The PPS card's `Pulsing` and `No pulse` states.
- The ISS star on the sky view, and the text shown during a pass. The next-pass time was not compared with another source.
- Stationary mode after a sudden power cut. It is set again after a power off, a reboot and a gpsd restart.
- A real renewal by Let's Encrypt. A certificate was issued through Cloudflare, and on the Pi a private test authority renewed one. The other DNS providers were only checked to exist in lego.
- The certificate expiry warning.
- Email alerts through a real mailbox. They worked on the Pi against a stand-in, and Gmail correctly refused a made-up login.
- Most faults with real causes. The rules are unit-tested, and on the Pi a GPS fault was simulated and the collector was really stopped.
- Audit log rotation on its monthly schedule. The rule was run by hand on a copy of the log, and the page's code still read every entry.
- The low-voltage warning on the admin Overview with a real low voltage.
- A rebuild from [BUILD.md](BUILD.md) on another Pi model or with another GPS board.
- Putting back a changed setting from a settings file after a rebuild. In the rebuild test the file was accepted, but it matched the settings already there.

## Rebuild test, 2026-12-24
The server was rebuilt from [BUILD.md](BUILD.md) on a blank 16 GB card in the same Raspberry Pi 3 B+, with version 0.1.1. The live card was taken out first and put back afterwards.

- Every step worked. The guide had three faults, now corrected: a command to turn off a service that was already removed, the firewall timer described after the command that needs it, and passwordless sudo mentioned only at the end.
- Installing the packages took about 11 minutes, and the deploy 90 seconds.
- Installed packages, enabled services, firewall rules, SSH settings and program files were the same as on the live card.
- After a restart, chrony was locked to PPS 66 s after boot, at stratum 1. No service had failed.
- Creating an admin user, logging in, and a second deploy with a typed `sudo` password worked.
- Telegram and Let's Encrypt were not set up on the test card.
- The first deploy repeated two comment lines in `chrony.conf`, with no effect. This is corrected, and checked with a unit test but not on a new card.

## Service buttons test, 2026-12-23
Restart, Stop and Start in the table on the admin Overview were used on the real Pi for both chrony and gpsd. A stopped service stayed off until it was started. After each start or restart the clock followed PPS again, for chrony within about a minute.

## Reboot test, 2026-12-22
Rebooted from the admin page. The admin page and SSH answered after 44 s, and chrony locked to PPS after 76 s. All services started without help. Update counts appear about 2 minutes after boot, when `ntpdash-check.timer` first runs.

Rebooted again to test stationary mode, with the receiver set to portable first. `ntpdash-gps-mode` set and confirmed stationary mode within 32 s of boot, and chrony was locked to PPS by 64 s. `ntpdash-helper` and `ntpdash-admin` stay inactive until someone opens the admin page, because their sockets start them.

## Power off test, 2026-12-23
The Pi was powered off from the admin page, unplugged, and started again about 12 minutes later, with the GPS board removed and refitted and a new backup battery.

- All services checked were running after boot, and none had failed.
- The receiver was in stationary mode 25 s after boot.
- The chart history was kept. The only gap was the time the Pi was off.
- A reboot that had been scheduled for 03:30 was cancelled. The schedule is held in memory, so schedule it again after a power off.
- The Pi has no clock chip. Its clock was about 0.34 s out 2 minutes after boot, and within 1 µs about 2 minutes later.

## Backup
Download the settings from the admin overview, and keep the file somewhere other than the Pi. After a rebuild, create an admin user, then restore the file on the same page. It holds the time sources, offsets and client ranges. Set passwords, the certificate and alerts up again by hand.

Without that file, deploy reads the settings from the chrony files, and disabled sources are lost.

Keep a copy of `site.conf` as well. It is not in the repository.
