# API

| Part | Login |
|---|---|
| Dashboard data (`/api/`) | None. Read-only, open to the LAN |
| Admin API (`/admin/api/`) | Required for every operation |

Everything is HTTPS on port 443. Port 80 answers every request with a redirect.

## Dashboard data

The page reads these files.

### `GET /api/state.json` (refreshed every 2 s)
| Key | Contents |
|---|---|
| `now` | Unix time of the snapshot |
| `chrony.tracking` | refid, ref_name, stratum, offsets, frequency, skew, root delay and dispersion, leap |
| `chrony.sources[]` | mode, state, name (as configured), address (same as the name for GPS and PPS), stratum, poll, reach, last_rx, adj_offset, meas_offset, error, std_dev |
| `chrony.server` | ntp_rx, ntp_drop, cmd_rx, log_drop |
| `chrony.clients` | total, active_1h, list[] (addr, name, ntp, ntp_drop, interval, last); first 50. `name` is from a reverse lookup, or null. `interval` is the power of two in seconds, or null if not yet known |
| `gps` | connected, age, mode, time, pos (lat, lon, alt), hdop, pdop, vdop, sats_seen, sats_used, sats[] (prn, gnss, az, el, snr, used), antenna (`status`: `ok`, `short`, `open`, `starting` or `unknown`; `power`: true, false or null; the whole field is null if no message in the last 60 s) |
| `pps` | present, sequence, age (s), edge_offset (s), from `/sys/class/pps/pps0/assert` |
| `system` | hostname, os, kernel, arch, model, uptime, load, temp_c, memory, reboot_required, reboot_pkgs, updates, security_updates (counts, null until the first check), disk_free_pct, disk_free and disk_total (bytes), cpu_pct (all cores, null at first), cpus, low_voltage (null if the Pi has no monitor) |
| `problems[]` | current faults: id, text, since (Unix time). Ids: `clock`, `gps`, `pulse`, `pps`, `disagree`, `internet`, `heat`, `disk` |
| `clear[]` | ids known to be fine. An id in neither list is not decided yet, for example just after a restart |

### `GET /api/history.json`, `history-day.json`, `history-week.json` (rewritten every 10 s)
| File | Step | Span |
|---|---|---|
| `history.json` | 10 s | 3 hours |
| `history-day.json` | 2 minutes | 24 hours |
| `history-week.json` | 15 minutes | 7 days |

Each point has `t`, `off` (seconds), `freq` (ppm), `used`, `seen`, `clients`, `temp` (CPU, °C), `cpu` (use over all cores, %) and `mem` (in use, %). In the longer ranges `clients` is the highest value and the others are averages, and `off_min`, `off_max`, `cpu_min` and `cpu_max` give the extremes of the offset and of CPU use. A value is null when it was not known. Time with no record has no point.

### `GET /api/orbits.json` (updated daily)
One key per group: `GPS`, `GLONASS`, `Galileo`, `BeiDou`, `SBAS`, `ISS`. Each has `fetched` (Unix time) and `sats[]`, which are CelesTrak OMM records (`OBJECT_NAME`, `NORAD_CAT_ID`, `EPOCH`, `MEAN_MOTION` and so on). Answers 404 until the first download succeeds.

## Admin API (HTTPS, `/admin/api/`)
Every POST needs a JSON body and an `Origin` header that names this server. Requests after login also need the session cookie and, for changes, the `X-CSRF-Token` header.

| Request | Body | Returns |
|---|---|---|
| `POST login` | `user`, `password`, and optionally `remember` (true for 30 days) | `user`, `csrf`; sets the cookie |
| `GET session` | | `user`, `csrf`, `expires_in` |
| `POST logout` | `{}` | |
| `POST op/<operation>` | `args`, and `password` where marked | see below |

`X-Background: 1` marks polling, which does not extend the session.

| Operation | `args` | Notes |
|---|---|---|
| `config.get` | | sources, refclocks, allow, version, warnings, hand_edited, can_revert, last_restart, firewall |
| `config.set_sources` | `sources`, `version`, `force`? | reloads sources |
| `config.set_refclocks` | `refclocks` (gps_offset, pps_offset), `version`, `force`? | restarts chrony |
| `config.set_allow` | `allow`, `version`, `force`? | restarts chrony |
| `config.restore` | `settings`, `version`, `force`? | replaces sources, offsets and client ranges together, or none of them. May restart chrony |
| `config.revert` | `version`, `force`? | swaps with the previous settings |
| `service.restart` | `service`: `chrony` or `gpsd` | |
| `service.start` | `service`: `chrony` or `gpsd` | |
| `service.stop` | `service`: `chrony` or `gpsd` | password; stays off until started or a reboot |
| `service.status` | | `services[]`: `name`, `active`, `since` (Unix time or null), for chrony, gpsd, nginx and the collector |
| `updates.list` | | packages, jobs, reboot, services, reboot_at |
| `updates.check` | | starts `apt-get update` |
| `updates.changelog` | `package` | must be a pending package |
| `updates.install` | | password; starts the upgrade |
| `job.log` | `job`: `update` or `upgrade`, `offset` | text from that byte offset, running, ok |
| `system.reboot` | `at`? (`HH:MM`) | password; now if `at` is absent |
| `system.cancel_reboot` | | |
| `system.power_off` | | password; the server stays off until its power is reconnected |
| `cert.get` | | the certificate in use, and any waiting request |
| `cert.install` | `certificate` (PEM, with chain), `key`? | password. Without `key`, uses the key from `cert.request` |
| `cert.request` | `key_type`: `ec` or `rsa` | makes a key and a CSR, replacing a waiting one |
| `cert.self_sign` | | password; replaces the certificate and turns automatic renewal off, as `cert.install` does |
| `cert.providers` | | the DNS providers for Let's Encrypt, and their fields |
| `cert.acme_start` | `settings` (`provider`, `fields`: name to value), `agree`: `true` | password. Starts a Let's Encrypt request and returns at once. Follow it with `cert.get`. Replaces the certificate if it succeeds |
| `cert.acme_off` | | deletes the credentials. The certificate stays |
| `alerts.get` | | |
| `alerts.connect` | `token` | Telegram: stores the bot token and makes a code that is valid for 15 minutes |
| `alerts.confirm` | | Telegram: finds the chat that sent the code to the bot, sends a message there and starts alerts |
| `alerts.set_email` | `settings` | sends a test message, and saves the settings only if the mail server accepts it |
| `alerts.test` | `channel`: `telegram` or `email` | sends a test message |
| `alerts.disconnect` | `channel` | deletes the settings, with the token or password, and stops alerts there |
| `account.set_password` | `new` | `password` is the current one. Keeps this session and ends the user's others |
| `audit.list` | `offset` (default 0), `count` (20, 50, 100 or 250; default 50) | newest first |
| `audit.clear` | | **password**. Deletes every entry, then records who did it |

A source is `type` (`server` or `pool`), `address`, and the booleans `enabled`, `nts`, `prefer`, `trust`, `noselect`.

`settings` is the file that the page downloads: `format` (`ntpdash-settings`), `format_version` (1), `saved` (ISO 8601, optional, not checked) and `config` (`sources`, `refclocks`, `allow`). To make one in a script, take those three keys from `config.get`.

Email `settings` are `host`, `port`, `security` (`tls`, `starttls` or `none`), `from`, `to[]` (1 to 5 addresses), and `username` and `password`, which can both be left out. A login needs `tls` or `starttls`.

Errors are `{"code", "message"}`: 400 `invalid`, 401 `unauthenticated` or `denied`, 403 `forbidden`, 409 `conflict` (stale version), `drift` (file edited by hand; repeat with `force`) or `busy`, 422 `rejected` (by chrony's syntax check), 429 `throttled`, 502 `failed` (undone), 503 `unavailable`.

### Responses
Times are Unix seconds unless noted. Operations not listed return `{}`.

| Operation | Fields |
|---|---|
| `config.get`, `config.set_*`, `config.restore`, `config.revert` | `sources[]`, `refclocks` (`gps_offset`, `pps_offset`, seconds), `allow[]`, `version` (send it back with the next change), `warnings[]`, `hand_edited`, `can_revert`, `last_restart` (null if the helper has not restarted chrony since it started), `firewall` (`lan`, `ntp_only[]`, from `site.conf`) |
| `updates.list` | `checked`, `lists_updated`, `packages[]` (`name`, `current`, `new`, `summary`, `security`, `held`), `reboot`, `reboot_reasons[]`, `services[]` (need a restart), `jobs.update` and `jobs.upgrade` (`running`, `id`, `ok`), `reboot_at` (null if none). Before the first check, only `checked` (null), `packages`, `jobs` and `reboot_at` |
| `updates.changelog` | `text` (first 32 KB), `ok`. If `ok` is false, `text` says why there is no changelog |
| `job.log` | `running`, `id` (changes with each run), `ok` (null while running or if never run), `text` (32 KB at most), `offset` (send it with the next call), `size` |
| `system.reboot`, `system.cancel_reboot` | `reboot_at` |
| `cert.*` | `subject`, `issuer`, `self_signed`, `from` and `until` (Unix time), `fingerprint` (SHA-256), `names[]`, `missing[]` (server names not covered), `wanted[]`, `chain` (count), `pem`, `csr` (null if none), `acme`: `on` (renews itself), `running`, `names[]`, `provider`, `renews` (Unix time), `last` (`time`, `error`, `detail`; null if none). Never a private key or credentials |
| `cert.providers` | `providers`: code to `name`, `url`, `hint`, `fields[]` (`name`, `about`, `kind`: `secret`, `text` or `file`, `extra` if optional) |
| `alerts.get`, `alerts.connect`, `alerts.confirm`, `alerts.set_email`, `alerts.disconnect` | `telegram`: `connected`, `bot`, `to` (name of the chat), `pending` (`code`, `expires`; null if none), `last` (`time`, `error`; null if nothing was sent). `email`: `connected`, `settings` (as below, without the password), `last`. Never the token or password |
| `audit.list` | `total`, `size` (bytes, with the old files), `disk_free` and `disk_total` (bytes), and `entries[]`: `time` (UTC, ISO 8601), `user`, `addr`, `op`, `result` (`ok`, `error` or `refused: ...`), `detail` |

### Limits
- Certificates: PEM, at most 8 in the chain and 20,000 characters. Keys: PEM without a passphrase, at most 10,000 characters. The certificate must be in date, match the key and list at least one of the server's names.
- Sources: 1 to 32, at least one enabled. Client ranges: 1 to 16, private IPv4. GPS offset within ±1 s, PPS within ±0.1 s.
- Passwords: 12 to 256 characters.
- Request body 32 KB. Login attempts and session lengths: [SECURITY.md](SECURITY.md#admin-interface).
- There are no API tokens. A script logs in with a user name and password, like a browser. The API has no version number and can change with the page.

### Example
Standard-library Python. If the certificate is self-signed, get it once: `ssh ntp cat /etc/nginx/ntpdash/cert.pem > cert.pem`.

```python
import getpass, http.cookiejar, json, ssl, urllib.request

HOST = "https://ntp.example.com"
opener = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile="cert.pem")),
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
csrf = ""

def post(path, body):
    headers = {"Origin": HOST, "Content-Type": "application/json", "X-CSRF-Token": csrf}
    with opener.open(urllib.request.Request(f"{HOST}/admin/api/{path}", json.dumps(body).encode(), headers)) as r:
        return json.load(r)

csrf = post("login", {"user": input("User: "), "password": getpass.getpass()})["csrf"]
config = post("op/config.get", {"args": {}})
print(json.dumps(config, indent=2))
# A change sends back the version it was based on:
# post("op/config.set_sources", {"args": {"sources": config["sources"], "version": config["version"]}})
post("logout", {})
```
