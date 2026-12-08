from contextlib import closing

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings
from app.domain.accounts import AccountError


class JobFiles:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _client(self):
        settings = self.settings
        if not (
            settings.object_storage_endpoint
            and settings.object_storage_access_key
            and settings.object_storage_secret_key
        ):
            raise AccountError(503, "JOB_SNAPSHOT_UNAVAILABLE", "岗位快照存储暂不可用。")
        return boto3.client(
            "s3",
            endpoint_url=settings.object_storage_endpoint,
            aws_access_key_id=settings.object_storage_access_key.get_secret_value(),
            aws_secret_access_key=settings.object_storage_secret_key.get_secret_value(),
            region_name=settings.object_storage_region,
            config=Config(
                connect_timeout=3,
                read_timeout=5,
                retries={"total_max_attempts": 2},
                s3={"addressing_style": "path"},
            ),
        )

    def put(self, key: str, data: bytes, mime: str) -> None:
        try:
            with closing(self._client()) as client:
                client.put_object(
                    Bucket=self.settings.object_storage_bucket, Key=key, Body=data, ContentType=mime
                )
        except (BotoCoreError, ClientError, OSError) as exc:
            raise AccountError(
                503, "JOB_SNAPSHOT_UNAVAILABLE", "岗位快照保存失败，请稍后重试。"
            ) from exc

    def get(self, key: str) -> bytes:
        try:
            with closing(self._client()) as client:
                response = client.get_object(Bucket=self.settings.object_storage_bucket, Key=key)
                with closing(response["Body"]) as body:
                    return body.read()
        except (BotoCoreError, ClientError, OSError) as exc:
            raise AccountError(
                503, "JOB_SNAPSHOT_UNAVAILABLE", "岗位快照读取失败，请稍后重试。"
            ) from exc
