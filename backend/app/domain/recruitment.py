"""Versioned, source-backed campus recruitment categories."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

type RecruitmentCategory = Literal["campus", "daily_internship", "conversion_internship"]

CAMPUS_CATEGORIES = frozenset({"campus", "daily_internship", "conversion_internship"})


class RecruitmentContext(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    category: RecruitmentCategory
    evidence: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=4000)
    ]
    mapping_version: Literal["campus-v1", "campus-v2"] = "campus-v1"
