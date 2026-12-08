import pytest
from pydantic import ValidationError

from app.api.account_contracts import Experience
from app.core.config import Settings


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("http://LOCALHOST:80/", "http://localhost"),
        ("https://例子.example:443", "https://xn--fsqu00a.example"),
        ("http://[0:0:0:0:0:0:0:1]:5173/", "http://[::1]:5173"),
    ],
)
def test_public_origin_matches_browser_origin(raw: str, canonical: str) -> None:
    assert (
        Settings(_env_file=None, app_env="test", public_base_url=raw).public_base_url == canonical
    )


@pytest.mark.parametrize(
    "origin", ["http://localhost:no", "http://localhost:0", "http://localhost/?"]
)
def test_invalid_public_origin_is_rejected(origin: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="test", public_base_url=origin)


def test_experience_month_requires_ascii_yyyy_mm_and_valid_order() -> None:
    with pytest.raises(ValidationError):
        Experience(kind="work", organization="Company", start_month="20٢٤-10")
    with pytest.raises(ValidationError):
        Experience(kind="work", organization="Company", start_month="2025-10", end_month="2024-01")
