import re

from app.api.resume_contracts import ResumePreview
from app.domain.jobs import DEGREES, SKILL_PATTERNS, SKILL_TERMS, searchable

MAX_PDF_BYTES = 4 * 1024 * 1024
MAX_RESUME_TEXT = 60_000
EDUCATION_ROW = re.compile(
    r"^[ \t]*([^\n|｜]{2,100}?(?:大学|学院|研究院|university|college))[ \t]*[|｜][ \t]*"
    r"([^\n|｜]{2,100})[ \t]*[|｜][ \t]*([^\n|｜]{2,80})(?:[ \t]*[|｜][ \t]*(.*))?$",
    re.I | re.M,
)


def canonical_skill(value: str) -> tuple[str, str]:
    key = searchable(value).strip()
    for name, aliases in SKILL_TERMS.items():
        if key in {searchable(alias) for alias in aliases}:
            return searchable(name), name
    return key[:100], value[:100]


def _label(source: str, names: str) -> str | None:
    value = re.search(r"^[ \t]*(?:" + names + r")[ \t]*[:：][ \t]*([^\n]+)", source, re.M | re.I)
    return value[1].strip()[:100] if value else None


def parse_resume(source: str) -> ResumePreview:
    source = source.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    education_row = EDUCATION_ROW.search(source)
    degree_text = _label(source, "最高学历|学历|学位|education|degree")
    degree_text = degree_text or (education_row[3] if education_row else "")
    degree = next(
        (kind for kind, rule in reversed(DEGREES.items()) if re.search(rule, degree_text, re.I)),
        None,
    )
    year_text = _label(source, "毕业年份|毕业时间|毕业届别|graduation(?: year)?") or ""
    if not year_text and education_row and education_row[4]:
        graduation = re.search(r"(?:预计\s*)?((?:19|20|21)[0-9]{2})\s*年?\s*毕业", education_row[4])
        if graduation:
            year_text = graduation[1]
    year = re.search(r"\b((?:19|20|21)[0-9]{2})(?=$|\D)", year_text)
    months_text = _label(source, "工作月数|工作经验月数|experience months") or ""
    months = re.fullmatch(r"([0-9]{1,3})(?:\s*个月)?", months_text)
    lines = []
    section = None
    types = {
        "项目经历": "project",
        "工作经历": "work",
        "实习经历": "internship",
        "科研经历": "research",
    }
    for line in source.splitlines():
        current = line.strip().strip(":：")
        if current in types:
            section = types[current]
            continue
        match = re.fullmatch(r"\s*[-•*]?\s*([^:：]{2,80})[:：]\s*(\S.{1,500})", line)
        if not match or section is None:
            continue
        name = match[1].strip()
        if re.search(
            r"联系方式|姓名|电话|邮箱|email|phone|地址|教育|技能|技术栈|(?:毕业|学历)", name, re.I
        ):
            section = None
            continue
        if len(lines) < 20:
            lines.append({"kind": section, "organization": name, "contribution": match[2].strip()})

    skill_text = _label(source, "技能|专业技能|技术栈|skills") or source
    return ResumePreview.model_validate(
        {
            "school": _label(source, "学校|院校|毕业院校|school|university")
            or (education_row[1].strip()[:100] if education_row else None),
            "major": _label(source, "专业|major")
            or (education_row[2].strip()[:100] if education_row else None),
            "education_level": degree,
            "graduation_year": int(year[1]) if year else None,
            "work_experience_months": int(months[1]) if months and int(months[1]) <= 720 else None,
            "skills": [
                name for name, pattern in SKILL_PATTERNS.items() if pattern.search(skill_text)
            ][:40],
            "experiences": lines,
        }
    )
