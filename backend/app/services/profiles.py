from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.accounts import ConsentRecord, Profile
from app.domain.accounts import RESUME_CONSENT, RESUME_CONSENT_VERSION, AccountError
from app.repositories import accounts as repo


def profile_for_user(db: Session, user_id: UUID) -> dict[str, object]:
    with db.begin():
        profile = repo.get_profile(db, user_id, lock=True)
        if profile is None:
            raise AccountError(404, "PROFILE_NOT_FOUND", "找不到个人档案。")
        consent = repo.get_resume_consent(db, user_id)
        return profile_values(profile, consent)


def profile_values(profile: Profile, consent: ConsentRecord | None) -> dict[str, object]:
    from app.api.account_contracts import ResumeFields

    return {
        **{key: getattr(profile, key) for key in ResumeFields.model_fields},
        "profile_version": profile.profile_version,
        "display_name": profile.display_name,
        "school": profile.school,
        "education_level": profile.education_level,
        "major": profile.major,
        "graduation_year": profile.graduation_year,
        "preferred_locations": profile.preferred_locations,
        "target_categories": profile.target_categories,
        "target_recruitment_type": profile.target_recruitment_type,
        "target_recruitment_types": profile.target_recruitment_types,
        "experiences": profile.experiences,
        "experience_summary": profile.experience_summary,
        "skills_in_matching": profile.skills_in_matching,
        "personalized_matching": profile.personalized_matching,
        "collaborative_recommendations": profile.collaborative_recommendations,
        "work_experience_months": profile.work_experience_months,
        "allow_external_resume_processing": bool(
            consent
            and consent.granted
            and not consent.withdrawn_at
            and consent.version == RESUME_CONSENT_VERSION
        ),
    }


def update_profile(
    db: Session, user_id: UUID, version: int, fields: dict[str, object]
) -> dict[str, object]:
    with db.begin():
        profile = repo.get_profile(db, user_id, lock=True)
        if profile is None:
            raise AccountError(404, "PROFILE_NOT_FOUND", "找不到个人档案。")
        if profile.profile_version != version:
            raise AccountError(409, "PROFILE_VERSION_CONFLICT", "档案已更新，请重新读取后再保存。")
        consent = repo.get_resume_consent(db, user_id)
        previous = profile_values(profile, consent)
        if "target_recruitment_types" in fields:
            selected = fields["target_recruitment_types"]
            fields["target_recruitment_type"] = selected[0] if selected else None
        elif "target_recruitment_type" in fields:
            fields["target_recruitment_types"] = (
                [fields["target_recruitment_type"]] if fields["target_recruitment_type"] else []
            )
        changes = {key: value for key, value in fields.items() if previous[key] != value}
        if not changes:
            return previous

        new_consent = changes.pop("allow_external_resume_processing", None)
        if isinstance(new_consent, bool):
            now = datetime.now(UTC)
            if not new_consent and consent and consent.granted:
                consent.withdrawn_at = now
            consent = ConsentRecord(
                user_id=user_id,
                consent_type=RESUME_CONSENT,
                version=RESUME_CONSENT_VERSION,
                granted=new_consent,
                recorded_at=now,
            )
            db.add(consent)
        for key, value in changes.items():
            setattr(profile, key, value)
        profile.resume_field_sources = {
            key: value for key, value in profile.resume_field_sources.items() if key not in changes
        }
        profile.profile_version += 1
        return profile_values(profile, consent)
