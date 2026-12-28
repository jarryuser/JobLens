from joblens.filtering import SearchProfile, evaluate_job
from joblens.models import NormalizedRecord
from joblens.profile_demo import PROFILE_REASONS, profile_demo_records


def test_fictional_profile_roles_and_outcomes():
    records = profile_demo_records()
    assert {record["external_id"] for record in records} == set(PROFILE_REASONS)
    for record in records:
        NormalizedRecord.model_validate(record)

    profiles = (
        (SearchProfile(work_authorization={"SK": "yes"}), ["unknown"] * 5),
        (
            SearchProfile(
                residence_country="DE", work_authorization={"DE": "yes"}, office_visits="regular"
            ),
            ["match", "match", "match", "unknown", "match"],
        ),
        (
            SearchProfile(
                residence_country="SK",
                work_authorization={"DE": "no", "SK": "no"},
                office_visits="none",
            ),
            ["mismatch"] * 5,
        ),
    )
    for profile, expected in profiles:
        actual = []
        for record in records:
            data = NormalizedRecord.model_validate(record).model_dump(mode="json")
            result = evaluate_job(
                [{"record_id": "record", "version_id": "version", "data": data}], profile
            )
            actual.append(result["status"])
        assert actual == expected
