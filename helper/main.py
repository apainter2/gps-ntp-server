#!/usr/bin/env python3
"""ntpdash-helper: root service behind the admin page. See docs/admin-design.md."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from ntpdash_helper.server import main  # noqa: E402

main()
