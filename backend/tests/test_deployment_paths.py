import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_deployment_path_remains_separate_from_csrf_origin():
    settings = Settings(
        _env_file=None,
        app_env="production",
        public_base_url="https://example.com",
        web_base_path="/careeragent/",
    )
    assert settings.public_base_url == "https://example.com"
    assert settings.web_base_path == "/careeragent/"
    assert settings.secure_session_cookie
    assert not settings.dev_admin_login


@pytest.mark.parametrize("path", ["//evil/", "/../", "/careeragent", "https://evil/", "/x?y/"])
def test_invalid_deployment_path_is_rejected(path):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, web_base_path=path)
