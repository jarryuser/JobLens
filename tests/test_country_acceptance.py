from copy import deepcopy
from datetime import UTC, datetime

import pytest

from joblens.adapters.jobicy import normalize_record
from joblens.filtering import SearchProfile, evaluate_job
from joblens.models import NormalizedRecord


def evaluate_geography(geography):
    raw = {
        "id": 71,
        "url": "https://jobicy.com/jobs/fictional-country-example",
        "jobTitle": "Python Developer",
        "companyName": "Fictional Example",
        "jobGeo": geography,
        "jobDescription": "<p>A fictional position for country matching checks</p>",
    }
    original = deepcopy(raw)
    normalized = normalize_record(raw, datetime(2026, 12, 11, tzinfo=UTC))
    record = NormalizedRecord.model_validate(normalized).model_dump(mode="json")
    result = evaluate_job(
        [{"record_id": "record-71", "version_id": "version-1", "data": record}],
        SearchProfile(country="SK", work_modes=["remote"]),
    )
    assert raw == original
    assert record["eligibility_raw"] == geography
    assert record["raw_payload"] == original
    assert record["employer_job_id"] is None
    assert not any(e["kind"].startswith("verified_employer") for e in record["evidence"])
    return record, result


@pytest.mark.parametrize("geography", ["UK", "U.K.", "uk", "  Uk  "])
def test_united_kingdom_alias_is_not_unknown_or_slovakia(geography):
    record, result = evaluate_geography(geography)
    assert record["eligibility_scope"] == "restricted"
    assert record["eligible_countries"] == ["GB"]
    assert result["status"] == "mismatch"
    assert any("GB" in reason["text"] for reason in result["reasons"])


@pytest.mark.parametrize("geography", ["USA", "US", "U.S.", "U.S.A."])
def test_united_states_aliases_are_exact_country_names(geography):
    record, result = evaluate_geography(geography)
    assert record["eligible_countries"] == ["US"]
    assert result["status"] == "mismatch"


@pytest.mark.parametrize(
    "geography,countries,status",
    [
        (
            "Canada,  Ireland,  Netherlands,  Portugal,  UK,  USA",
            ["CA", "GB", "IE", "NL", "PT", "US"],
            "mismatch",
        ),
        ("Denmark, Netherlands, Sweden, UK", ["DK", "GB", "NL", "SE"], "mismatch"),
        ("UK, Slovakia", ["GB", "SK"], "match"),
        ("Poland, Slovakia", ["PL", "SK"], "match"),
        ("uk, U.K., GB, United Kingdom", ["GB"], "mismatch"),
        ("Ukraine", ["UA"], "mismatch"),
    ],
)
def test_complete_country_lists_drive_slovakia_filter(geography, countries, status):
    record, result = evaluate_geography(geography)
    assert record["eligibility_scope"] == "restricted"
    assert record["eligible_countries"] == countries
    assert result["status"] == status


@pytest.mark.parametrize(
    "geography",
    [
        "EMEA",
        "Europe",
        "Slovakia, mystery",
        "UK, mystery",
        "Worldwide, UK",
        "UK, Europe",
        "Slovakia,",
        "UK / Slovakia",
        "UK and Slovakia",
        "UK-ish",
    ],
)
def test_incomplete_or_ambiguous_lists_do_not_become_partial_country_sets(geography):
    record, result = evaluate_geography(geography)
    assert record["eligibility_scope"] == "restricted"
    assert record["eligible_countries"] is None
    assert result["status"] == "unknown"


@pytest.mark.parametrize("geography", ["Worldwide", "Anywhere"])
def test_only_explicit_whole_value_worldwide_allows_slovakia(geography):
    record, result = evaluate_geography(geography)
    assert record["eligibility_scope"] == "unrestricted"
    assert record["eligible_countries"] is None
    assert result["status"] == "match"
