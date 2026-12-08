from typing import Literal

type StudySignal = Literal["self_reported", "practice_completed"]


def skill_signal(
    allow_matching: bool, passed_practice: bool, assessment: str | None
) -> StudySignal | None:
    if not allow_matching:
        return None
    if passed_practice:
        return "practice_completed"
    if assessment in {"working", "proficient"}:
        return "self_reported"
    return None
