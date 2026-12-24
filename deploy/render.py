#!/usr/bin/env python3
"""Fill in a template with the values from site.conf, and print the result.
  render.py SITE_CONF TEMPLATE
  render.py SITE_CONF            only check SITE_CONF"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "helper"))
from ntpdash_helper import siteconf  # noqa: E402

if len(sys.argv) not in (2, 3):
    sys.exit(__doc__)
site = siteconf.load(sys.argv[1])
if len(sys.argv) == 3:
    with open(sys.argv[2]) as fh:
        sys.stdout.write(siteconf.render(fh.read(), site))
