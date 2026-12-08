"""Publish CareerAgent after a paired backup. Run as root; see SERVER_DEPLOYMENT.md."""

import argparse
import fcntl
import json
import os
import shutil
import subprocess
import tarfile
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path("/opt/careeragent")
ENV_FILE = Path("/etc/careeragent/app.env")
UNITS = ["careeragent-api", "careeragent-worker", "careeragent-ingestion", "careeragent-scheduler"]
MODEL_KEYS = {
    "LLM_API_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL_ID",
    "LLM_INPUT_USD_PER_MILLION",
    "LLM_OUTPUT_USD_PER_MILLION",
    "LLM_TIMEOUT_SECONDS",
    "LLM_MAX_ATTEMPTS",
    "RESUME_MODEL_TIMEOUT_SECONDS",
}


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def switch(release):
    pending = ROOT / "current.profile.pending"
    if pending.is_symlink():
        pending.unlink()
    pending.symlink_to(release)
    os.replace(pending, ROOT / "current")


def ready():
    for _ in range(40):
        try:
            with urllib.request.urlopen(
                "http://127.0.0.1:18694/health/ready", timeout=2
            ) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(1)
    raise RuntimeError("API did not become ready")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--web", type=Path, required=True)
    parser.add_argument("--model-config", type=Path)
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Run as root")
    run("systemctl", "start", "careeragent-backup.service")
    with (
        open("/opt/project-backups/sync.lock", "a") as sync_lock,
        open("/var/lib/careeragent/backup.lock", "a") as data_lock,
    ):
        fcntl.flock(sync_lock, fcntl.LOCK_EX)
        fcntl.flock(data_lock, fcntl.LOCK_EX)
        previous = (ROOT / "current").resolve()
        assert previous.is_relative_to(ROOT / "releases")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        release = ROOT / "releases" / ("profile-resume-" + stamp)
        release.mkdir(mode=0o755)
        for path in [args.source, args.web]:
            with tarfile.open(path) as archive:
                for item in archive.getmembers():
                    assert (release / item.name).resolve().is_relative_to(release)
                    assert item.isfile() or item.isdir()
                archive.extractall(release, filter="data")
        for asset in (previous / "frontend/dist/assets").iterdir():
            destination = release / "frontend/dist/assets" / asset.name
            if asset.is_file() and not destination.exists():
                shutil.copy2(asset, destination)
        saved = Path("/var/backups/careeragent") / ("before-profile-resume-" + stamp)
        saved.mkdir(mode=0o700)
        shutil.copy2(ENV_FILE, saved / "app.env")
        (saved / "previous-release.txt").write_text(str(previous) + "\n")
        current = dict(
            line.split("=", 1)
            for line in ENV_FILE.read_text().splitlines()
            if line and not line.startswith("#")
        )
        if args.model_config:
            updates = json.loads(args.model_config.read_text())
            assert set(updates) <= MODEL_KEYS and "LLM_API_KEY" in updates
            for key, value in updates.items():
                assert isinstance(value, str) and "\n" not in value and "\r" not in value
                current[key] = value
        env = {**os.environ, **current, "PYTHONPATH": str(release / "backend")}
        python = str(ROOT / "venv/bin/python")
        run(
            python,
            "-c",
            "from app.core.config import Settings; "
            "Settings(_env_file=None); print('settings_valid')",
            env=env,
        )
        active = [
            unit
            for unit in UNITS
            if subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0
        ]
        try:
            run("systemctl", "stop", *active)
            run(python, "-m", "alembic", "upgrade", "head", cwd=release / "backend", env=env)
            pending = ENV_FILE.with_suffix(".pending")
            pending.write_text("".join(key + "=" + value + "\n" for key, value in current.items()))
            pending.chmod(0o640)
            shutil.chown(pending, user="root", group="careeragent")
            os.replace(pending, ENV_FILE)
            switch(release)
            run("systemctl", "start", *active)
            ready()
            run(python, str(ROOT / "env-run.py"), "-m", "app.release_check")
            run("nginx", "-t")
        except Exception:
            run("systemctl", "stop", *active)
            switch(previous)
            shutil.copy2(saved / "app.env", ENV_FILE)
            run("systemctl", "start", *active)
            raise
        finally:
            if args.model_config:
                args.model_config.unlink(missing_ok=True)
        print("release_ready", release)
        print("previous_release", previous)


if __name__ == "__main__":
    main()
