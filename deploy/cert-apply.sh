#!/bin/bash
# Load the certificate in /etc/nginx/ntpdash and confirm that nginx serves it.
set -u
nginx -t || exit 1
systemctl reload nginx || exit 1
want=$(openssl x509 -in /etc/nginx/ntpdash/cert.pem -noout -fingerprint -sha256) || exit 1
for _ in 1 2 3 4 5 6 7 8 9 10; do
  got=$(timeout 5 openssl s_client -noservername -connect 127.0.0.1:443 </dev/null 2>/dev/null | openssl x509 -noout -fingerprint -sha256 2>/dev/null)
  [[ $got == "$want" ]] && exit 0
  sleep 0.5
done
echo "nginx is not serving the new certificate" >&2
exit 1
