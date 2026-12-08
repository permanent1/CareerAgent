import logging
import subprocess
import sys
from io import BytesIO

from pypdf import PdfReader

from app.domain.accounts import AccountError
from app.domain.resume import MAX_PDF_BYTES, MAX_RESUME_TEXT

MAX_PAGES = 25
MAX_PAGE_STREAM = 2 * 1024 * 1024


def extract_pdf(data: bytes) -> str:
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
        raise AccountError(422, "INVALID_PDF", "文件不符合 PDF 格式。")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "app.integrations.resume_pdf"],
            input=data,
            capture_output=True,
            timeout=12,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise AccountError(422, "PDF_PARSE_FAILED", "PDF 解析失败，请重试或粘贴文本。") from exc
    if result.returncode != 0:
        raise AccountError(
            422, "PDF_PARSE_FAILED", "无法提取 PDF 文字，请检查页数、加密和扫描件状态，或粘贴文本。"
        )
    return result.stdout.decode("utf-8").strip()


def _main() -> int:
    logging.disable(logging.CRITICAL)
    if sys.platform.startswith("linux"):
        import resource

        maximum = 384 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (maximum, maximum))
    try:
        reader = PdfReader(BytesIO(sys.stdin.buffer.read(MAX_PDF_BYTES + 1)), strict=True)
        if reader.is_encrypted or not 0 < len(reader.pages) <= MAX_PAGES:
            return 1
        output = []
        remaining = MAX_RESUME_TEXT
        for page in reader.pages:
            content = page.get_contents()
            if content and len(content.get_data()) > MAX_PAGE_STREAM:
                return 1
            text = (page.extract_text() or "").strip()[:remaining]
            if text:
                output.append(text)
                remaining -= len(text) + 1
            if remaining <= 0:
                break
        result = "\n".join(output)
        if len(result.strip()) < 5:
            return 1
        sys.stdout.buffer.write(result.encode("utf-8"))
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(_main())
