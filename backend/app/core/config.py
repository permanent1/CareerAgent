from decimal import Decimal
from ipaddress import IPv4Address, IPv4Network, IPv6Address
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, SecretStr, TypeAdapter, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_DIR = Path(__file__).resolve().parents[3]
HTTP_URL = TypeAdapter(AnyHttpUrl)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    object_storage_endpoint: str | None = None
    object_storage_bucket: str = "careeragent-private"
    object_storage_region: str = "us-east-1"
    object_storage_access_key: SecretStr | None = None
    object_storage_secret_key: SecretStr | None = None
    health_timeout_seconds: int = Field(default=2, ge=1, le=10)
    public_base_url: str = "http://127.0.0.1:5173"
    web_base_path: str = "/"
    auth_session_hours: int = Field(default=168, ge=1, le=720)
    smtp_host: str | None = None
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_security: Literal["none", "starttls", "tls"] = "none"
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    email_from: str = "noreply@example.test"
    dev_admin_password: SecretStr | None = None
    registration_passphrase_hash: SecretStr | None = None
    job_embedding_url: str | None = None
    job_embedding_model: str | None = None
    job_embedding_dimension: int = Field(default=1536, ge=1, le=16000)
    job_embedding_api_key: SecretStr | None = None
    job_embedding_search_enabled: bool = False
    research_runtime_check_enabled: bool = False
    research_max_runtime_seconds: int = Field(default=180, ge=1, le=900)
    research_daily_run_limit: int = Field(default=10, ge=1, le=1000)
    research_lease_seconds: int = Field(default=20, ge=2, le=120)
    research_max_attempts: int = Field(default=3, ge=1, le=8)
    research_worker_concurrency: int = Field(default=4, ge=1, le=32)
    research_scheduler_interval_seconds: float = Field(default=2, ge=0.1, le=30)
    research_check_step_seconds: float = Field(default=1, ge=0, le=60)
    research_max_model_tokens: int = Field(default=24_000, ge=1000, le=1_000_000)
    research_max_sample: int = Field(default=20, ge=2, le=50)
    research_synthesis_timeout_seconds: float = Field(default=45, ge=1, le=120)
    research_max_tool_calls: int = Field(default=18, ge=1, le=60)
    research_task_parallelism: int = Field(default=2, ge=1, le=6)
    research_max_replans: int = Field(default=1, ge=0, le=2)
    research_team_max_rounds: int = Field(default=4, ge=1, le=8)
    research_agent_max_steps: int = Field(default=3, ge=1, le=8)
    mcp_web_url: str | None = None
    mcp_web_token: SecretStr | None = None
    mcp_web_timeout_seconds: float = Field(default=15, ge=1, le=60)
    mcp_web_host: str = "127.0.0.1"
    mcp_web_port: int = Field(default=8010, ge=1, le=65535)
    web_search_api_key: SecretStr | None = None
    research_max_cost_usd: Decimal = Field(default=Decimal("0.20"), gt=0, le=100)
    learning_tutor_external_enabled: bool = False
    job_feed_file: str | None = None
    research_user_daily_model_tokens: int = Field(default=100_000, ge=1000, le=10_000_000)
    global_daily_cost_limit_usd: Decimal = Field(default=Decimal("5"), gt=0, le=100_000)
    llm_api_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_model_id: str | None = Field(default=None, max_length=120)
    llm_input_usd_per_million: Decimal | None = Field(default=None, ge=0, le=10_000)
    llm_output_usd_per_million: Decimal | None = Field(default=None, ge=0, le=10_000)
    llm_timeout_seconds: float = Field(default=12, ge=0.1, le=120)
    resume_model_timeout_seconds: float = Field(default=30, ge=1, le=120)
    llm_max_attempts: int = Field(default=2, ge=1, le=3)
    otel_exporter_otlp_traces_endpoint: str | None = None

    @field_validator("llm_input_usd_per_million", "llm_output_usd_per_million", mode="before")
    @classmethod
    def optional_model_price(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("web_base_path")
    @classmethod
    def validate_web_base_path(cls, value: str) -> str:
        import re

        if not re.fullmatch(r"/(?:[a-zA-Z0-9_-]+/)*", value):
            raise ValueError("WEB_BASE_PATH must be / or a path such as /careeragent/")
        return value

    @model_validator(mode="after")
    def validate_account_settings(self) -> Self:
        site = urlsplit(self.public_base_url)
        port = site.port
        if (
            site.scheme not in {"http", "https"}
            or not site.hostname
            or site.username is not None
            or site.path not in {"", "/"}
            or "?" in self.public_base_url
            or "#" in self.public_base_url
            or "\\" in self.public_base_url
            or port == 0
        ):
            raise ValueError("PUBLIC_BASE_URL must be an HTTP(S) origin")
        url = HTTP_URL.validate_python(self.public_base_url)
        host = url.host
        if ":" in site.hostname:
            host = f"[{IPv6Address(site.hostname).compressed}]"
        default_port = 443 if site.scheme == "https" else 80
        self.public_base_url = f"{site.scheme}://{host}"
        if port is not None and port != default_port:
            self.public_base_url += f":{port}"
        if self.app_env in {"staging", "production"}:
            if site.scheme != "https":
                raise ValueError("PUBLIC_BASE_URL must use HTTPS outside development and test")
            if self.smtp_host and self.smtp_security == "none":
                raise ValueError("SMTP must use TLS outside development and test")
        if bool(self.smtp_user) != bool(self.smtp_password):
            raise ValueError("Set SMTP_USER and SMTP_PASSWORD together")
        if self.research_runtime_check_enabled and self.app_env not in {"development", "test"}:
            raise ValueError(
                "RESEARCH_RUNTIME_CHECK_ENABLED is only available in development and test"
            )
        if self.llm_api_base_url:
            self.validate_model_settings()
        if self.mcp_web_url:
            endpoint = urlsplit(self.mcp_web_url)
            internal = endpoint.hostname in {"localhost", "127.0.0.1", "::1", "mcp-web"}
            if (
                not endpoint.hostname
                or endpoint.username is not None
                or endpoint.password is not None
                or endpoint.query
                or endpoint.fragment
                or "\\" in self.mcp_web_url
                or endpoint.port == 0
                or (endpoint.scheme != "https" and not (internal and endpoint.scheme == "http"))
            ):
                raise ValueError("MCP_WEB_URL must be a trusted HTTPS or internal MCP endpoint")
        return self

    def validate_model_settings(self) -> None:
        endpoint = urlsplit(self.llm_api_base_url or "")
        local = endpoint.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not endpoint.hostname
            or endpoint.username is not None
            or endpoint.query
            or endpoint.fragment
            or (endpoint.scheme != "https" and not (local and endpoint.scheme == "http"))
        ):
            raise ValueError(
                "LLM_API_BASE_URL must be a trusted HTTPS API or a local HTTP endpoint"
            )
        if (
            not self.llm_model_id
            or self.llm_input_usd_per_million is None
            or self.llm_output_usd_per_million is None
        ):
            raise ValueError("Set LLM_MODEL_ID and both LLM model prices with LLM_API_BASE_URL")

    @property
    def dev_admin_login(self) -> bool:
        if self.app_env != "development" or not self.dev_admin_password:
            return False
        host = urlsplit(self.public_base_url).hostname
        if host in {"localhost", "127.0.0.1", "::1"}:
            return True
        try:
            address = IPv4Address(host)
        except ValueError:
            return False
        return any(
            address in IPv4Network(network)
            for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        )

    @property
    def secure_session_cookie(self) -> bool:
        return urlsplit(self.public_base_url).scheme == "https"

    @property
    def session_cookie_name(self) -> str:
        return "__Host-careeragent_session" if self.secure_session_cookie else "careeragent_session"
