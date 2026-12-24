#!/bin/bash
# Runs as root on the Pi, from a staging copy. Called by deploy.sh.
set -euo pipefail
S=$1
render() { python3 -I -B "$S/deploy/render.py" "$S/site.conf" "$@"; }
render  # stops here, before any change, if site.conf is wrong
for f in deploy/ntpdash.nginx deploy/systemd/ntpdash-admin.service; do
  render "$S/$f" > "$S/rendered"
  mv "$S/rendered" "$S/$f"
done
missing=()
for p in python3-flask gunicorn python3-apt needrestart nginx-light curl; do
  dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'ok installed' || missing+=("$p")
done
if ((${#missing[@]})); then
  DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y --no-upgrade --no-install-recommends "${missing[@]}"
fi
for u in ntpdash-web ntpdash-orbits ntpdash-alert ntpdash-acme; do
  getent passwd "$u" >/dev/null || \
    useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$u"
done

# Root runs this code, so only root may write it
rsync -a --delete --chown=root:root --chmod=D755,F644 "$S"/{collector,static,admin-static,helper,web,orbits,alerts,acme} /opt/ntpdash/
chown root:root /opt/ntpdash; chmod 755 /opt/ntpdash
install -m755 "$S/deploy/ntpdash-passwd" /usr/local/sbin/ntpdash-passwd
install -m755 "$S"/deploy/{gps-stationary,cert-apply}.sh /opt/ntpdash/
install -m644 "$S"/deploy/systemd/* /etc/systemd/system/
install -m644 "$S/deploy/ntpdash.logrotate" /etc/logrotate.d/ntpdash
# lego asks Let's Encrypt for certificates. Debian's package lacks Cloudflare and other DNS providers.
# To update it, change these two lines and run acme/make_providers.py
LEGO=5.10.3
SUM=0332bfe7917da3799c1d0e0cba9e4720bdcb757cd7bd2d25495580079be42999  # lego_5.10.3_checksums.txt, linux_arm64
if [[ $(/opt/ntpdash/bin/lego --version 2>/dev/null) != "lego version $LEGO "* ]]; then
  T=$(mktemp -d)
  if curl -sSLf --max-time 120 -o "$T/lego.tgz" "https://github.com/go-acme/lego/releases/download/v$LEGO/lego_v${LEGO}_linux_arm64.tar.gz" &&
     echo "$SUM  $T/lego.tgz" | sha256sum -c --quiet; then
    tar xzf "$T/lego.tgz" -C "$T" --no-same-owner lego
    install -D -m755 -o root -g root "$T/lego" /opt/ntpdash/bin/lego
  else
    echo "lego was not installed, so Let's Encrypt certificates cannot be requested. Everything else works."
  fi
  rm -rf "$T"
fi
install -d -m700 /var/lib/ntpdash /var/lib/ntpdash/jobs
install -d -m750 /var/log/ntpdash
install -d -m755 /etc/ntpdash
install -m644 "$S/site.conf" /etc/ntpdash/site.conf
systemctl daemon-reload

python3 -I -B /opt/ntpdash/helper/migrate.py

python3 -I -B /opt/ntpdash/helper/makecert.py
install -m644 "$S/deploy/ntpdash-proxy.conf" /etc/nginx/ntpdash/proxy.conf
install -m644 "$S/deploy/ntpdash.nginx" /etc/nginx/sites-available/ntpdash
ln -sf /etc/nginx/sites-available/ntpdash /etc/nginx/sites-enabled/ntpdash
# ntpdash-admin was a separate site before the dashboard moved to HTTPS
rm -f /etc/nginx/sites-enabled/default /etc/nginx/sites-enabled/ntpdash-admin /etc/nginx/sites-available/ntpdash-admin

systemctl enable --now ntpdash-helper.socket ntpdash-admin.socket ntpdash-check.timer ntpdash-orbits.timer ntpdash-cert-renew.timer
systemctl enable ntpdash-collector ntpdash-gps-mode ntpdash-alert@telegram ntpdash-alert@email
systemctl restart ntpdash-gps-mode || true  # restart, so that a changed script takes effect
systemctl is-active -q ntpdash-gps-mode || echo "The receiver is not in stationary mode. See: journalctl -u ntpdash-gps-mode"
systemctl restart ntpdash-helper.service ntpdash-admin.service ntpdash-collector.service
systemctl restart ntpdash-alert@telegram.service ntpdash-alert@email.service  # each is skipped until it is set up
systemctl start ntpdash-check.service
systemctl start ntpdash-orbits.service || echo "Some orbits were not downloaded. The dashboard works without them."
nginx -t
systemctl enable nginx
systemctl reload-or-restart nginx
systemctl is-active chrony ntpdash-collector ntpdash-helper ntpdash-admin nginx
