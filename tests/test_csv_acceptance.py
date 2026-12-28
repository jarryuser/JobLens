import csv
import io
import json
from copy import deepcopy

import pytest

from joblens.csv_export import write_csv

EXPECTED_COLUMNS = [
    "job_id",
    "dataset",
    "title",
    "company_name",
    "locations",
    "work_mode",
    "eligibility_scope",
    "eligible_countries",
    "sources",
    "source_urls",
    "employer_job_url",
    "dedup_status",
    "filter_status",
    "reasons",
    "demo_application_status",
    "last_seen_at",
]


def fictional_job(**changes):
    job = {
        "job_id": "fictional-job-1",
        "title": 'Python "Developer", Košice\nsecond line',
        "company_name": "Fictional Acme",
        "requires_review": False,
        "status": "unknown",
        "reasons": [{"code": "country_unknown", "status": "unknown", "text": "Нет данных"}],
        "demo_applications": [],
        "sources": [
            {"source": "fictional_b", "external_id": "2", "source_url": "https://example.com/b/2"},
            {"source": "fictional_a", "external_id": "1", "source_url": "https://example.com/a/1"},
        ],
        "export_fields": {
            "locations": ["Košice", "Remote Slovakia"],
            "work_mode": "remote",
            "eligibility_scope": "unknown",
            "eligible_countries": None,
            "employer_job_url": None,
            "dedup_status": "merged",
            "last_seen_at": "2026-12-11T12:30:00+01:00",
        },
    }
    return job | changes


def export(jobs, dataset="demo"):
    result = {"dataset": dataset, "jobs": jobs}
    stream = io.StringIO(newline="")
    summary = write_csv(result, stream)
    text = stream.getvalue()
    reader = csv.DictReader(io.StringIO(text, newline=""))
    return summary, reader.fieldnames, list(reader), text


def test_utf8_csv_roundtrip_preserves_values_and_all_attribution(tmp_path):
    job = fictional_job()
    summary, columns, rows, text = export([job])
    path = tmp_path / "fictional.csv"
    path.write_text(text, encoding="utf-8", newline="")
    with path.open(encoding="utf-8", newline="") as handle:
        disk_rows = list(csv.DictReader(handle))
    assert columns == EXPECTED_COLUMNS
    assert summary["written"] == 1
    assert disk_rows == rows
    assert len(rows) == 1
    assert rows[0]["title"] == job["title"]
    assert json.loads(rows[0]["locations"]) == ["Košice", "Remote Slovakia"]
    assert json.loads(rows[0]["sources"]) == ["fictional_a", "fictional_b"]
    assert json.loads(rows[0]["source_urls"]) == [
        "https://example.com/a/1",
        "https://example.com/b/2",
    ]
    assert json.loads(rows[0]["reasons"]) == job["reasons"]
    assert rows[0]["last_seen_at"] == "2026-12-11T11:30:00Z"


def test_unknown_values_are_distinct_from_known_empty_arrays():
    job = fictional_job()
    job["export_fields"]["locations"] = None
    job["export_fields"]["eligible_countries"] = []
    _, _, rows, _ = export([job], dataset="live")
    assert rows[0]["locations"] == "unknown"
    assert rows[0]["eligible_countries"] == "[]"
    assert rows[0]["employer_job_url"] == "unknown"
    assert rows[0]["dataset"] == "live"
    assert json.loads(rows[0]["demo_application_status"]) == []


@pytest.mark.parametrize(
    "value",
    [
        "=SUM(1,2)",
        "+1+1",
        "-1+1",
        "@SUM(A1)",
        "  =SUM(1,2)",
        "\t=1+1",
        "\r=1+1",
        "\n=1+1",
        "\u200b=1+1",
        "\x01  @SUM(A1)",
    ],
)
def test_formula_like_text_is_neutralized_without_altering_payload(value):
    job = fictional_job(title=value)
    before = deepcopy(job)
    _, _, rows, _ = export([job])
    assert rows[0]["title"] == "'" + value
    assert job == before


def test_json_arrays_remain_valid_even_with_formula_like_inner_text():
    job = fictional_job()
    job["export_fields"]["locations"] = ["=not a formula cell", '"quoted"\nKošice']
    job["reasons"] = [{"text": "@literal within JSON", "code": "fictional"}]
    _, _, rows, _ = export([job])
    assert json.loads(rows[0]["locations"]) == job["export_fields"]["locations"]
    assert json.loads(rows[0]["reasons"]) == job["reasons"]


def test_review_and_mismatch_rows_are_excluded_even_if_present_in_search_result():
    jobs = [
        fictional_job(job_id="match", status="match"),
        fictional_job(job_id="unknown", status="unknown"),
        fictional_job(job_id="review", status="match", requires_review=True),
        fictional_job(job_id="mismatch", status="mismatch"),
    ]
    summary, _, rows, _ = export(jobs)
    assert {row["job_id"] for row in rows} == {"match", "unknown"}
    assert summary == {"written": 2, "excluded_review": 1, "excluded_mismatch": 1}


def test_empty_export_has_header_and_does_not_mutate_input():
    summary, columns, rows, _ = export([])
    assert columns == EXPECTED_COLUMNS
    assert rows == []
    assert summary == {"written": 0, "excluded_review": 0, "excluded_mismatch": 0}
    result = {"dataset": "demo", "jobs": [fictional_job()]}
    before = deepcopy(result)
    write_csv(result, io.StringIO(newline=""))
    assert result == before


def test_application_statuses_are_explicit_and_deduplicated():
    job = fictional_job(
        demo_applications=[
            {"id": "fictional-app-1", "status": "applied"},
            {"id": "fictional-app-2", "status": "interview"},
            {"id": "fictional-app-3", "status": "applied"},
        ]
    )
    _, _, rows, _ = export([job])
    assert rows[0]["dataset"] == "demo"
    assert json.loads(rows[0]["demo_application_status"]) == ["applied", "interview"]
