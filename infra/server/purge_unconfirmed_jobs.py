"""Run through env-run.py as root after deploying the matching source release.

Only the explicitly reviewed `campus_category_unconfirmed` entries are eligible.
The durable manifest makes a database commit or S3 failure safely resumable.
"""

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.accounts import User
from app.db.admin import AdminAudit
from app.db.jobs import JobSnapshot
from app.integrations.job_files import JobFiles
from app.services.catalogue_cleanup import DELETION_NOTICE, purge_unconfirmed_jobs

UNITS = ["careeragent-api", "careeragent-worker", "careeragent-ingestion", "careeragent-scheduler"]


def protected_state(db):
    tables = [
        "users",
        "applications",
        "application_events",
        "saved_jobs",
        "subscriptions",
        "research_runs",
        "research_reports",
        "report_claims",
        "claim_evidence",
        "job_match_results",
        "learning_plans",
        "learning_plan_jobs",
        "user_skill_progress",
        "resumes",
    ]
    return {
        name: db.scalar(
            text(
                "SELECT md5(coalesce(string_agg(to_jsonb(t)::text, '' "
                f"ORDER BY to_jsonb(t)::text), '')) FROM {name} t"
            )
        )
        for name in tables
    }


def persist(path, manifest):
    temporary = path.with_suffix(".pending")
    with temporary.open("w", encoding="utf-8") as stream:
        temporary.chmod(0o600)
        json.dump(manifest, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    descriptor = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    if os.geteuid() != 0 or not args.manifest.is_absolute():
        raise SystemExit("Requires root and an absolute manifest path")
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    reviewed = [row for row in plan["retire"] if row["reason"] == "campus_category_unconfirmed"]
    digest = hashlib.sha256(json.dumps(reviewed, sort_keys=True).encode()).hexdigest()
    settings = Settings()
    engine = create_engine(settings.database_url.get_secret_value())
    subprocess.run(["systemctl", "start", "careeragent-backup.service"], check=True)
    with (
        open("/opt/project-backups/sync.lock", "a") as sync_lock,
        open("/var/lib/careeragent/backup.lock", "a") as data_lock,
    ):
        fcntl.flock(sync_lock, fcntl.LOCK_EX)
        fcntl.flock(data_lock, fcntl.LOCK_EX)
        active = [
            unit
            for unit in UNITS
            if subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0
        ]
        try:
            if active:
                subprocess.run(["systemctl", "stop", *active], check=True)
            if args.manifest.exists():
                manifest = json.loads(args.manifest.read_text())
                if manifest["review_digest"] != digest:
                    raise RuntimeError("The review differs from the persisted cleanup manifest")
            else:
                with Session(engine) as db:
                    admin = db.scalar(select(User).where(User.username == "admin"))
                    if not admin:
                        raise RuntimeError("Administrator not found")
                    actor = admin.id
                manifest = {
                    "operation_id": str(uuid4()),
                    "actor_id": str(actor),
                    "review_digest": digest,
                    "db_committed": False,
                    "complete": False,
                }
                persist(args.manifest, manifest)
            operation_id = UUID(manifest["operation_id"])
            if not manifest["db_committed"]:
                with Session(engine) as db:
                    committed = db.scalar(
                        select(func.count())
                        .select_from(AdminAudit)
                        .where(
                            AdminAudit.request_id == str(operation_id),
                            AdminAudit.action == "job.unconfirmed_purged",
                        )
                    )
                if committed not in (0, len(reviewed)):
                    raise RuntimeError("Unexpected partial cleanup audit")
                if committed == 0:
                    with Session(engine) as db, db.begin():
                        protected = protected_state(db)
                        result = purge_unconfirmed_jobs(
                            db, UUID(manifest["actor_id"]), reviewed, operation_id=operation_id
                        )
                        if protected_state(db) != protected:
                            raise RuntimeError("Protected user history changed; rolling back")
                        with closing(JobFiles(settings)._client()) as client:
                            if (
                                client.get_bucket_versioning(
                                    Bucket=settings.object_storage_bucket
                                ).get("Status")
                                == "Enabled"
                            ):
                                raise RuntimeError(
                                    "Versioned storage requires a version-aware purge"
                                )
                            sizes = {
                                item["Key"]: item["Size"]
                                for page in client.get_paginator("list_objects_v2").paginate(
                                    Bucket=settings.object_storage_bucket
                                )
                                for item in page.get("Contents", [])
                            }
                        for item in result["objects"]:
                            if not item["key"].startswith("jobs/"):
                                raise RuntimeError("Object is outside the job snapshot namespace")
                            item["original_bytes"] = sizes.get(item["key"], 0)
                            item["done"] = False
                        manifest["result"] = result
                        persist(args.manifest, manifest)
                manifest["db_committed"] = True
                persist(args.manifest, manifest)
            with closing(JobFiles(settings)._client()) as client:
                for item in manifest["result"]["objects"]:
                    if item["done"]:
                        continue
                    # Re-check references even on a retry after the maintenance window.
                    with Session(engine) as db:
                        snapshots = list(
                            db.scalars(
                                select(JobSnapshot).where(JobSnapshot.object_key == item["key"])
                            )
                        )
                        if item["operation"] == "delete" and snapshots:
                            raise RuntimeError(
                                "An object scheduled for deletion gained a reference"
                            )
                        if item["operation"] == "marker" and (
                            not snapshots
                            or any(not s.fetch_metadata.get("content_deleted") for s in snapshots)
                        ):
                            raise RuntimeError("Deletion marker no longer matches the database")
                    if item["operation"] == "delete":
                        client.delete_object(Bucket=settings.object_storage_bucket, Key=item["key"])
                    else:
                        client.put_object(
                            Bucket=settings.object_storage_bucket,
                            Key=item["key"],
                            Body=DELETION_NOTICE.encode(),
                            ContentType="text/plain",
                        )
                    item["done"] = True
                    persist(args.manifest, manifest)
            manifest["complete"] = True
            persist(args.manifest, manifest)
            result = {key: value for key, value in manifest["result"].items() if key != "objects"}
            result["raw_objects_cleared"] = len(manifest["result"]["objects"])
            result["protected_history_preserved"] = True
            result["object_bytes_reclaimed"] = sum(
                item["original_bytes"]
                - (len(DELETION_NOTICE.encode()) if item["operation"] == "marker" else 0)
                for item in manifest["result"]["objects"]
            )
            print(json.dumps(result), flush=True)
        finally:
            if active:
                subprocess.run(["systemctl", "start", *active], check=True)


if __name__ == "__main__":
    main()
