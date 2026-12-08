"""Local contact extraction and evidence-checked external resume enrichment, v1."""

import re

from pydantic import model_validator

from app.api.resume_contracts import ResumePreview
from app.domain.jobs import DEGREES
from app.domain.resume_layout import SECTION_FIELDS, layout_fields

CONTACT_FIELDS = {
    "display_name",
    "phone",
    "contact_email",
    "current_location",
    "github_url",
    "gitee_url",
}
SECTIONS = {
    "education_background": ("教育背景", "教育经历"),
    "professional_skills": ("专业技能", "技能", "技术栈"),
    "academic_achievements": ("学术成果", "科研成果", "论文发表"),
    "awards": ("获奖荣誉", "荣誉奖项", "获奖经历"),
    "self_evaluation": ("个人评价", "自我评价", "个人总结"),
}
HEADINGS = {name: key for key, names in SECTIONS.items() for name in names}
HEADINGS.update(dict.fromkeys(["实习经历", "工作经历", "项目经历", "科研经历", "求职意向"], ""))
HEADINGS.update(SECTION_FIELDS)
PERSONAL_HEADINGS = {
    "基本信息",
    "个人信息",
    "基本资料",
    "个人资料",
    "联系方式",
    "联系信息",
    "社交账号",
    "求职意向",
    "其他信息",
}
CONTACT_LABEL = re.compile(
    r"^(?:姓名|name|电话|手机|联系电话|邮箱|email|现居住地|现居地|居住地|居住地址|"
    r"现居|地址|GitHub|Gitee|出生日期|出生年月|身份证|性别)\s*[:：]",
    re.I,
)
PRIVATE_SECTION = re.compile(
    r"(?:个人|基本|联系|身份|家庭|账号|社交).{0,8}(?:信息|资料|概况|方式|情况)$|"
    r"^(?:政治面貌|籍贯|出生年月|婚姻状况|身份证件|通讯地址)$"
)
SECTION_LIKE = re.compile(
    r"^[\u4e00-\u9fffA-Za-z /]{2,20}(?:信息|资料|概况|证书|附件|链接|意向|说明|介绍|账号)$"
)


def parse_profile(source: str, base: ResumePreview) -> ResumePreview:
    values = base.model_dump()
    for key, labels in {
        "display_name": "姓名|name",
        "phone": "电话|手机|联系电话|phone",
        "current_location": "现居住地|现居地|居住地|现居|地址",
    }.items():
        match = re.search(
            r"(?:^|[|｜])\s*(?:" + labels + r")\s*[:：]\s*([^\n|｜]+)", source, re.M | re.I
        )
        if match:
            values[key] = match[1].strip()[:100]
    first = next((line.strip() for line in source.splitlines() if line.strip()), "")
    if (
        not values.get("display_name")
        and re.fullmatch(r"[\u4e00-\u9fff·]{2,5}", first)
        and first not in HEADINGS
    ):
        values["display_name"] = first
    email = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", source)
    if email:
        values["contact_email"] = email[0]
    if not values.get("phone"):
        phone = re.search(r"(?<!\d)(?:\+86[- ]?)?1[3-9]\d{9}(?!\d)", source)
        if phone:
            values["phone"] = phone[0]
    for platform in ["github", "gitee"]:
        match = re.search(
            r"(?:https?://)?(?:www\.)?" + platform + r"\.com/[A-Za-z0-9_./-]+", source, re.I
        )
        if match:
            values[platform + "_url"] = "https://" + re.sub(
                r"^https?://", "", match[0], flags=re.I
            ).rstrip("./")
    values.update(layout_fields(source))
    return ResumePreview.model_validate(values)


def redact_resume(source: str, preview: ResumePreview) -> str:
    allowed = set(HEADINGS) - PERSONAL_HEADINGS
    lines = []
    active = False
    for line in source.splitlines():
        heading = re.split(r"[:：]", line.strip(), maxsplit=1)[0]
        if heading in PERSONAL_HEADINGS or PRIVATE_SECTION.search(heading):
            active = False
        elif heading in allowed:
            active = True
            lines.append(line)
        elif SECTION_LIKE.fullmatch(heading):
            active = False
        elif active and not CONTACT_LABEL.match(line.strip()):
            lines.append(line)
    source = "\n".join(lines)
    for key in CONTACT_FIELDS - {"current_location"}:
        value = getattr(preview, key)
        if value:
            source = source.replace(str(value), "[已隐藏]")
    source = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[邮箱已隐藏]", source)
    # A loose digit/separator pattern mistakes YYYY.MM - YYYY.MM for a phone.
    source = re.sub(r"(?<!\d)(?:\+86[- ]?)?1[3-9]\d{9}(?!\d)", "[电话已隐藏]", source)
    source = re.sub(r"(?<!\d)0\d{2,3}[- ]\d{7,8}(?!\d)", "[电话已隐藏]", source)
    source = re.sub(r"(?:https?://|www\.)\S+", "[链接已隐藏]", source)
    source = re.sub(r"(?:github|gitee)\.com/\S+", "[链接已隐藏]", source, flags=re.I)
    return source.encode("utf-8")[:12000].decode("utf-8", errors="ignore")


class ResumeEnrichment(ResumePreview):
    """Contacts must remain null; values are rejected before storing model results."""

    @model_validator(mode="before")
    @classmethod
    def normalize_pdf_fields(cls, data):
        if not isinstance(data, dict):
            return data
        value = dict(data)
        for key, field in cls.model_fields.items():
            if key in value and value[key] == "" and field.default is None:
                value[key] = None
        for key in ["skills", "experiences"]:
            if value.get(key) is None:
                value[key] = []
        if isinstance(value.get("experiences"), list):
            rows = []
            for row in value["experiences"]:
                if not isinstance(row, dict):
                    rows.append(row)
                    continue
                row = {
                    key: None if item == "" and key != "organization" else item
                    for key, item in row.items()
                }
                for key in ["start_month", "end_month"]:
                    month = row.get(key)
                    if isinstance(month, str):
                        match = re.fullmatch(
                            r"((?:19|20|21)\d{2})[./年-](0?[1-9]|1[0-2])月?", month.strip()
                        )
                        if match:
                            row[key] = f"{match[1]}-{int(match[2]):02}"
                rows.append(row)
            value["experiences"] = rows
        return value


def validate_enrichment(value: ResumeEnrichment, source: str) -> None:
    normalized = re.sub(r"\s+", "", source).casefold()

    def check(text: str | None):
        if text and re.search(r"\[[^\]]*隐藏[^\]]*\]", text):
            raise ValueError("Redaction placeholders cannot become profile content")
        if text and re.sub(r"\s+", "", text).casefold() not in normalized:
            raise ValueError("Model field is not an excerpt from the source")

    for field in ["school", "major", *SECTIONS]:
        check(getattr(value, field))
    for item in value.experiences:
        check(item.organization)
        check(item.responsibility)
        check(item.contribution)
        for month in [item.start_month, item.end_month]:
            if month:
                year, number = month.split("-")
                if not re.search(rf"{year}\s*[-年/.]\s*0?{int(number)}(?!\d)", source):
                    raise ValueError("Experience date has no source evidence")
    for skill in value.skills:
        check(skill)
    for field in CONTACT_FIELDS:
        if getattr(value, field):
            raise ValueError("External model cannot supply contact fields")
    if value.education_level and not re.search(
        DEGREES.get(value.education_level, r"(?!)"), source, re.I
    ):
        raise ValueError("Education level has no source evidence")
    if value.graduation_year and str(value.graduation_year) not in source:
        raise ValueError("Graduation year has no source evidence")
    if value.work_experience_months is not None:
        raise ValueError("Model cannot infer total experience")


def grounded_enrichment(value: ResumeEnrichment, source: str) -> tuple[ResumeEnrichment, list[str]]:
    """Keep only source-supported fields; one rejected field cannot discard valid neighbours."""
    kept = {}
    dropped = set()
    for key, item in value.model_dump(exclude_none=True).items():
        if not item:
            continue
        if key in {"skills", "experiences"}:
            continue
        try:
            validate_enrichment(ResumeEnrichment.model_validate({key: item}), source)
            kept[key] = item
        except ValueError:
            dropped.add(key)
    skills = []
    for skill in value.skills:
        try:
            validate_enrichment(ResumeEnrichment(skills=[skill]), source)
            skills.append(skill)
        except ValueError:
            dropped.add("skills")
    kept["skills"] = skills
    experiences = []
    for row in value.experiences:
        base = {"kind": row.kind, "organization": row.organization}
        try:
            validate_enrichment(ResumeEnrichment(experiences=[base]), source)
        except ValueError:
            dropped.add("experiences")
            continue
        for key, item in row.model_dump(exclude_none=True).items():
            if key in base:
                continue
            try:
                validate_enrichment(ResumeEnrichment(experiences=[{**base, key: item}]), source)
                base[key] = item
            except ValueError:
                dropped.add("experiences")
        experiences.append(base)
    kept["experiences"] = experiences
    return ResumeEnrichment.model_validate(kept), sorted(dropped)
