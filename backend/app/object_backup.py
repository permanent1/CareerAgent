import argparse
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from app.core.config import Settings
from app.domain.accounts import AccountError
from app.integrations.job_files import JobFiles

MANIFEST = "manifest.json"


class ObjectEntry(BaseModel):
    key: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    content_type: str
    size: int = Field(ge=0)
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Manifest(BaseModel):
    version: Literal[1] = 1
    objects: list[ObjectEntry]


def _payload(directory: Path, key: str) -> Path:
    return directory / sha256(key.encode()).hexdigest()


def backup(client, bucket: str, directory: Path) -> int:
    directory.mkdir(mode=0o700)
    entries = []
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket)
    for page in pages:
        for listing in page.get("Contents", []):
            key = listing["Key"]
            response = client.get_object(Bucket=bucket, Key=key, IfMatch=listing["ETag"])
            checksum = sha256()
            size = 0
            with closing(response["Body"]) as source, _payload(directory, key).open("xb") as out:
                for chunk in source.iter_chunks():
                    checksum.update(chunk)
                    out.write(chunk)
                    size += len(chunk)
            if size != response["ContentLength"]:
                raise ValueError("Object download was incomplete")
            entries.append(
                ObjectEntry(
                    key=key,
                    size=size,
                    sha256=checksum.hexdigest(),
                    content_type=response.get("ContentType") or "application/octet-stream",
                )
            )
    manifest = Manifest(objects=entries)
    pending = directory / ".manifest-in-progress"
    with pending.open("x", encoding="utf-8") as out:
        out.write(manifest.model_dump_json())
    pending.replace(directory / MANIFEST)
    return len(entries)


def restore(client, bucket: str, directory: Path) -> int:
    if client.list_objects_v2(Bucket=bucket, MaxKeys=1).get("Contents"):
        raise ValueError("Restore destination must be empty")
    manifest = Manifest.model_validate_json((directory / MANIFEST).read_bytes())
    keys = {entry.key for entry in manifest.objects}
    if len(keys) != len(manifest.objects):
        raise ValueError("Backup has duplicate object keys")
    for entry in manifest.objects:
        path = _payload(directory, entry.key)
        if path.is_symlink() or not path.is_file() or path.stat().st_size != entry.size:
            raise ValueError("Backup payload is missing or has unexpected size")
        with path.open("rb") as source:
            checksum = sha256()
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                checksum.update(chunk)
            if checksum.hexdigest() != entry.sha256:
                raise ValueError("Backup payload checksum mismatch")
    for entry in manifest.objects:
        # The explicit S3 write precondition also protects against concurrent writes.
        with _payload(directory, entry.key).open("rb") as source:
            client.put_object(
                Bucket=bucket,
                Key=entry.key,
                Body=source,
                ContentLength=entry.size,
                ContentType=entry.content_type,
                IfNoneMatch="*",
            )
    return len(manifest.objects)


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy a dedicated private S3 bucket")
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--bucket", help="Override OBJECT_STORAGE_BUCKET")
    args = parser.parse_args()
    action = backup if args.action == "backup" else restore
    try:
        settings = Settings()
        with closing(JobFiles(settings)._client()) as client:
            count = action(client, args.bucket or settings.object_storage_bucket, args.directory)
    except (ValidationError, BotoCoreError, ClientError, AccountError, OSError, ValueError) as exc:
        print(f"{args.action} failed ({type(exc).__name__})", file=sys.stderr)
        raise SystemExit(1) from None
    print(f"{args.action} completed: {count} objects")


if __name__ == "__main__":
    main()
