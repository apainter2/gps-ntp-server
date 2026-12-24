#!/usr/bin/env python3
"""Get a Let's Encrypt certificate that the admin page asked for, or renew the one in use if it is time.
Root, started by ntpdash-cert-renew.service."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from ntpdash_helper.acme import Acme  # noqa: E402
from ntpdash_helper.certs import Certs, facts  # noqa: E402
from ntpdash_helper.chronyconf import ApplyError  # noqa: E402
from ntpdash_helper.ops import Audit  # noqa: E402
from ntpdash_helper.validate import Invalid  # noqa: E402

os.umask(0o077)
audit = Audit()
try:
    info = Acme(Certs()).work()
except (ApplyError, Invalid) as e:
    audit.write("system", "-", "cert.acme_issue", f"refused: {e}")
    sys.exit(1)
except Exception:
    audit.write("system", "-", "cert.acme_issue", "error")
    raise
if info:
    audit.write("system", "-", "cert.acme_issue", "ok", {"certificate": facts(info)})
else:
    print("Nothing to do.")
