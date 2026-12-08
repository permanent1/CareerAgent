import re
from dataclasses import dataclass

from app.domain.jobs import DEGREES, searchable

DEGREE_RANK = {"associate": 1, "bachelor": 2, "master": 3, "doctorate": 4}
DEGREE_LABELS = {"associate": "大专", "bachelor": "本科", "master": "硕士", "doctorate": "博士"}
OPTIONAL = r"优先|加分|preferred|nice.to.have|bonus|非必须|不限"
COHORT_RANGE = re.compile(
    r"((?:19|20|21)[0-9]{2})\s*(?:年|届)?\s*(?:[-—~至到])\s*((?:19|20|21)[0-9]{2})\s*届"
)
COHORT = re.compile(r"(?<![0-9])((?:19|20|21)[0-9]{2})\s*届")
MINIMUM_EXPERIENCE = re.compile(
    r"(?<![0-9])([0-9]{1,2})\s*\+?\s*(年|个月|years?|months?)[^0-9，。；,;]{0,28}(?:经验|experience)",
    re.I,
)


@dataclass(frozen=True, slots=True)
class Requirement:
    field: str
    label: str
    target: int | frozenset[int]
    source: str


def required_qualifications(lines: list[str]) -> list[Requirement]:
    clauses = [
        (searchable(fragment), fragment.strip())
        for line in lines
        for fragment in re.split(r"[，。；,;]", line)
        if fragment.strip()
    ]
    hard = [
        (normalized, origin)
        for normalized, origin in clauses
        if not re.search(OPTIONAL, normalized)
    ]
    results = []
    for normalized, origin in hard:
        found = [name for name, pattern in DEGREES.items() if re.search(pattern, normalized, re.I)]
        if len(found) == 1 and re.search(r"及以上|以上|学历|学位|degree", normalized):
            results.append(Requirement("education_level", "学历", DEGREE_RANK[found[0]], origin))
            break
    years = set()
    year_origins = []
    for normalized, origin in hard:
        year_range = COHORT_RANGE.search(normalized)
        if year_range:
            lower, upper = map(int, year_range.groups())
            if lower <= upper <= lower + 5:
                years.update(range(lower, upper + 1))
        else:
            years.update(int(x) for x in COHORT.findall(normalized))
        if COHORT.search(normalized):
            year_origins.append(origin)
    if years and year_origins:
        results.append(
            Requirement("graduation_year", "毕业届别", frozenset(years), "，".join(year_origins))
        )
    for normalized, origin in hard:
        experience = MINIMUM_EXPERIENCE.search(normalized)
        if experience and "实习" not in normalized:
            duration = int(experience[1]) * (12 if experience[2] in {"年", "year", "years"} else 1)
            results.append(Requirement("work_experience_months", "工作经验", duration, origin))
            break
    return results
