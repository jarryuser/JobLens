"""Acceptance checks for explicit candidate facts and job requirements."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from joblens.filtering import SearchProfile, evaluate_job
from joblens.models import NORMALIZATION_VERSION, NormalizedRecord


def job(**overrides):
    data = {
        "dataset": "demo",
        "source": "fictional",
        "external_id": "fictional-profile",
        "source_url": "https://example.com/jobs/fictional-profile",
        "title": "Fictional Developer",
        "company_name": "Fictional Company",
        "evidence": [],
        "raw_payload": {},
        "observed_at": datetime(2026, 12, 17, tzinfo=UTC),
        **overrides,
    }
    return NormalizedRecord.model_validate(data).model_dump(mode="json")


def evaluate(data, **profile):
    return evaluate_job(
        [{"record_id": "fictional-record", "version_id": "version-1", "data": data}],
        SearchProfile(**profile),
    )


@pytest.mark.parametrize(
    ("residence", "expected"), [(None, "unknown"), ("SK", "mismatch"), ("DE", "match")]
)
def test_residency_is_independent_of_work_country(residence, expected):
    record = job(required_residence_countries=["DE"], eligibility_scope="unrestricted")
    assert evaluate(record, country="SK", residence_country=residence)["status"] == expected


@pytest.mark.parametrize(
    ("authorization", "expected"),
    [
        ({"SK": "yes"}, "unknown"),
        ({"DE": "no"}, "mismatch"),
        ({"DE": "yes"}, "match"),
        ({"DE": "unknown"}, "unknown"),
        ({}, "unknown"),
    ],
)
def test_authorization_for_specific_country(authorization, expected):
    record = job(
        work_authorization_requirement="specific_country",
        work_authorization_country="DE",
        eligibility_scope="unrestricted",
    )
    assert evaluate(record, country="SK", work_authorization=authorization)["status"] == expected


def test_authorization_for_residence_uses_residence_only():
    record = job(
        work_authorization_requirement="residence_country", eligibility_scope="unrestricted"
    )
    assert evaluate(record, country="SK", work_authorization={"SK": "yes"})["status"] == "unknown"
    assert (
        evaluate(record, country="SK", residence_country="DE", work_authorization={"SK": "yes"})[
            "status"
        ]
        == "unknown"
    )
    assert (
        evaluate(record, country="SK", residence_country="DE", work_authorization={"DE": "yes"})[
            "status"
        ]
        == "match"
    )


def test_authorization_for_work_country_uses_work_country():
    record = job(work_authorization_requirement="work_country", eligibility_scope="unrestricted")
    assert evaluate(record, country="SK", work_authorization={"SK": "yes"})["status"] == "match"
    assert (
        evaluate(record, residence_country="SK", work_authorization={"SK": "yes"})["status"]
        == "unknown"
    )


@pytest.mark.parametrize(
    ("visits", "expected"),
    [
        ("none", "mismatch"),
        ("unknown", "unknown"),
        ("occasional", "unknown"),
        ("regular", "unknown"),
    ],
)
def test_unspecified_required_office_frequency(visits, expected):
    record = job(office_visit_requirement="as_required")
    assert evaluate(record, office_visits=visits)["status"] == expected


@pytest.mark.parametrize(
    ("visits", "expected"),
    [("none", "mismatch"), ("unknown", "unknown"), ("occasional", "match")],
)
def test_explicit_occasional_visits(visits, expected):
    record = job(office_visit_requirement="occasional")
    assert evaluate(record, office_visits=visits)["status"] == expected


def test_hybrid_remains_incompatible_with_remote_only_preference():
    record = job(work_mode="hybrid", office_visit_requirement="regular")
    assert evaluate(record, work_modes=["remote"], office_visits="regular")["status"] == "mismatch"


def test_legacy_defaults_and_unknown_requirements():
    record = job()
    assert evaluate(record)["status"] == "match"
    result = evaluate(
        record, residence_country="SK", work_authorization={"SK": "yes"}, office_visits="regular"
    )
    assert result["status"] != "mismatch"
    assert not any(reason["status"] == "mismatch" for reason in result["reasons"])


def test_partial_country_inclusions_do_not_exclude_other_countries():
    record = job(eligible_country_inclusions=["SK"])
    assert evaluate(record, country="SK")["status"] == "match"
    assert evaluate(record, country="PL")["status"] == "unknown"


def test_partial_inclusion_conflicting_with_complete_list_is_unknown():
    record = job(
        eligibility_scope="restricted",
        eligible_countries=["DE"],
        eligible_country_inclusions=["SK"],
    )
    assert evaluate(record, country="SK")["status"] == "unknown"


def test_fictional_panopto_residence_authorization():
    record = job(
        company_name="Fictional Panopto",
        work_mode="remote",
        eligible_country_inclusions=["SK"],
        work_authorization_requirement="residence_country",
    )
    profile = {"country": "SK", "work_modes": ["remote"]}
    assert evaluate(record, **profile)["status"] == "unknown"
    assert (
        evaluate(record, **profile, residence_country="SK", work_authorization={"SK": "yes"})[
            "status"
        ]
        == "match"
    )
    assert (
        evaluate(record, **profile, residence_country="SK", work_authorization={"SK": "no"})[
            "status"
        ]
        == "mismatch"
    )


def test_unknown_mode_with_required_office_and_german_authorization():
    record = job(
        work_mode="unknown",
        office_visit_requirement="as_required",
        work_authorization_requirement="specific_country",
        work_authorization_country="DE",
    )
    assert (
        evaluate(record, office_visits="regular", work_authorization={"SK": "yes"})["status"]
        == "unknown"
    )
    assert (
        evaluate(record, office_visits="none", work_authorization={"DE": "no"})["status"]
        == "mismatch"
    )


@pytest.mark.parametrize(
    "profile",
    [
        {"residence_country": "XX"},
        {"work_authorization": {"XX": "yes"}},
        {"work_authorization": {"SK": True}},
        {"work_authorization": {"sk": "yes", "SK": "no"}},
        {"office_visits": "sometimes"},
    ],
)
def test_invalid_profile_facts_rejected(profile):
    with pytest.raises(ValidationError):
        SearchProfile(**profile)


@pytest.mark.parametrize(
    "fields",
    [
        {"required_residence_countries": []},
        {"required_residence_countries": ["XX"]},
        {"work_authorization_requirement": "specific_country"},
        {"work_authorization_requirement": "specific_country", "work_authorization_country": "XX"},
        {"work_authorization_requirement": "residence_country", "work_authorization_country": "DE"},
        {"eligible_country_inclusions": ["XX"]},
        {"office_visit_requirement": "sometimes"},
    ],
)
def test_invalid_job_requirements_rejected(fields):
    with pytest.raises(ValidationError):
        job(**fields)


def test_normalization_version():
    assert NORMALIZATION_VERSION == "5"
