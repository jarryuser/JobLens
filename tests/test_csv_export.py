import csv
import io
import json
from copy import deepcopy

import pytest

from joblens.csv_export import CSV_COLUMNS, write_csv


@pytest.fixture
def job():
    return {
        "job_id": "job-1",
        "title": 'Python "Developer", Košice\nВакансия',
        "company_name": "Fictional Acme",
        "requires_review": False,
        "status": "unknown",
        "reasons": [{"code": "country_unknown", "text": 'Условие «Europe», "уточнить"'}],
        "sources": [
            {"source": "board_b", "source_url": "https://example.com/b/1"},
            {"source": "board_a", "source_url": "https://example.com/a/1"},
            {"source": "board_a", "source_url": "https://example.com/a/1"},
        ],
        "demo_applications": [{"status": "applied"}, {"status": "applied"}],
        "export_fields": {
            "locations": ["Košice", "Remote Slovakia"],
            "work_mode": "remote",
            "eligibility_scope": "restricted",
            "eligible_countries": None,
            "employer_job_url": None,
            "dedup_status": "merged",
            "last_seen_at": "2026-12-11T12:00:00+01:00",
        },
    }


def render(jobs, dataset="demo"):
    output = io.StringIO(newline="")
    summary = write_csv({"dataset": dataset, "jobs": jobs}, output)
    return output.getvalue(), summary


def test_roundtrip_preserves_multiline_unicode_quotes_and_json(job):
    before = deepcopy(job)
    content, summary = render([job])
    assert content.startswith('"job_id","dataset",')
    assert content.endswith("\r\n")
    row = list(csv.DictReader(io.StringIO(content, newline="")))[0]
    assert tuple(row) == CSV_COLUMNS
    assert row["title"] == job["title"]
    assert row["dataset"] == "demo"
    assert json.loads(row["locations"]) == ["Košice", "Remote Slovakia"]
    assert json.loads(row["reasons"]) == job["reasons"]
    assert json.loads(row["sources"]) == ["board_a", "board_b"]
    assert json.loads(row["source_urls"]) == ["https://example.com/a/1", "https://example.com/b/1"]
    assert json.loads(row["demo_application_status"]) == ["applied"]
    assert row["last_seen_at"] == "2026-12-11T11:00:00Z"
    assert row["eligible_countries"] == row["employer_job_url"] == "unknown"
    assert summary == {"written": 1, "excluded_review": 0, "excluded_mismatch": 0}
    assert job == before


@pytest.mark.parametrize(
    "text",
    [
        "=1+1",
        "+SUM(A1)",
        "-1",
        "@SUM(A1)",
        "  =1",
        "\ttext",
        "\rtext",
        "\ntext",
        "\x00 =1",
        "\u200b=1",
        " \ufeff+1",
    ],
)
def test_formula_like_text_gets_prefix_without_changing_original(job, text):
    job["title"] = text
    content, _ = render([job])
    row = next(csv.DictReader(io.StringIO(content, newline="")))
    assert row["title"] == "'" + text
    assert job["title"] == text


def test_json_values_are_not_modified_by_formula_protection(job):
    job["export_fields"]["locations"] = ["=1", "\tformula"]
    job["reasons"] = [{"text": "=SUM(A1)"}]
    content, _ = render([job])
    row = next(csv.DictReader(io.StringIO(content, newline="")))
    assert json.loads(row["locations"]) == ["=1", "\tformula"]
    assert json.loads(row["reasons"]) == [{"text": "=SUM(A1)"}]


def test_review_and_mismatch_are_always_excluded(job):
    blocked = deepcopy(job) | {"job_id": "blocked", "requires_review": True}
    mismatch = deepcopy(job) | {"job_id": "mismatch", "status": "mismatch"}
    content, summary = render([blocked, job, mismatch])
    rows = list(csv.DictReader(io.StringIO(content)))
    assert len(rows) == 1 and rows[0]["job_id"] == "job-1"
    assert summary == {"written": 1, "excluded_review": 1, "excluded_mismatch": 1}


def test_known_empty_lists_differ_from_unknown(job):
    job["export_fields"]["locations"] = []
    job["demo_applications"] = []
    content, _ = render([job])
    row = next(csv.DictReader(io.StringIO(content)))
    assert row["locations"] == "[]"
    assert row["eligible_countries"] == "unknown"
    assert row["demo_application_status"] == "[]"


def test_order_is_stable_and_empty_export_has_header(job):
    second = deepcopy(job) | {"job_id": "job-2"}
    assert render([second, job])[0] == render([job, second])[0]
    content, summary = render([])
    assert list(csv.reader(io.StringIO(content))) == [list(CSV_COLUMNS)]
    assert summary["written"] == 0


def test_naive_timestamp_is_rejected(job):
    job["export_fields"]["last_seen_at"] = "2026-12-11T12:00:00"
    with pytest.raises(ValueError, match="timezone"):
        render([job])
