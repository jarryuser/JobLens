from copy import deepcopy
from datetime import UTC, datetime

import pytest

from joblens.adapters.arbeitnow import normalize_record
from joblens.adapters.jobicy import normalize_record as normalize_jobicy
from joblens.filtering import SearchProfile, evaluate_job
from joblens.models import NormalizedRecord

NOW = datetime(2026, 12, 11, tzinfo=UTC)


def normalize(description="", *, location="Fictional City", remote=False):
    raw = {
        "slug": "fictional-work-conditions",
        "url": "https://www.arbeitnow.com/jobs/fictional-work-conditions",
        "title": "Python Developer",
        "company_name": "Fictional Example",
        "description": description,
        "location": location,
        "remote": remote,
        "tags": [],
        "job_types": [],
    }
    original = deepcopy(raw)
    record = NormalizedRecord.model_validate(normalize_record(raw, NOW)).model_dump(mode="json")
    assert raw == original
    assert record["raw_payload"] == original
    assert record["employer_job_id"] is None
    assert not any(e["kind"].startswith("verified_employer") for e in record["evidence"])
    return record


def evaluate(record, modes=None, country="SK"):
    return evaluate_job(
        [{"record_id": "record-fictional", "version_id": "version-1", "data": record}],
        SearchProfile(country=country, work_modes=modes or ["remote"]),
    )


@pytest.mark.parametrize(
    "description,location,mode",
    [
        ("", "Berlin, Hybrid", "hybrid"),
        ("Wir leben ein Hybrides Arbeitsmodell.", "Fictional City", "hybrid"),
        (
            "On-site Commitment: This role is 100% on-site at our Fictional City headquarters.",
            "Fictional City",
            "onsite",
        ),
        ("<p><strong>Location:</strong> Fictional City (hybrid)</p>", "Fictional City", "hybrid"),
        (
            "&lt;p&gt;&lt;strong&gt;Location:&lt;/strong&gt; Fictional City (hybrid)&lt;/p&gt;",
            "Fictional City",
            "hybrid",
        ),
    ],
)
def test_explicit_work_model_reliably_rejects_fully_remote(description, location, mode):
    record = normalize(description, location=location)
    assert record["work_mode"] == mode
    assert evaluate(record)["status"] == "mismatch"
    assert any(
        e["field"] == "work_mode" and e["kind"] != "source_field" for e in record["evidence"]
    )


def test_mandatory_presence_does_not_invent_exact_work_mode():
    record = normalize("Für diese Position ist eine regelmäßige Präsenz vor Ort erforderlich.")
    assert record["work_mode"] == "unknown"
    assert record["office_presence_required"] is True
    assert evaluate(record)["status"] == "mismatch"
    assert evaluate(record, modes=["hybrid", "remote"])["status"] == "unknown"


def test_explicit_residency_requirement_is_distinct_from_office_country():
    record = normalize(
        "Für diese Position berücksichtigen wir ausschließlich Bewerber:innen "
        "mit Wohnsitz in Deutschland."
    )
    assert record["eligibility_scope"] == "unknown"
    assert record["eligible_countries"] is None
    assert record["required_residence_countries"] == ["DE"]
    assert evaluate(record)["status"] == "unknown"
    result = evaluate_job(
        [{"record_id": "record-1", "version_id": "version-1", "data": record}],
        SearchProfile(country="SK", residence_country="SK", work_modes=["remote"]),
    )
    assert result["status"] == "mismatch"
    assert record["office_countries"] is None


@pytest.mark.parametrize(
    "description",
    [
        "",
        "Homeoffice-Möglichkeiten",
        "Remote-first setup",
        "We visit clients on-site every month.",
        "Our customers use a hybrid cloud model.",
        "Wir leben ein Hybrides Arbeitsmodell nicht mehr.",
        "We no longer live a hybrid working model.",
        "Für diese Position ist keine regelmäßige Präsenz vor Ort erforderlich.",
    ],
)
def test_ambiguous_or_negated_mentions_do_not_create_work_facts(description):
    record = normalize(description)
    assert record["work_mode"] == "unknown"
    assert record.get("office_presence_required") is None
    assert evaluate(record)["status"] == "unknown"


@pytest.mark.parametrize(
    "description",
    [
        "Für diese Position berücksichtigen wir ausschließlich Bewerber:innen "
        "mit Wohnsitz in Deutschland oder Österreich.",
        "Für diese Position berücksichtigen wir ausschließlich Bewerber:innen "
        "mit Wohnsitz in Deutschland, Österreich und der Schweiz.",
        "Unser Büro befindet sich in Deutschland.",
    ],
)
def test_partial_or_office_country_is_not_an_exhaustive_residency_list(description):
    record = normalize(description)
    assert record["eligibility_scope"] == "unknown"
    assert record["eligible_countries"] is None
    assert record["required_residence_countries"] is None
    assert evaluate(record)["status"] == "unknown"


def test_remote_flag_conflicting_with_mandatory_presence_is_uncertain():
    record = normalize(
        "Für diese Position ist eine regelmäßige Präsenz vor Ort erforderlich.",
        remote=True,
    )
    assert record["work_mode"] == "unknown"
    assert record.get("office_presence_required") is None
    assert evaluate(record, country=None)["status"] == "unknown"


@pytest.mark.parametrize(
    "description",
    [
        "Location: Fictional City (hybrid) or fully remote.",
        "Wir leben ein hybrides Arbeitsmodell oder arbeiten vollständig remote.",
    ],
)
def test_fully_remote_alternative_does_not_become_hybrid_only(description):
    record = normalize(description)
    assert record["work_mode"] == "unknown"
    assert record.get("office_presence_required") is None
    assert evaluate(record, country=None)["status"] == "unknown"


def test_emea_does_not_establish_candidate_country_permission():
    raw = {
        "id": 71,
        "url": "https://jobicy.com/jobs/fictional-emea",
        "jobTitle": "Python Developer",
        "companyName": "Fictional Example",
        "jobGeo": "EMEA",
        "jobDescription": "Our team is fully remote.",
    }
    record = NormalizedRecord.model_validate(normalize_jobicy(raw, NOW)).model_dump(mode="json")
    assert record["work_mode"] == "remote"
    assert record["eligible_countries"] is None
    result = evaluate(record)
    assert result["status"] == "unknown"
    assert any("EMEA" in reason["text"] and "SK" in reason["text"] for reason in result["reasons"])
