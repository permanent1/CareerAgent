from datetime import UTC, datetime
from types import SimpleNamespace

from app.services.recommendations import recommendation_score


def job(**changes):
    data = dict(
        company_name="示例公司",
        source_url="https://careers.example.com/job/1",
        source_kind="source_page",
        skills=["Python", "Redis"],
        salary_min=200,
        salary_max=300,
        salary_currency="CNY",
        salary_period="day",
        last_verified_at=datetime.now(UTC),
    )
    return SimpleNamespace(**{**data, **changes})


def test_unknown_dimensions_are_excluded_and_explained():
    result = recommendation_score(job(salary_min=None, salary_max=None), "open_confirmed", None, [])
    assert result.dimensions[1].score is None
    assert result.dimensions[2].score is None
    assert result.available_weight == 40
    assert result.score is not None
    assert "评级" in result.dimensions[0].explanation


def test_salary_comparison_requires_same_currency_period_and_enough_visible_peers():
    result = recommendation_score(job(), "open_confirmed", {"python"}, [100, 200, 250, 300, 400])
    assert result.dimensions[1].score == 50
    assert result.dimensions[2].score == 50
    insufficient = recommendation_score(job(), "open_confirmed", set(), [100, 200])
    assert insufficient.dimensions[1].score is None
    assert insufficient.dimensions[2].score == 0


def test_no_personal_signal_without_authorized_matching_and_no_future_freshness_boost():
    result = recommendation_score(job(), "stale", None, [])
    assert result.dimensions[2].score is None
    assert result.dimensions[3].score < 100
