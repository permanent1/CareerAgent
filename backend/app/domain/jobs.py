import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from html.parser import HTMLParser
from typing import Unpack
from unicodedata import normalize
from urllib.parse import urlsplit, urlunsplit

from pydantic import AnyHttpUrl, TypeAdapter, ValidationError
from typing_extensions import TypedDict

PARSER_VERSION = "jd-rules-v5"
HTTP_URL = TypeAdapter(AnyHttpUrl)


@dataclass(frozen=True, slots=True)
class JobRecord:
    title: str
    description: str
    company_name: str | None = None
    source_url: str | None = None
    location_text: str | None = None
    job_category: str | None = None
    employment_type: str | None = None
    degree_requirement: str | None = None
    graduation_year: int | None = None
    min_experience_months: int | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    posted_at: datetime | None = None
    skills: tuple[str, ...] = ()
    responsibilities: tuple[str, ...] = ()
    requirements: tuple[str, ...] = ()
    source_kind: str = "source_page"
    recruitment_url: str | None = None
    deadline_at: datetime | None = None


class JobOverrides(TypedDict, total=False):
    title: str
    company_name: str | None
    source_url: str | None
    location_text: str | None
    job_category: str | None
    employment_type: str | None
    degree_requirement: str | None
    graduation_year: int | None
    min_experience_months: int | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    posted_at: datetime | None
    source_kind: str
    recruitment_url: str | None
    deadline_at: datetime | None


SKILL_TERMS: dict[str, tuple[str, ...]] = {
    "Python": ("Python",),
    "Java": ("Java",),
    "JavaScript": ("JavaScript", "JS"),
    "TypeScript": ("TypeScript",),
    "C++": ("C++",),
    "C#": ("C#",),
    "Go": ("Golang", "Go"),
    "Rust": ("Rust",),
    "SQL": ("SQL",),
    "PostgreSQL": ("PostgreSQL", "Postgres"),
    "MySQL": ("MySQL",),
    "Redis": ("Redis",),
    "Linux": ("Linux",),
    "Docker": ("Docker",),
    "Kubernetes": ("Kubernetes", "K8s"),
    "Vue": ("Vue.js", "Vue"),
    "React": ("React", "React.js"),
    "Node.js": ("Node.js", "NodeJS"),
    "FastAPI": ("FastAPI",),
    "Django": ("Django",),
    "Spring Boot": ("Spring Boot",),
    "Git": ("Git",),
    "AWS": ("AWS",),
    "Azure": ("Azure",),
    "PyTorch": ("PyTorch",),
    "TensorFlow": ("TensorFlow",),
    "LangGraph": ("LangGraph",),
    "Kafka": ("Kafka",),
    "计算机网络": ("计算机网络",),
    "数据结构": ("数据结构",),
}
SKILL_PATTERNS = {
    skill: re.compile(
        r"(?<![A-Za-z0-9_+.#])(?:" + "|".join(map(re.escape, terms)) + r")(?![A-Za-z0-9_+.#])", re.I
    )
    for skill, terms in SKILL_TERMS.items()
}
DEGREES = {
    "associate": r"大专|专科|associate.s degree",
    "bachelor": r"本科|bachelor.s degree|bachelor degree",
    "master": r"硕士|master.s degree|master degree",
    "doctorate": r"博士|doctorate|ph\.?\s?d\.?",
}
EMPLOYMENT = {
    "conversion_internship": r"转正实习|留用实习",
    "daily_internship": r"日常实习",
    "internship": r"实习|\bintern(?:ship)?\b",
    "campus": r"校招|应届生正式岗|应届|graduate program",
    "experienced": r"社招",
    "full_time": r"全职|full[ -]time",
    "part_time": r"兼职|part[ -]time",
    "contract": r"合同制|\bcontract\b",
}
CATEGORIES = {
    "data": r"数据|data (?:engineer|analyst)|machine learning|算法|机器学习",
    "devops": r"devops|\bsre\b|运维|site reliability",
    "software_engineering": (
        r"后端|前端|全栈|开发|software|developer|back.?end|front.?end|full.?stack"
    ),
    "testing": r"测试|\bqa\b|quality assurance",
}
YEAR = re.compile(r"(?<![0-9])(20[0-9]{2})\s*届")
EXPERIENCE = re.compile(
    r"(?<![0-9])([0-9]{1,2})\s*(?:\+\s*)?(年|个月|years?|months?)\s*"
    r"(?:及以上|以上|的)?\s*(?:相关|工作|开发|of\s+(?:professional\s+)?)?\s*"
    r"(?:经验|experience)",
    re.I,
)
DATE = r"(20[0-9]{2})[-年/.]([0-9]{1,2})[-月/.]([0-9]{1,2})日?"
HEADINGS = {
    "responsibilities": r"(?:岗位|工作|核心)?职责|(?:岗位|职位)描述|工作范围|工作内容|"
    r"你会亲手打造|你将负责什么|"
    r"(?:what you.ll do|responsibilities|your role)",
    "requirements": r"(?:(?:岗位|任职|任用|基本|职位|职责|核心|岗位通用|方向|工作)?要求|"
    r"资格条件|任职资格|你需要|requirements|"
    r"qualifications|what you.ll bring|what we.re looking for|must.have|"
    r"我们看重的能力|我们希望你(?:具备)?|我们在找谁|我们期待的你|你需要具备|"
    r"任职条件|能力要求|技术要求|任职要求包括)",
}
END_SECTION = re.compile(
    r"^(?:薪资|福利|职位福利|公司简介|关于我们|工作地点|发布日期|最新职位|职位信息|"
    r"立即投递|申请职位|相关网站|benefits|about us|how to apply)"
    r"\s*[:：]?$",
    re.I,
)


def safe_display_url(value: str | None, *, keep_fragment: bool = False) -> str | None:
    if not value or len(value) > 2048 or any(ch.isspace() or ord(ch) < 32 for ch in value):
        return None
    if "\\" in value:
        return None
    try:
        url = HTTP_URL.validate_python(value)
        if url.username is not None or url.password is not None or not url.host or url.port == 0:
            return None
        parts = urlsplit(str(url))
        fragment = parts.fragment if keep_fragment else ""
        return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, fragment))
    except (ValidationError, ValueError):
        return None


class _PlainHTML(HTMLParser):
    blocks = {
        "article",
        "br",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "li",
        "p",
        "section",
        "tr",
        "ul",
        "ol",
    }
    hidden = {"script", "style", "noscript", "template", "svg", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored: list[str] = []

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.hidden:
            self.ignored.append(tag)
        if not self.ignored and tag in self.blocks:
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag: str) -> None:
        if self.ignored and tag == self.ignored[-1]:
            self.ignored.pop()
        if not self.ignored and tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.ignored:
            self.parts.append(data)


def clean_job_text(source: str) -> str:
    lines = source.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "").splitlines()
    return "\n".join(line.rstrip() for line in lines).strip()


def html_job_text(html: str) -> str:
    parser = _PlainHTML()
    parser.feed(html)
    parser.close()
    cleaned = clean_job_text("".join(parser.parts))
    return re.sub(r"\n{3,}", "\n\n", cleaned)


def searchable(text: str) -> str:
    return normalize("NFKC", text).lower()


def _label(text: str, pattern: str) -> str | None:
    match = re.search(r"^\s*(?:" + pattern + r")\s*[:：]\s*([^\n]+)", text, re.I | re.M)
    return match.group(1).strip() if match else None


def _pick(value: str, patterns: dict[str, str]) -> str | None:
    return next((key for key, pattern in patterns.items() if re.search(pattern, value, re.I)), None)


def _extract_date(text: str, labels: str) -> datetime | None:
    match = re.search(r"(?:" + labels + r")\s*[:：]?\s*" + DATE, text, re.I)
    if match:
        try:
            return datetime(*map(int, match.groups()), tzinfo=UTC)
        except ValueError:
            return None
    return None


def _sections(text: str) -> dict[str, tuple[str, ...]]:
    parts: dict[str, list[str]] = {name: [] for name in HEADINGS}
    active = None
    for line in text.splitlines():
        line = line.strip().lstrip("-*• \ufeff").strip()
        if not line:
            continue
        match = next(
            (
                (name, m)
                for name, spec in HEADINGS.items()
                if (
                    m := re.fullmatch(
                        r"\s*(?:" + spec + r")\s*"
                        r"(?:[（(][^（）()\n]{0,60}[）)])?\s*"
                        r"(?:(?:[:：]\s*|(?=\d+[、.．]))(.*))?",
                        re.sub(r"[【】\[\]]", "", line),
                        re.I,
                    )
                )
            ),
            None,
        )
        if match:
            active, heading = match
            line = heading.group(1) or ""
        elif END_SECTION.fullmatch(line):
            if active and not parts[active]:
                continue
            active = None
        if active and line and len(parts[active]) < 100:
            parts[active].append(line[:1500])
    return {name: tuple(lines) for name, lines in parts.items()}


def parse_job(source: str, **overrides: Unpack[JobOverrides]) -> JobRecord:
    text = clean_job_text(source)
    title = overrides.get("title") or _label(
        text, "岗位名称|职位名称|招聘岗位|职位|岗位|job title|position"
    )
    if not title:
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        title = (
            first
            if first and len(first) <= 100 and not re.search(r"[。！？]", first)
            else "导入的岗位"
        )
    sections = _sections(text)
    qualifications = "\n".join(sections["requirements"]) or text
    year = YEAR.search(qualifications)
    experience = EXPERIENCE.search(qualifications)
    months = (
        int(experience[1]) * (12 if experience[2].lower() in {"年", "year", "years"} else 1)
        if experience
        else None
    )
    record = JobRecord(
        title=title[:200],
        description=text,
        company_name=_label(text, "公司(?:名称)?|企业(?:名称)?|company|employer"),
        location_text=_label(text, "工作地点|办公地点|地点|城市|(?:job )?location"),
        job_category=_pick(title, CATEGORIES),
        employment_type=_pick(
            title + "\n" + (_label(text, "招聘类型|工作类型|employment type") or ""), EMPLOYMENT
        ),
        degree_requirement=_pick(qualifications, DEGREES),
        graduation_year=int(year[1]) if year else None,
        min_experience_months=months,
        posted_at=_extract_date(text, "发布时间|发布日期|posted date"),
        deadline_at=_extract_date(text, "截止时间|截止日期|申请截止|deadline"),
        skills=tuple(skill for skill, pattern in SKILL_PATTERNS.items() if pattern.search(text)),
        responsibilities=sections["responsibilities"],
        requirements=sections["requirements"],
    )
    return replace(record, **{key: value for key, value in overrides.items() if value is not None})


def relevant_excerpt(record: JobRecord, field: str) -> str | None:
    value = getattr(record, field)
    if field == "skills":
        return None
    if value is None:
        return None
    if field == "degree_requirement":
        pattern = DEGREES.get(value)
    elif field == "graduation_year":
        pattern = YEAR.pattern
    elif field == "min_experience_months":
        pattern = EXPERIENCE.pattern
    elif field == "employment_type":
        pattern = EMPLOYMENT.get(value)
    elif field in {"title", "company_name", "location_text"}:
        pattern = re.escape(value)
    else:
        return None
    return next(
        (
            line.strip()[:1000]
            for line in record.description.splitlines()
            if pattern and re.search(pattern, line, re.I)
        ),
        None,
    )
