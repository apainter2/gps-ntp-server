#!/usr/bin/env python3
"""Root command line for the HTTPS certificate. Use it if the admin page cannot be reached.
  makecert.py          create a self-signed certificate if there is none
  makecert.py --renew  replace the certificate with a new self-signed one"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from ntpdash_helper.acme import Acme  # noqa: E402
from ntpdash_helper.certs import Certs  # noqa: E402

os.umask(0o077)
c = Certs()
if sys.argv[1:] == ["--renew"]:
    c.self_sign()
    Acme(c).off()
elif sys.argv[1:]:
    sys.exit(__doc__)
elif not c.first_time():
    print("There is already a certificate.")
info = c.info(f"{c.live}/cert.pem")
print("SHA-256 fingerprint:", info["fingerprint"])
