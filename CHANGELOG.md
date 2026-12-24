# Changelog

## v1.0.1, 2026-12-24
- The first deploy to a new card no longer repeats two comment lines in `chrony.conf`. This had no effect on the server.

## v1.0.0, 2026-12-24
First full release. The program is the same as in v0.1.1. [Some parts](docs/OPERATIONS.md#not-yet-verified) have still not been tested for real.

- Tested a full rebuild from the build guide on a blank card, and a deploy with a typed `sudo` password. Both worked ([details](docs/OPERATIONS.md#rebuild-test-2026-12-24)).
- Corrected the build guide: the firewall timer now comes before the firewall, a command that always failed is gone, and it says when to set up passwordless sudo.

## v0.1.1, 2026-12-24
- Updates page: if a changelog cannot be shown, the page says why in plain words, and the service no longer shows as failed. Raspberry Pi packages and some new security updates have no changelog online.
- Corrected the documentation: updates have been installed from the admin page for real, with one small package.

## v0.1.0, 2026-12-24
First public release, marked as a pre-release. It contains everything below. [Some parts](docs/OPERATIONS.md#not-yet-verified) have not been tested for real, including a full rebuild from the build guide.

## 2026-12-24
- The globe uses an image of the Earth at night from NASA, and a star background drawn for this project. The relief image was removed.
- Passwordless sudo is now optional. `deploy.sh` asks for the password if it is needed.
- Removed the files from the old build and one card's boot command line. Covered the code on the receiver in the photo of the GPS board.
- Added the MIT licence, a security policy, a contributing guide, the licences of the bundled files, a privacy check and automatic checks.
- Added a demonstration server with invented data, and a script that takes every screenshot from it. Retook all screenshots.
- The dashboard shows the host name that the browser used.
- Names, addresses and networks moved out of the code into `site.conf`, which is not kept in Git. Deploying needs this file. The admin page reads the firewall's networks from it.
- Admin page: the client networks box says that the VLANs get NTP only, and that this limit is set in the firewall from the command line.
- Admin page: the client networks now include the networks with NTP only, which were kept by hand in `vlans.conf`. That file is gone, and the settings backup now includes them.
- Added a PNG project icon, made from the logo.
- Dashboard: one large spike no longer flattens the clock offset chart. A spike far larger than the rest runs off the chart, and a note says so.
- NTP is now served to further networks, which get NTP only.

## 2026-12-23
- Recorded the first real power off from the admin page.
- Added a hardware page with photos of the GPS board.
- The pages no longer show the last satellites, the last fix or "NaN" while gpsd or chrony is stopped.
- Admin Overview: Stop and Start buttons for chrony and gpsd. Stop asks for the password, and a warning shows while either is stopped.
- Admin Overview: a Power off button, which asks for the password.
- Brought the documentation up to date.
- Admin Overview: graphs of CPU temperature, CPU use and memory over 3 hours, 24 hours or 7 days.
- Admin: a UTC clock on every page. The Overview now shows the time service, GPS receiver, server health and the state of each service.
- Dashboard: a list of every satellite that the receiver reports, closed until you open it.
- Audit Log page: shows the size of the log and the free disk space.
- Globe: the dashes now move from the satellites to the server, as the signals do.
- Audit Log page: choose 20, 50, 100 or 250 entries, go back and next, and clear the log. It now also shows entries from earlier months.
- Let's Encrypt issued the first certificate through the Certificate page.
- The admin login has "Remember me for 30 days". It is off unless ticked, and lasts through restarts of the server.
- The dashboard and the admin page use the same text sizes, headings, spacing and colours. The labels in the diagrams are unchanged.
- Fixed Let's Encrypt on networks that redirect DNS queries to their own resolver, where it failed with "failed to find zone com". The certificate job now looks up DNS over HTTPS.
- Dashboard: text now fills the width of its box.
- Both pages have a logo and the heading "GPS Time Server", which opens the dashboard. The dashboard shows the site's full host name and the Pi model below it.
- Admin menu: Updates now comes after Certificate.
- Confirmation boxes ask for the "Admin dashboard password", to avoid confusion with other passwords.
- Admin pages: text now fills the width of its box.
- Updates page: a check or an installation ends with a clear result, green when everything is up to date and red when updates are available or something failed. A check that could not download every package list says so.
- Certificate page: requesting a certificate now comes before uploading one.
- The Let's Encrypt form says that the name and key type are fixed.
- Added Let's Encrypt to the Certificate page: ECDSA P-256 by DNS challenge, through Cloudflare or 245 other DNS providers, renewed automatically.
- The site now answers only to one host name and its address. The second host name was removed.

## 2026-12-22
- Added signal strength for each satellite, and the antenna state on the GPS fix card.
- The list of clients shows each device's name beside its address, where the network has one.
- Fixed the false zero at the start of the satellite chart. Gaps in the history are now shown as gaps.
- The charts now cover 3 hours, 24 hours or 7 days, and the history is kept through restarts.
- Sent a simulated fault and its recovery through the real Telegram bot.
- Telegram connections that are cut off are tried again within seconds.
- The Telegram bot sends a welcome message with its commands when it is connected, and in answer to `/start`.
- The Telegram bot answers `/status`, `/clock`, `/gps`, `/sources`, `/clients`, `/system` and `/updates`, and `/mute` pauses its alerts. It works in the connected chat only and cannot change the server.
- Connected Telegram alerts to a real bot.
- Added alerts by Telegram and email when a fault starts and when it is over. Both are optional and are set up on a new Alerts page.
- Dashboard: faults with the clock, GPS, PPS, time sources, temperature or disk now show at the top of the page.
- Admin: download the settings to a file and restore them, in case the SD card fails.
- Admin: select your user name to change your password. Your other sessions are logged out.
- Admin: “Revert last change” is also on the GPS and clients page, because it covers those settings.
- Dashboard: cards now run clock, GPS, clients, server. The globe and sky view come next, then the charts, then time sources, with the source in use first.
- Tested that a reboot sets stationary mode again.
- Replaced `make-cert.sh` with `helper/makecert.py`.
- Added a Certificate page: details, download, upload, signing requests and self-signing, with rollback if nginx refuses.
- Moved the dashboard to HTTPS. HTTP redirects to it.
- Globe: labels only on satellites in use, the ISS and the selected satellite, without overlaps. Dots now sit on their exact positions.
- Set the GPS receiver to stationary mode, and set it again whenever gpsd starts.
- Browsers now fetch the new page after a deploy instead of showing a cached one.
- Resized the audit log table and put its details into words.
- Added live satellite tracking with CelesTrak orbits: all navigation satellites, the ISS, its next pass, and the orbit of a selected satellite.
- Rewrote the text of both pages and the admin messages in plain British English, and added descriptions and a glossary.
- Dashboard: sources show their configured names, client intervals are in plain units, and chart time labels are no longer clipped.
- Trimmed the internet sources to NPL, JANET, Cambridge, Cloudflare and the pool.
- Removed `ntp2c.mcc.ac.uk` and `ntppub.le.ac.uk`, which no longer resolve. Set the GPS offset to 0.150 s.
- Tested rebooting, scheduling and cancelling from the admin page, and service start after boot.
- Completed the admin API reference: responses, limits and an example.
- Added unit tests.
- Dashboard: added an Admin link and the number of pending updates. Reboot notice now also detects a newer installed kernel.
- Moved sources, reference clocks and client ranges out of `chrony.conf` and `upstream.sources` into files written by the admin page.
- Added `authselectmode ignore`, so the internet sources can outvote GPS.
- Added the admin interface on HTTPS port 443: login, time sources, GPS and PPS offsets, client ranges, revert, service restart, updates, reboot and audit log.
- Created this repository.
- Drafted the admin interface design.
- Added a PPS card to the dashboard.
- Added read-only web dashboard.
- Added nftables firewall and key-only SSH.
- Rebuilt from Raspbian 10 (ntpd) to Raspberry Pi OS Lite 64-bit trixie (chrony, gpsd).
- Retook the dashboard and login screenshots. Added the certificate operations to the admin design and `cert-apply.sh` to the configuration list.
