"""Load the protected deployment environment without putting credentials in argv."""

import os
import sys
from pathlib import Path

for line in Path("/etc/careeragent/app.env").read_text().splitlines():
    if line and not line.startswith("#"):
        key, value = line.split("=", 1)
        os.environ[key] = value
os.chdir("/opt/careeragent/current/backend")
os.environ["PYTHONPATH"] = os.getcwd()
os.execv(
    "/opt/careeragent/venv/bin/python",
    ["/opt/careeragent/venv/bin/python", *sys.argv[1:]],
)
