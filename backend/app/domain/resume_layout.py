"""Bounded local extraction for dated, multiline resume sections, v2."""

import re

from app.domain.jobs import DEGREES

SECTION_FIELDS = {
    "教育背景": "education_background",
    "教育经历": "education_background",
    "专业技能": "professional_skills",
    "技能": "professional_skills",
    "技术栈": "professional_skills",
    "学术成果": "academic_achievements",
    "科研成果": "academic_achievements",
    "论文发表": "academic_achievements",
    "学术成果与竞赛荣誉": "academic_achievements",
    "学术成果与获奖荣誉": "academic_achievements",
    "获奖荣誉": "awards",
    "荣誉奖项": "awards",
    "获奖经历": "awards",
    "竞赛荣誉": "awards",
    "个人评价": "self_evaluation",
    "自我评价": "self_evaluation",
    "个人总结": "self_evaluation",
    "实习经历": "internship",
    "工作经历": "work",
    "项目经历": "project",
    "科研经历": "research",
    "求职意向": "",
    "基本信息": "",
    "个人信息": "",
    "联系方式": "",
}
EXPERIENCE_TYPES = {"internship", "work", "project", "research"}
MONTH = r"((?:19|20|21)\d{2})[./年-](0?[1-9]|1[0-2])(?!\d)(?:月)?"
PERIOD = re.compile(MONTH + r"\s*(?:-|—|–|~|～|至|到)\s*" + MONTH)


def heading(line: str) -> str:
    return re.split(r"[:：]", line.strip().strip("# "), maxsplit=1)[0].strip()


def sections(source: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    active = ""
    for line in source.splitlines():
        label = heading(line)
        if label in SECTION_FIELDS and not line.lstrip().startswith(("●", "•", "-", "*")):
            # A project's 技术栈 is part of that project, not a new skills section.
            if label == "技术栈" and active in EXPERIENCE_TYPES:
                result.setdefault(active, []).append(line.strip())
                continue
            active = SECTION_FIELDS[label]
            tail = re.split(r"[:：]", line.strip(), maxsplit=1)
            if active and len(tail) == 2 and tail[1].strip():
                result.setdefault(active, []).append(tail[1].strip())
        elif active and line.strip():
            result.setdefault(active, []).append(line.strip())
    return result


def education(lines: list[str]) -> dict:
    candidates = []
    for line in lines:
        school = re.match(
            r"([^\s|｜（(]{2,80}?(?:大学|学院|研究院|University|College))", line, re.I
        )
        if not school:
            continue
        kind = next(
            (key for key, rule in reversed(DEGREES.items()) if re.search(rule, line, re.I)), None
        )
        rank = {"doctorate": 4, "master": 3, "bachelor": 2, "associate": 1}.get(kind, 0)
        major = re.search(
            r"[·|｜]\s*([^·|｜（(\n]{1,100})\s*[（(](?:硕士|博士|本科|学士|专科)", line
        )
        dates = PERIOD.search(line)
        values = {"school": school[1]}
        if kind:
            values["education_level"] = kind
        if major:
            values["major"] = major[1].strip()
        if dates:
            values["graduation_year"] = int(dates[3])
        candidates.append((rank, values))
    return max(candidates, key=lambda row: row[0])[1] if candidates else {}


def dated_experiences(kind: str, lines: list[str]) -> list[dict]:
    result: list[dict] = []
    current = None
    body: list[str] = []

    def finish():
        if current is not None:
            if body:
                current["contribution"] = "\n".join(body)[:2000]
            result.append(current.copy())

    for line in lines:
        period = PERIOD.search(line)
        if period and period.start() > 1 and not line.startswith(("●", "•", "-", "*")):
            finish()
            body = []
            title = line[: period.start()].strip()
            role = re.fullmatch(r"(.+?)\s+(\S{1,50})", title)
            current = {
                "kind": kind,
                "organization": (role[1] if role else title)[:100],
                "start_month": f"{period[1]}-{int(period[2]):02}",
                "end_month": f"{period[3]}-{int(period[4]):02}",
            }
            if role:
                current["responsibility"] = role[2]
            if current["end_month"] < current["start_month"]:
                current.pop("start_month")
                current.pop("end_month")
        elif current is not None:
            body.append(line)
    finish()
    return result


def layout_fields(source: str) -> dict:
    blocks = sections(source)
    values = education(blocks.get("education_background", []))
    for key, lines in blocks.items():
        if key not in EXPERIENCE_TYPES:
            values[key] = "\n".join(lines)[:2000]
    experiences = [
        row
        for kind, lines in blocks.items()
        if kind in EXPERIENCE_TYPES
        for row in dated_experiences(kind, lines)
    ]
    if experiences:
        values["experiences"] = experiences[:20]
    # Combined academic / honours headings occur frequently; retain each original bullet.
    academic = blocks.get("academic_achievements", [])
    awards = []
    in_award = False
    for line in [*blocks.get("education_background", []), *academic]:
        if re.match(r"^[●•* -]*(?:竞赛荣誉|获奖|荣誉与外语)[：:]", line):
            in_award = True
        elif line.startswith(("●", "•")):
            in_award = False
        if in_award:
            awards.append(line)
    if awards:
        values["awards"] = "\n".join([*blocks.get("awards", []), *awards])[:2000]
    return values
