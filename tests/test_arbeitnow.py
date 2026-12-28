from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from joblens.adapters import arbeitnow
from joblens.adapters.common import AdapterError
from joblens.models import NormalizedRecord


def raw_record(**changes):
    return {
        "slug": "fictional-python-1",
        "title": "Python Developer",
        "company_name": "Fictional Acme",
        "url": "https://www.arbeitnow.com/jobs/fictional-python-1",
        "description": "<p>Build APIs</p><p>Use SQL &amp; Python</p>",
        "remote": True,
        "location": "Košice",
        "created_at": 1796904000,
    } | changes


def page(records, next_url=None):
    return {"data": records, "links": {"next": next_url}}


def test_normalization_preserves_provenance_without_inventing_eligibility():
    raw = raw_record()
    result = arbeitnow.normalize_record(raw, datetime(2026, 12, 10, tzinfo=UTC))
    record = NormalizedRecord.model_validate(result)
    assert record.dataset == "live"
    assert record.external_id == raw["slug"]
    assert record.work_mode == "remote"
    assert "Build APIs" in record.description_text
    assert "Use SQL & Python" in record.description_text
    assert record.location_raw == "Košice"
    assert record.office_cities is None
    assert record.eligible_countries is None
    assert record.eligibility_scope == "unknown"
    assert record.employer_job_id is None
    assert record.employer_job_url is None
    assert record.availability == "unknown"
    assert record.published_at.tzinfo == UTC
    assert record.raw_payload == raw
    assert any(e.origin == "remote" and e.value is True for e in record.evidence)


@pytest.mark.parametrize("remote", [False, None, "true", 1])
def test_only_boolean_true_confirms_remote(remote):
    record = arbeitnow.normalize_record(raw_record(remote=remote), datetime.now(UTC))
    assert record["work_mode"] == "unknown"


def test_missing_optional_data_is_unknown():
    result = arbeitnow.normalize_record(
        raw_record(description=None, created_at="invalid", location=7), datetime.now(UTC)
    )
    record = NormalizedRecord.model_validate(result)
    assert record.description_text is None
    assert record.published_at is None
    assert record.location_raw is None


def test_explicit_residency_and_hybrid_conditions_preserve_provenance():
    raw = raw_record(
        remote=False,
        description=(
            "<p>Wir leben ein Hybrides Arbeitsmodell.</p>"
            "<p>Für diese Position berücksichtigen wir ausschließlich Bewerber:innen "
            "mit Wohnsitz in Deutschland.</p>"
        ),
    )
    normalized = arbeitnow.normalize_record(raw, datetime.now(UTC))
    assert normalized["work_mode"] == "hybrid"
    assert normalized["office_presence_required"] is True
    assert normalized["required_residence_countries"] == ["DE"]
    assert normalized["eligible_countries"] is None
    assert normalized["raw_payload"] == raw
    assert any(e["kind"] == "explicit_work_condition" for e in normalized["evidence"])


def test_page_following_and_local_sample_limit(monkeypatch):
    next_url = arbeitnow.ENDPOINT + "?page=2"
    responses = {
        arbeitnow.ENDPOINT: page([raw_record(), raw_record(slug="second")], next_url),
        next_url: page([raw_record(slug="third")]),
    }
    calls = []

    def fetch(url):
        calls.append(url)
        return responses[url]

    monkeypatch.setattr(arbeitnow, "fetch_json", fetch)
    pages = list(arbeitnow.iter_pages(max_pages=2, page_size=1))
    assert calls == [arbeitnow.ENDPOINT, next_url]
    assert [[r["external_id"] for r in p] for p in pages] == [["fictional-python-1"], ["third"]]


def test_max_pages_does_not_fetch_next_page(monkeypatch):
    calls = []

    def fetch(url):
        calls.append(url)
        return page([raw_record()], arbeitnow.ENDPOINT + "?page=2")

    monkeypatch.setattr(arbeitnow, "fetch_json", fetch)
    assert len(list(arbeitnow.iter_pages())) == 1
    assert len(calls) == 1


@pytest.mark.parametrize(
    "response", [{}, {"data": {}}, {"data": [], "links": {}}, {"data": [], "links": None}]
)
def test_invalid_response_fails_explicitly(monkeypatch, response):
    monkeypatch.setattr(arbeitnow, "fetch_json", lambda url: response)
    with pytest.raises(AdapterError):
        list(arbeitnow.iter_pages())


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/api/job-board-api?page=2",
        "http://www.arbeitnow.com/api/job-board-api?page=2",
        "https://www.arbeitnow.com/other",
        "https://user:secret@www.arbeitnow.com/api/job-board-api",
        "https://www.arbeitnow.com:444/api/job-board-api",
        "https://[bad",
        123,
    ],
)
def test_untrusted_pagination_is_rejected(monkeypatch, url):
    monkeypatch.setattr(arbeitnow, "fetch_json", lambda _: page([], url))
    with pytest.raises(AdapterError):
        list(arbeitnow.iter_pages(max_pages=2))


def test_cycle_is_detected_before_repeated_request(monkeypatch):
    calls = []

    def fetch(url):
        calls.append(url)
        return page([], arbeitnow.ENDPOINT)

    monkeypatch.setattr(arbeitnow, "fetch_json", fetch)
    with pytest.raises(AdapterError, match="cycle"):
        list(arbeitnow.iter_pages(max_pages=2))
    assert calls == [arbeitnow.ENDPOINT]


def test_invalid_individual_entries_are_kept_for_storage_rejection(monkeypatch):
    monkeypatch.setattr(arbeitnow, "fetch_json", lambda _: page([raw_record(slug=None), 123]))
    result = list(arbeitnow.iter_pages())[0]
    assert len(result) == 2
    for record in result:
        with pytest.raises(ValidationError):
            NormalizedRecord.model_validate(record)


@pytest.mark.parametrize("options", [{"max_pages": 0}, {"page_size": 0}, {"max_pages": True}])
def test_invalid_bounds(options):
    with pytest.raises(ValueError):
        list(arbeitnow.iter_pages(**options))
