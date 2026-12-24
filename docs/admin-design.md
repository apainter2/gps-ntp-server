# Admin interface: privileged helper and login design

Status: built and deployed 2026-12-22. Installing updates from the page has been used for one small update; see [OPERATIONS.md](OPERATIONS.md#not-yet-verified).

Changes made while building:
- Login delay counts per address and overall, not per user, so one device's failures do not immediately lock out an admin elsewhere.
- A source that chrony does not list gives a warning, not a rollback. Otherwise an internet outage or a dead name would block every edit.
- An hourly `ntpdash-check.timer` was added. It records pending updates and reboot state for both pages.
- The changelog is fetched by its own unprivileged unit, because the helper has no network access.

## 1. Shape

```
browser --HTTPS 443--> nginx --unix socket--> ntpdash-admin --unix socket--> ntpdash-helper --> chrony, apt, reboot
                       (www-data)             (ntpdash-web,                  (root, fixed
                                               no network)                    operations only)
```

| Part | Runs as | Can do |
|---|---|---|
| nginx | www-data | TLS, LAN-only filter, login rate limit |
| `ntpdash-admin` | new user `ntpdash-web` | Turns HTTP into helper requests. No root, no sudo, no IP sockets |
| `ntpdash-helper` | root, sandboxed | Checks the login and runs a fixed list of operations |
| job units | root | One fixed command each: apt update, apt upgrade, needrestart check |
| collector (existing) | `_chrony` | Unchanged, read-only |

**Main decision: the helper owns the login, not the web process.** Every request to the helper carries the session token, and the helper checks it. If the web process is compromised, it cannot read the password hash or act while no admin is logged in. It could still misuse a session or a password that passes through it during the attack.

The web process uses Flask and gunicorn from Debian, so `apt` keeps them patched. The helper uses only the Python standard library.

## 2. Privileged helper

### Protocol
- Socket `/run/ntpdash-helper.sock`, `root:ntpdash-web`, mode 0660. The helper also checks the caller's UID with `SO_PEERCRED`.
- One JSON object per connection, 64 KB maximum, with a read timeout.
- The operation name is looked up in a fixed table. Unknown operations, unknown keys and wrong types are rejected.
- Commands are fixed argument lists with absolute paths and a clean environment. There is no shell.

### Operations

| Operation | Effect | Password again? |
|---|---|---|
| `login`, `logout`, `session` | See section 3 | |
| `config.get` | Current sources, refclocks, client ranges | |
| `config.set_sources` | Write sources, then `chronyc reload sources` | |
| `config.set_refclocks` | GPS and PPS offsets, then restart chrony | |
| `config.set_allow` | Client ranges, then restart chrony | |
| `config.restore` | Replace all three from a settings file | |
| `config.revert` | Restore the previous version | |
| `service.restart` | `chrony` or `gpsd` only | |
| `service.start` | `chrony` or `gpsd` only | |
| `service.stop` | `chrony` or `gpsd` only. gpsd's socket stops too, or it would start gpsd again | Yes |
| `service.status` | Fixed list of four services, read only | |
| `updates.list`, `updates.check`, `updates.changelog` | List, refresh, show details | |
| `updates.install` | Start the upgrade job | Yes |
| `job.log` | Read a job log from a byte offset | |
| `system.reboot` | Now, or at a time in the next 24 hours; also cancel | Yes, except cancel |
| `system.power_off` | Now. Refused while an upgrade job runs | Yes |
| `alerts.get`, `alerts.connect`, `alerts.confirm`, `alerts.set_email`, `alerts.test`, `alerts.disconnect` | Telegram and email alerts | |
| `account.set_password` | Change your own password | Yes, the current one |
| `audit.list` | A page of audit entries | |
| `audit.clear` | Delete the audit log | Password |
| `cert.get` | The certificate in use, and any waiting request | |
| `cert.request` | Make a key and a signing request | |
| `cert.install`, `cert.self_sign` | Replace the certificate | Yes |
| `cert.providers` | DNS providers for Let's Encrypt | |
| `cert.acme_start` | Get a Let's Encrypt certificate and renew it from then on | Yes |
| `cert.acme_off` | Stop renewing and delete the credentials | |

### Input rules
- Source address: an IP parsed by `ipaddress`, or a strict hostname (letters, digits, hyphens, dots). Whitespace, newlines and a leading `-` are rejected.
- Source type: `server` or `pool`. Flags: `nts`, `prefer`, `trust`, `noselect`, enabled. Maximum 32 sources.
- Offsets: numbers only, GPS within ±1 s and PPS within ±0.1 s. Device paths are fixed.
- Client ranges: private IPv4 networks only. The firewall admits `LAN` and `NTP_ONLY` from `site.conf` to port 123, so the page warns about any range outside them. Change `/etc/nftables.conf` whenever they change. The helper never edits the firewall.
- Changelog: the package must be in the current upgradable list.
- A settings file is data, not config text. Every value passes the same rules, and one bad value refuses the whole file.
- There is no free-form config text anywhere.

### Applying a chrony change
1. Take a lock, validate, and render the files.
2. Check syntax with `chronyd -p` on a temporary file. Source lines go into that file too, because `-p` does not read `sourcedir` files.
3. Replace the live files atomically.
4. Reload or restart, then confirm chronyd answers and has its GPS and PPS clocks. Sources it does not list give a warning.
5. If any step fails, restore the previous files and report the error. If it works, keep the old settings for revert.
6. If the clock is not synchronised three minutes after a restart, the page offers a one-click revert.

The page warns below four enabled upstreams. The helper refuses a configuration with no enabled upstream.

### File ownership
- `/var/lib/ntpdash/config.json` is the source of truth. It also remembers disabled sources.
- The helper writes only `/etc/chrony/sources.d/ntpdash.sources` and `/etc/chrony/conf.d/ntpdash.conf`.
- One-time migration: import `upstream.sources`, and move the two `refclock` lines and the `allow` line out of `chrony.conf`. The originals are backed up on the Pi first.
- If someone edits an app-owned file by hand, the helper detects it and refuses to overwrite it until the admin confirms.

### Updates and reboot
- Upgrades run in their own systemd unit, so they survive a restart of the web process or helper. The browser polls the log.
- Command: `apt-get -y --with-new-pkgs upgrade`, keeping existing config files and waiting for the apt lock. Plain `upgrade`, as in the plan, would hold back a Raspberry Pi kernel update that arrives as a new package name. This form still never removes packages.
- Reboot is refused while an upgrade job runs.
- "Reboot needed" uses `needrestart -b` as well as `/var/run/reboot-required`.
- The public status page shows only the number of updates, not the package names.
- `apt-daily.timer` already refreshes package lists daily and `unattended-upgrades` is already on for Debian packages. `ntpdash-check.timer` only reads the result. Raspberry Pi packages, including the kernel, are not covered by it and need the Install button.

### Sandbox
The helper gets `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, `NoNewPrivileges`, no IP sockets, and write access only to its own state, its log, the chrony directories, the certificate directory `/etc/nginx/ntpdash` and `/run`. This limits mistakes. It is not a complete barrier, because a root process that can start systemd units could get around it. The real boundary is the small operation table.

## 3. Login

### Account
- A separate admin password, not the password of the Linux user. That account can use sudo, so its password should never pass through a web page.
- Set over SSH with `sudo ntpdash-passwd <name>`. There is no default password and no web setup page. Until it is run, login is disabled. A logged-in user can then change their own password on the page.
- Minimum 12 characters. The same command resets a forgotten password.
- Named users are supported, so the audit log can say who acted.
- Stored in `/var/lib/ntpdash/users.json`, root-only, as scrypt (N=2^15, r=8, p=3, random salt). At p=1 this took 0.36 s on the Pi, so expect about 1 s per login. Only one hash runs at a time, which caps memory at about 32 MB.

### Session
- 256-bit random token. The helper keeps only its SHA-256, in memory. Restarting the helper logs everyone out, except sessions with "Remember me", which are also in a root-only file.
- Cookie: `__Host-ntpdash`, `Secure`, `HttpOnly`, `SameSite=Strict`.
- Ends after 15 minutes idle or 8 hours in total. Background polling does not count as activity. With "Remember me" it ends 30 days after the login, and the cookie lasts as long. Without it, the cookie goes when the browser closes.
- Changing a password over SSH ends all of that user's sessions. Changing it on the page keeps the session that made the change.

### Attack handling
- **Guessing:** nginx limits login requests per address. The helper adds a growing delay per address and overall, up to 15 minutes. SSH access is unaffected. Errors do not reveal whether a user exists.
- **CSRF:** a per-session token in a header, an exact `Origin` check and JSON-only bodies, on top of `SameSite=Strict`.
- **XSS:** all text is inserted with `textContent`, under a strict CSP with no inline script or style.
- **DNS rebinding:** nginx answers on 443 only for the known names and address.

### HTTPS
- **Changed 2026-12-22:** the dashboard moved to port 443 and port 80 only redirects. The first design kept the dashboard's third-party globe script on port 80, as a separate origin. Response headers now provide that separation ([SECURITY.md](SECURITY.md#dashboard)).
- **Added 2026-12-22:** the Certificate page (`cert.*` operations). The helper checks an upload with openssl, then `ntpdash-cert-apply` reloads nginx and compares the certificate it serves. The helper has no network access, so that check runs in its own unit. If it fails, the old files are restored.
- **Added 2026-12-23:** Let's Encrypt by DNS challenge ([ARCHITECTURE.md](ARCHITECTURE.md#admin-path)). lego was chosen over certbot, which needs one plugin per provider. One lego binary covers 246, and its built-in help gives the fields for the form.
- A self-signed certificate for the `NAME` and `ADDRESS` in `site.conf`. Trust it once per admin device. There is no CA key to protect.
- Port 443 is already open to the LAN in nftables.

### Audit log
`/var/log/ntpdash/audit.log` plus the journal: time, user, address, operation, result, and before/after values for config changes. Passwords and tokens are never logged. A failed login with an unknown username is logged as "unknown", in case someone typed a password there.

## 4. Issue found and fixed: upstreams could not outvote GPS

The plan keeps internet sources so that chrony can reject a bad GPS. The live server did not do that.

`chronyc selectdata` shows that chrony gave GPS, PPS and Cloudflare the `trust` and `require` options automatically. This is its default behaviour (`authselectmode mix`) when only some sources use NTS. The ten other upstreams are reachable but shown as `?`, in state `T`: not selectable, because they do not fully agree with the trusted sources.

Fix: add `authselectmode ignore` to the app-owned config. All sources then vote equally, and PPS stays preferred. The cost is that Cloudflare's authenticated time no longer outranks unauthenticated sources. After the change, `selectdata` shows every responding upstream as selectable.

GPS also read about 44 ms off PPS with its 0.105 s offset. It was tuned to 0.150 s on 2026-12-22.

## 5. Scope

Not included: two-factor login, firewall editing and changing `unattended-upgrades` settings. CelesTrak orbits are not part of the admin interface; they were added to the dashboard separately ([ARCHITECTURE.md](ARCHITECTURE.md#satellite-tracking)).
