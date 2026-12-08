"""Root-only paired backup. Stop only this project's previously active writers."""

import fcntl
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True)


def main():
    if os.geteuid() != 0:
        raise SystemExit("Run the backup as root")
    base = Path("/var/backups/careeragent/daily")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open("/var/lib/careeragent/backup.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        units = [
            "careeragent-api",
            "careeragent-worker",
            "careeragent-ingestion",
            "careeragent-scheduler",
        ]
        active = [
            unit
            for unit in units
            if subprocess.run(
                ["systemctl", "is-active", "--quiet", unit], check=False
            ).returncode
            == 0
        ]
        target = base / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target.mkdir(mode=0o700)
        try:
            if active:
                command("systemctl", "stop", *active)
            command(
                "docker",
                "exec",
                "careeragent-server-postgres-1",
                "pg_dump",
                "-U",
                "careeragent",
                "-d",
                "careeragent",
                "-Fc",
                "--no-owner",
                "--no-acl",
                "-f",
                "/tmp/paired-backup.dump",
            )
            command(
                "docker",
                "cp",
                "careeragent-server-postgres-1:/tmp/paired-backup.dump",
                str(target / "database.dump"),
            )
            shutil.copytree("/etc/careeragent", target / "configuration")
            command(
                "/opt/careeragent/venv/bin/python",
                "/opt/careeragent/env-run.py",
                "-m",
                "app.object_backup",
                "backup",
                str(target / "objects"),
            )
            (target / "COMPLETE").write_text(
                str(Path("/opt/careeragent/current").resolve())
            )
            os.chmod(target / "database.dump", 0o600)
        finally:
            if active:
                command("systemctl", "start", *active)
        completed = sorted(
            p for p in base.iterdir() if p.is_dir() and (p / "COMPLETE").exists()
        )
        for old in completed[:-30]:
            if old.resolve().parent != base.resolve():
                raise RuntimeError("Backup retention path escaped its root")
            shutil.rmtree(old)
        print("paired_backup_complete", target.name)


if __name__ == "__main__":
    main()
