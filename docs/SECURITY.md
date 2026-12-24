# Security design

To report a problem, see the [security policy](../SECURITY.md).

## Inbound
| Port | Service | Allowed from |
|---|---|---|
| 22/tcp | SSH, keys only | `LAN` |
| 123/udp | NTP | `LAN` and `NTP_ONLY` |
| 80/tcp | Redirect to HTTPS only | `LAN` |
| 443/tcp | Dashboard, and admin site with login | `LAN` |

`LAN` and `NTP_ONLY` are set in [site.conf](CONFIGURATION.md#siteconf). Everything else is dropped. gpsd listens on localhost only.

## Outbound
NTP to the internet sources, DNS (including reverse lookups of client addresses), package updates, one daily HTTPS download from celestrak.org, if alerts are set up, HTTPS to api.telegram.org and SMTP to your mail server, and, if Let's Encrypt is set up, HTTPS to Let's Encrypt and your DNS provider and DNS over HTTPS to 1.1.1.1 and 8.8.8.8. Deploying downloads lego from GitHub when its version changes.

The download sends no details about this server except its public IP address. It runs as its own user, without root, and keeps only the orbit fields it expects.

**Alerts by Telegram and email**
- Sent by the user `ntpdash-alert`, without root. The root helper still has no network access.
- The bot token and the mail password are stored readable by root only. systemd hands them to the sender, and they are never logged, audited or shown again. Error messages are fixed text, because the token is part of every Telegram address and mail servers can repeat what they were sent.
- A mail password is sent only over TLS or STARTTLS, with the server's certificate checked. If the server does not offer STARTTLS, sending stops before the login.
- Anyone can message a bot, so setup accepts only the chat that sends a random 8-digit code within 15 minutes.
- The bot answers only the connected chat and ignores everyone else. It can read the dashboard's status file and pause its own messages, and has no way to change the server. Reboots, restarts, updates and settings are left out on purpose: on the admin page they need a login, but in Telegram an unlocked phone would be enough. Answers leave out this server's address, client addresses and the location.
- Telegram and email providers can read the messages. The text names the fault and any internet time source involved, never this server's address or location. Email headers can still show your public IP address, as with any mail program.
- The helper treats the sender's result files as untrusted.
- If the token leaks, someone else could send messages as the bot. Revoke it in BotFather and connect again.

**Let's Encrypt**
- Requests are sent by the user `ntpdash-acme`, without root. The private key stays with root and is new at every renewal.
- The DNS provider's credentials are stored readable by root only, and are never audited or shown again. They are cut out of error messages, also when encoded, before those reach the page or the journal. Credentials that did not work are deleted.
- **Give the token as little power as possible.** Anyone who takes over the Pi as root can use it to change the domain's DNS. For Cloudflare, use a token for one domain, not the Global API Key, which the page refuses in the token field.
- Only the settings that lego documents for the chosen provider can be sent. Its options to run a program or to read files on the server are left out.
- lego is the official build, pinned by version and SHA-256 in `deploy/install.sh`, because Debian's package lacks Cloudflare and 30 other providers. **apt does not update it.** Raise the version there from time to time.
- The certificate's name appears in public certificate logs.

## Dashboard
- Read-only: static files and JSON, no application server behind it.
- Also restricted in nginx; Content-Security-Policy, `nosniff`, frame denial.
- Server text is inserted with `textContent`.
- **Separation from the admin site.** Both use the same address, so a flaw in the third-party globe script could otherwise use an open admin session. Its policy lets it connect only to `/api/`, forbids frames and forms, and the admin pages cut any link to a window that opened them. Checked in Chrome with a live admin session: requests were blocked and the window was cut off. The admin pages load no third-party code.
- The page has no login. Anyone on the LAN can see client addresses and names, the server's approximate location, and how many updates are pending.

## Admin interface
- **Separation:** the web process has no root, no sudo and no network. The root helper accepts only a fixed list of operations, from that one user, over a local socket.
- **Login:** separate password, scrypt (N=2^15, r=8, p=3), about 1 s per attempt on the Pi. No default user: login is disabled until `ntpdash-passwd` is run.
- **Sessions:** 15 minutes idle, 8 hours at most, held in helper memory. With "Remember me", 30 days from the login, with no idle limit. Those are also kept in `/var/lib/ntpdash/sessions.json` (root only, token stored as a hash), so they last through restarts. Anyone who can use a remembered browser can change time sources, client networks and alerts without a password. To end them, log out, change the password or run `sudo ntpdash-passwd <name>`. Cookie is `Secure`, `HttpOnly`, `SameSite=Strict`, `__Host-`.
- **Guessing:** nginx allows 10 login requests a minute per address. The helper blocks an address after 5 failures in 15 minutes, and everyone after 20, for 30 s rising to 15 minutes. A LAN device can therefore block admin logins for a while. Open sessions and SSH still work.
- **Requests:** exact `Origin` check, CSRF token, JSON only, unknown host names dropped, strict CSP.
- **Password again** for installing updates, rebooting, powering off, stopping a service, replacing the certificate and changing the password. Wrong attempts count towards the same limits as logins.
- **Changing the password** ends the user's other sessions. Users can change only their own.
- **Certificate keys** are stored readable by root only, never sent back, logged or put on a command line. A requested certificate's key never leaves the Pi. An uploaded key crosses the network once, over HTTPS.
- **Settings files** hold sources, offsets and client ranges only. They contain no passwords or keys, but they do show your network ranges.
- **Audit log** of logins and changes, without passwords or tokens, kept for two years. An admin can clear it with their password. The new log then starts with who cleared it and how many entries were deleted. The system journal also has a copy of each entry until its own rotation, and clearing does not touch that.

Limits:
- The default certificate is self-signed. Compare the fingerprint the first time, or someone on the LAN could impersonate the page. A certificate from an authority that your devices trust avoids this.
- There is no HSTS header, because it would make an expired or replaced self-signed certificate impossible to click through.
- The helper sandbox limits mistakes, but a root process that can start units could escape it. The operation list is the real boundary.
- `MemoryMax` in the units has no effect: this kernel runs without the memory cgroup.

## Collector sandbox
`_chrony` user, writes only to `/run/ntpdash` and its history folder, `ProtectSystem=strict`, `ProtectHome`, `NoNewPrivileges`, no capabilities.

## Repository rules
Never commit passwords, private keys, host keys, password hashes, raw host backups or `site.conf`. Screenshots come from the demonstration server only: a real one shows client names and addresses, and the sky view gives away the approximate position. `scripts/check_privacy.py` looks for mistakes, but cannot read images.

## Accepted risk
The optional [passwordless sudo](BUILD.md#optional-passwordless-sudo-on-the-pi) gives root to anyone who holds the SSH key. Without it, they also need the password of the Linux user.
