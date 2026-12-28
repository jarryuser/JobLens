from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from joblens.models import NORMALIZATION_VERSION, NormalizedRecord


def minimal_record(**changes):
    value = {
        "dataset": "demo",
        "source": "demo_alpha",
        "external_id": "001",
        "source_url": "https://alpha.example/jobs/001",
        "title": "Python Developer",
        "company_name": "Fictional Acme",
        "evidence": [],
        "raw_payload": {"id": "001"},
        "observed_at": "2026-12-10T12:00:00+01:00",
    }
    return value | changes


def test_missing_optional_data_stays_unknown():
    record = NormalizedRecord.model_validate(minimal_record())
    assert record.work_mode == "unknown"
    assert record.eligibility_scope == "unknown"
    assert record.eligible_countries is None
    assert record.observed_at == datetime(2026, 12, 10, 11, tzinfo=UTC)
    assert record.external_id == "001"


@pytest.mark.parametrize(
    "changes",
    [
        {"title": "  "},
        {"external_id": 1},
        {"source_url": "file:///tmp/job"},
        {"observed_at": "2026-12-10T12:00:00"},
        {"source": "jobicy"},
        {"dataset": "live", "source": "unsupported"},
        {"work_mode": "worldwide"},
        {"eligible_countries": ["PL"]},
        {"eligible_countries": ["pl"], "eligibility_scope": "restricted"},
        {"eligible_countries": ["ZZ"], "eligibility_scope": "restricted"},
        {"eligible_countries": [], "eligibility_scope": "unrestricted"},
        {"employer_job_id": "123"},
        {"employer_identity_namespace": "ats:acme"},
        {"employer_job_id": " ", "employer_identity_namespace": " "},
        {"office_cities": [" "]},
        {"raw_payload": []},
        {"unexpected": True},
    ],
)
def test_invalid_record_is_rejected(changes):
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(minimal_record(**changes))


def test_regional_restriction_does_not_invent_country_list():
    record = NormalizedRecord.model_validate(
        minimal_record(
            eligibility_scope="restricted",
            eligibility_raw="Europe",
        )
    )
    assert record.eligible_countries is None


def test_evidence_has_explicit_provenance():
    record = NormalizedRecord.model_validate(
        minimal_record(
            evidence=[
                {
                    "field": "eligible_countries",
                    "kind": "source_field",
                    "value": "Poland",
                    "origin": "jobGeo",
                }
            ]
        )
    )
    assert record.evidence[0].origin == "jobGeo"


@pytest.mark.parametrize(
    "invalid",
    ["bad\x00text", "bad\ud800text", "bad\udffftext", float("nan"), float("inf"), float("-inf")],
)
@pytest.mark.parametrize("location", ["raw", "evidence", "title"])
def test_postgresql_incompatible_values_are_rejected(invalid, location):
    if location == "raw":
        changes = {"raw_payload": {"nested": [{"value": invalid}]}}
    elif location == "evidence":
        changes = {
            "evidence": [
                {
                    "field": "description_text",
                    "kind": "source_field",
                    "origin": "description",
                    "value": [invalid],
                }
            ]
        }
    else:
        changes = {"title": invalid}
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(minimal_record(**changes))


def test_valid_unicode_and_json_scalar_types_remain_supported():
    record = NormalizedRecord.model_validate(
        minimal_record(
            title="Python 👩🏽‍💻 in Košice",
            raw_payload={"text": "🚀", "bool": True, "int": 42, "float": 1.25, "empty": None},
            observed_at=datetime(2026, 12, 10, tzinfo=UTC),
        )
    )
    assert record.title == "Python 👩🏽‍💻 in Košice"
    assert record.raw_payload["bool"] is True
    assert record.observed_at.tzinfo is UTC


@pytest.mark.parametrize("invalid_key", ["bad\x00key", "bad\ud800key"])
def test_invalid_json_keys_are_rejected(invalid_key):
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(minimal_record(raw_payload={invalid_key: "value"}))


def test_prevalidated_evidence_cannot_bypass_storage_validation():
    from joblens.models import Evidence

    evidence = Evidence(field="title", kind="source_field", origin="title", value="bad\x00text")
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(minimal_record(evidence=[evidence]))


def test_cyclic_json_is_rejected_without_recursion_error():
    raw = {}
    raw["cycle"] = raw
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(minimal_record(raw_payload=raw))


def test_new_requirements_default_to_unknown():
    record = NormalizedRecord.model_validate(minimal_record())
    assert NORMALIZATION_VERSION == "5"
    assert record.required_residence_countries is None
    assert record.eligible_country_inclusions is None
    assert record.work_authorization_requirement == "unknown"
    assert record.work_authorization_country is None
    assert record.office_visit_requirement == "unknown"


@pytest.mark.parametrize(
    "changes",
    [
        {"required_residence_countries": []},
        {"required_residence_countries": ["sk"]},
        {"eligible_country_inclusions": []},
        {"eligible_country_inclusions": ["ZZ"]},
        {"work_authorization_requirement": "specific_country"},
        {"work_authorization_country": "SK"},
        {"work_authorization_requirement": "work_country", "work_authorization_country": "SK"},
        {"work_authorization_requirement": "specific_country", "work_authorization_country": "zz"},
        {"office_visit_requirement": "sometimes"},
    ],
)
def test_invalid_candidate_requirements_are_rejected(changes):
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(minimal_record(**changes))


def test_explicit_requirements_and_partial_inclusions_are_separate():
    record = NormalizedRecord.model_validate(
        minimal_record(
            required_residence_countries=["SK"],
            eligible_country_inclusions=["SK"],
            work_authorization_requirement="specific_country",
            work_authorization_country="DE",
            office_visit_requirement="as_required",
        )
    )
    assert record.eligible_countries is None
    assert record.work_authorization_country == "DE"
