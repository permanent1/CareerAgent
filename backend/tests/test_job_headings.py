import pytest

from app.domain.jobs import parse_job


@pytest.mark.parametrize(
    "heading",
    [
        "工作要求",
        "我们看重的能力",
        "任职条件",
        "能力要求",
        "【岗位要求】：",
        "我们在找谁",
        "\ufeff我们期待的你",
    ],
)
def test_official_requirements_heading_preserves_the_original_text(heading):
    original = f"核心职责\n设计 Agent 任务系统\n{heading}\n熟悉 Python 和 Linux"
    job = parse_job(original)
    assert job.responsibilities == ("设计 Agent 任务系统",)
    assert job.requirements == ("熟悉 Python 和 Linux",)
    assert job.description == original


def test_missing_requirements_are_not_fabricated():
    job = parse_job("工作范围\n搭建检索平台并分析线上效果")
    assert job.responsibilities == ("搭建检索平台并分析线上效果",)
    assert not job.requirements


def test_inline_numbering_and_source_footer_are_parsed_without_changing_jd():
    original = "岗位职责1. 开发 Python 服务\n任职要求包括：1. 熟悉 Linux\n工作地点\n上海"
    record = parse_job(original)
    assert record.responsibilities == ("1. 开发 Python 服务",)
    assert record.requirements == ("1. 熟悉 Linux",)
    assert record.description == original
