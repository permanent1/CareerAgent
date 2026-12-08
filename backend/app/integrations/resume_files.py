from contextlib import closing

from botocore.exceptions import BotoCoreError, ClientError

from app.domain.accounts import AccountError
from app.integrations.job_files import JobFiles


class ResumeFiles(JobFiles):
    def delete(self, key: str) -> None:
        try:
            with closing(self._client()) as client:
                client.delete_object(Bucket=self.settings.object_storage_bucket, Key=key)
        except (BotoCoreError, ClientError, OSError) as exc:
            raise AccountError(503, "RESUME_DELETE_RETRY", "简历文件删除未完成，请重试。") from exc
