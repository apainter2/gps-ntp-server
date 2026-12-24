# Build from scratch

Commands run on the admin machine unless a step says otherwise. The names and addresses are examples: use your own. `ssh ntp` needs this entry in `~/.ssh/config`:

```
Host ntp
    HostName 10.0.0.11
    User operator
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
```

## 1. Flash the SD card
In Raspberry Pi Imager choose Raspberry Pi 3 and **Raspberry Pi OS Lite (64-bit)**. Set hostname `ntp`, user `operator`, your timezone, SSH with public-key authentication, no Wi-Fi. Boot on Ethernet.

If this address belonged to another card before, SSH refuses to connect because the host key has changed. Remove the old key with `ssh-keygen -R 10.0.0.11`.

If a script or another person will do the next steps over SSH, set up [passwordless sudo](#optional-passwordless-sudo-on-the-pi) now. You can undo it at the end.

## 2. Packages (on the Pi)
```bash
sudo apt update
sudo apt install gpsd gpsd-clients pps-tools chrony i2c-tools htop unattended-upgrades needrestart nginx-light rsync
```
This takes about 10 minutes on a Pi 3 B+. Installing `chrony` removes `systemd-timesyncd`, so there is no need to turn that off.

## 3. Configuration files
Enter your names, addresses and networks in `site.conf`:
```bash
cp site.example.conf site.conf
```
`site.conf` is not kept in Git, so store a copy of it somewhere safe.

Two files contain placeholders, such as `@LAN@`. Fill them in, and copy the results instead of the originals:
```bash
python3 deploy/render.py site.conf config/pi/etc/nftables.conf > nftables.local.conf
python3 deploy/render.py site.conf config/pi/etc/chrony/conf.d/ntpdash.conf > ntpdash.local.conf
```
Copy the files under `config/pi/` to the same paths on the Pi (root owned, mode 644), with these exceptions:
- `etc/nftables.conf` and `etc/chrony/conf.d/ntpdash.conf`: copy the files that you made above.
- `boot/firmware/config.txt`: do not overwrite. Append the block under `# NTP/GPS server`.
- `boot/firmware/cmdline.txt` is not included, because it holds the partition ID of one card. In the file on your Pi, only remove `console=serial0,115200`.

Reboot.

## 4. Static address (on the Pi)
```bash
sudo nmcli con mod "Wired connection 1" ipv4.method manual ipv4.addresses 10.0.0.11/24 ipv4.gateway 10.0.0.1 ipv4.dns "10.0.0.1 1.1.1.1"
sudo reboot
```

## 5. Services (on the Pi)
A mistake in the firewall rules can lock you out of SSH. So first set a timer that removes the rules after 150 seconds:
```bash
sudo systemd-run --on-active=150 --unit=fw-rollback nft flush ruleset
```
Then start the services:
```bash
sudo systemctl enable --now gpsd chrony nftables
```
Open a second SSH session. If it works, cancel the timer:
```bash
sudo systemctl stop fw-rollback.timer
```
If it does not work, wait for the timer, then correct `LAN` in `site.conf` and repeat step 3 for `etc/nftables.conf`.

## 6. Dashboard and admin interface
```bash
./deploy/deploy.sh ntp
```
It asks for the password that you use for `sudo` on the Pi, unless you set up [passwordless sudo](#optional-passwordless-sudo-on-the-pi).

This copies `site.conf` to `/etc/ntpdash/`, installs Flask and gunicorn, creates the `ntpdash-web`, `ntpdash-orbits`, `ntpdash-alert` and `ntpdash-acme` users, downloads lego from GitHub, creates the certificate, downloads satellite orbits, reads the chrony files into `/var/lib/ntpdash/config.json`, and restarts chrony once. It prints the certificate fingerprint.

Create an admin user (asks for a password of 12 characters or more):
```bash
ssh -t ntp sudo ntpdash-passwd <name>
```
Open https://10.0.0.11/admin/. You can replace the certificate on the Certificate page and set up Telegram or email on the Alerts page. The browser warns about the self-signed certificate: compare the fingerprint, then accept or import it.

## 7. Verify
Follow [OPERATIONS.md](OPERATIONS.md#verify).

## Optional: passwordless sudo (on the Pi)
Only `deploy.sh` benefits from this. The server, dashboard and admin site do not need it. Use it if you want to deploy without typing a password, for example from a script. **Anyone who gets your SSH key then has root on the Pi.**
```bash
echo "operator ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/010_operator-nopasswd
sudo chmod 440 /etc/sudoers.d/010_operator-nopasswd && sudo visudo -c
```

To undo it, delete that file.
