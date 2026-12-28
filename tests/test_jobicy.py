from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from pydantic import ValidationError

from joblens.adapters import jobicy
from joblens.adapters.common import AdapterError
from joblens.models import NormalizedRecord

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)


@pytest.fixture
def raw():
    return {
        "id": 71,
        "url": "https://jobicy.com/jobs/fictional-role",
        "jobTitle": "Python Developer",
        "companyName": "Fictional Acme",
        "jobGeo": "Slovakia",
        "jobDescription": "<p>Build tools</p><p>Use PostgreSQL &amp; Python</p>",
        "pubDate": "2026-12-09T14:00:00+02:00",
        "expiryDate": "2027-01-01T00:00:00Z",
    }


def test_normalized_record_preserves_provenance_without_employer_identity(raw):
    record = NormalizedRecord.model_validate(jobicy.normalize_record(raw, NOW))
    assert record.external_id == "71"
    assert record.dataset == "live"
    assert record.source == "jobicy"
    assert record.raw_payload == raw
    assert record.work_mode == "remote"
    assert record.eligible_countries == ["SK"]
    assert record.eligibility_scope == "restricted"
    assert record.office_countries is None
    assert record.employer_job_id is None
    assert record.employer_job_url is None
    assert record.published_at == datetime(2026, 12, 9, 12, tzinfo=UTC)
    assert "tools" in record.description_text
    assert "PostgreSQL & Python" in record.description_text
    assert any(e.origin == "jobGeo" for e in record.evidence)


@pytest.mark.parametrize(
    ("geography", "scope", "countries"),
    [
        ("Anywhere", "unrestricted", None),
        ("Worldwide", "unrestricted", None),
        ("Europe", "restricted", None),
        ("EMEA", "restricted", None),
        ("Poland, Slovakia", "restricted", ["PL", "SK"]),
        ("United States", "restricted", ["US"]),
        ("Slovakia, Europe", "restricted", None),
        (None, "unknown", None),
        ("", "unknown", None),
    ],
)
def test_geography_is_separate_from_remote(raw, geography, scope, countries):
    result = jobicy.normalize_record(raw | {"jobGeo": geography}, NOW)
    assert result["work_mode"] == "remote"
    assert result["eligibility_scope"] == scope
    assert result["eligible_countries"] == countries
    assert result["eligibility_raw"] == geography


def test_missing_required_fields_remain_invalid_for_storage(raw):
    raw.pop("id")
    raw.pop("jobTitle")
    normalized = jobicy.normalize_record(raw, NOW)
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(normalized)


def test_invalid_optional_dates_do_not_invent_timezone(raw):
    record = jobicy.normalize_record(
        raw | {"pubDate": "2026-12-10 12:00:00", "expiryDate": "bad"}, NOW
    )
    assert record["published_at"] is None
    assert record["expires_at"] is None


def test_cursor_pagination_preserves_count_and_encodes_token(monkeypatch, raw):
    calls = []
    responses = iter(
        [
            {"jobs": [raw], "nextCursor": "a+b/c?= &"},
            {"jobs": [raw | {"id": 72}], "nextCursor": None},
        ]
    )

    def fetch(url):
        calls.append(url)
        return next(responses)

    monkeypatch.setattr(jobicy, "fetch_json", fetch)
    pages = list(jobicy.iter_pages(max_pages=3, page_size=2))
    assert len(pages) == 2
    assert parse_qs(urlparse(calls[0]).query) == {"count": ["2"]}
    assert parse_qs(urlparse(calls[1]).query) == {"count": ["2"], "cursor": ["a+b/c?= &"]}


def test_max_pages_limits_requests(monkeypatch, raw):
    calls = []

    def fetch(url):
        calls.append(url)
        return {"jobs": [raw], "nextCursor": "next"}

    monkeypatch.setattr(jobicy, "fetch_json", fetch)
    assert len(list(jobicy.iter_pages(max_pages=1))) == 1
    assert len(calls) == 1


@pytest.mark.parametrize(
    "payload", [{}, {"jobs": {}}, {"jobs": []}, {"jobs": [], "nextCursor": 5}, {"success": False}]
)
def test_invalid_response_raises_adapter_error(monkeypatch, payload):
    monkeypatch.setattr(jobicy, "fetch_json", lambda url: payload)
    with pytest.raises(AdapterError):
        list(jobicy.iter_pages())


def test_repeated_cursor_fails_instead_of_looping(monkeypatch, raw):
    monkeypatch.setattr(jobicy, "fetch_json", lambda url: {"jobs": [raw], "nextCursor": "same"})
    pages = jobicy.iter_pages(max_pages=4)
    assert len(next(pages)) == 1
    with pytest.raises(AdapterError, match="cursor"):
        next(pages)


def test_bad_individual_item_does_not_drop_neighbors(monkeypatch, raw):
    monkeypatch.setattr(jobicy, "fetch_json", lambda url: {"jobs": [raw, None], "nextCursor": None})
    page = next(jobicy.iter_pages())
    assert len(page) == 2
    NormalizedRecord.model_validate(page[0])
    with pytest.raises(ValidationError):
        NormalizedRecord.model_validate(page[1])


@pytest.mark.parametrize("kwargs", [{"page_size": 0}, {"page_size": 101}, {"max_pages": 0}])
def test_invalid_limits(kwargs):
    with pytest.raises(ValueError):
        list(jobicy.iter_pages(**kwargs))


@pytest.mark.parametrize(
    ("geography", "countries"),
    [
        ("UK", ["GB"]),
        (" u.k. ", ["GB"]),
        ("United Kingdom", ["GB"]),
        ("United   Kingdom", ["GB"]),
        ("GB", ["GB"]),
        ("gbr", ["GB"]),
        ("USA", ["US"]),
        ("u.s.", ["US"]),
        ("U.S.A.", ["US"]),
        ("US", ["US"]),
        (
            "Canada,  Ireland,  Netherlands,  Portugal,  UK,  USA",
            ["CA", "GB", "IE", "NL", "PT", "US"],
        ),
        ("Denmark,  Netherlands,  Sweden,  UK", ["DK", "GB", "NL", "SE"]),
        ("Poland, Slovakia", ["PL", "SK"]),
        ("uk, U.K., GB, United Kingdom, USA, US, U.S., U.S.A.", ["GB", "US"]),
        ("  sLoVaKiA , caNadA ", ["CA", "SK"]),
    ],
)
def test_country_aliases_and_complete_lists_preserve_raw_geography(raw, geography, countries):
    result = jobicy.normalize_record(raw | {"jobGeo": geography}, NOW)
    record = NormalizedRecord.model_validate(result)
    assert record.eligibility_scope == "restricted"
    assert record.eligible_countries == countries
    assert record.eligibility_raw == geography
    assert record.raw_payload["jobGeo"] == geography
    assert record.office_countries is None
    assert record.employer_job_id is None
    derived = next(e for e in record.evidence if e.kind == "country_normalization")
    assert derived.field == "eligible_countries"
    assert derived.origin == "jobGeo"
    assert derived.value == countries
    assert any(e.field == "eligibility_raw" and e.value == geography for e in record.evidence)


@pytest.mark.parametrize(
    "geography",
    [
        "Europe",
        "EMEA",
        "APAC",
        "UK, EMEA",
        "Slovakia, Europe",
        "UK, Atlantis",
        "UK, Anywhere",
        "Worldwide, UK",
        "Anywhere, Worldwide",
        "UK,,US",
        "UK,",
        ",UK",
        ",",
        "   ,  ",
        "UK/US",
        "UK and US",
        "UK & US",
        "Northern UK",
        "Not UK",
    ],
)
def test_partial_or_ambiguous_lists_do_not_invent_complete_country_restriction(raw, geography):
    result = jobicy.normalize_record(raw | {"jobGeo": geography}, NOW)
    assert result["eligibility_scope"] == "restricted"
    assert result["eligible_countries"] is None
    assert result["eligibility_raw"] == geography
    assert not any(e["kind"] == "country_normalization" for e in result["evidence"])


@pytest.mark.parametrize("geography", [" worldwide ", "ANYWHERE"])
def test_unrestricted_markers_only_apply_to_whole_value(raw, geography):
    result = jobicy.normalize_record(raw | {"jobGeo": geography}, NOW)
    assert result["eligibility_scope"] == "unrestricted"
    assert result["eligible_countries"] is None
    assert result["eligibility_raw"] == geography
