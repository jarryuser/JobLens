import csv
import json
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from joblens.applications import add_demo_application
from joblens.dedup_demo import dedup_demo_records
from joblens.dedup_storage import run_dedup
from joblens.demo import demo_records
from joblens.exporting import export_csv
from joblens.filtering import SearchProfile
from joblens.search import search_jobs
from joblens.storage import import_records, initialize_database


@pytest.fixture
def database_url():
    base = os.environ.get("JOBLENS_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set JOBLENS_TEST_DATABASE_URL for PostgreSQL integration tests")
    schema = f"test_search_{uuid4().hex}"
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    url = make_conninfo(base, options=f"-csearch_path={schema}")
    try:
        initialize_database(url)
        yield url
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def load(url, grouped):
    for source, records in grouped.items():
        result = import_records(url, records, dataset="demo", source=source)
        assert result["rejected"] == 0


def test_search_explains_known_mismatch_and_unknown(database_url):
    load(database_url, demo_records())
    profile = SearchProfile(cities=["Košice"], country="sk")
    result = search_jobs(database_url, dataset="demo", profile=profile)
    assert result["counts"] == {"match": 2, "mismatch": 1, "unknown": 1}
    assert result["total"] == 4 and result["returned"] == 3
    audit = search_jobs(database_url, dataset="demo", profile=profile, include_mismatches=True)
    rejected = next(j for j in audit["jobs"] if j["status"] == "mismatch")
    assert any("PL" in reason["text"] for reason in rejected["reasons"])
    assert all(
        evidence["record_id"] and evidence["version_id"]
        for job in audit["jobs"]
        for reason in job["reasons"]
        for evidence in reason["evidence"]
    )
    json.dumps(audit)


def test_application_survives_merge_and_hides_group(database_url):
    grouped = dedup_demo_records()
    for source in grouped:
        grouped[source] = grouped[source][:1]
    load(database_url, grouped)
    add_demo_application(database_url, source="demo_dedup_a", external_id="confirmed")
    assert run_dedup(database_url, dataset="demo")["merged_jobs"] == 1
    result = search_jobs(database_url, dataset="demo", profile=SearchProfile())
    assert result["returned"] == 1
    job = result["jobs"][0]
    assert len(job["sources"]) == 2 and len(job["demo_applications"]) == 1
    assert any(r["code"] == "already_applied" for r in job["reasons"])
    json.dumps(result)
    hidden = search_jobs(database_url, dataset="demo", profile=SearchProfile(hide_applied=True))
    assert hidden["returned"] == 0 and hidden["counts"]["mismatch"] == 1


def test_review_group_cannot_be_reported_as_match(database_url):
    load(database_url, dedup_demo_records())
    run_dedup(database_url, dataset="demo")
    load(database_url, dedup_demo_records("conflicting"))
    run_dedup(database_url, dataset="demo")
    result = search_jobs(
        database_url, dataset="demo", profile=SearchProfile(country="SK"), include_mismatches=True
    )
    review = next(job for job in result["jobs"] if job["requires_review"])
    assert review["status"] == "unknown"
    assert {r["code"] for r in review["reasons"]} >= {
        "dedup_requires_review",
        "conflicting_sources",
    }


def test_live_search_never_inherits_demo_application(database_url):
    grouped = demo_records()
    load(database_url, grouped)
    add_demo_application(database_url, source="demo_board_a", external_id="101")
    live = grouped["demo_board_a"][0] | {"dataset": "live", "source": "jobicy"}
    import_records(database_url, [live], dataset="live", source="jobicy")
    result = search_jobs(database_url, dataset="live", profile=SearchProfile(hide_applied=True))
    assert result["returned"] == 1
    assert result["jobs"][0]["demo_applications"] == []
    assert not any(reason["code"] == "already_applied" for reason in result["jobs"][0]["reasons"])


def test_export_preserves_merged_attribution_and_demo_status(database_url, tmp_path):
    grouped = dedup_demo_records()
    load(database_url, {source: records[:1] for source, records in grouped.items()})
    add_demo_application(database_url, source="demo_dedup_a", external_id="confirmed")
    run_dedup(database_url, dataset="demo")
    path = tmp_path / "demo.csv"
    result = export_csv(
        database_url, dataset="demo", profile=SearchProfile(country="SK"), output=path
    )
    assert result["written"] == 1
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1 and rows[0]["dedup_status"] == "merged"
    assert len(json.loads(rows[0]["source_urls"])) == 2
    assert json.loads(rows[0]["demo_application_status"]) == ["applied"]
    assert rows[0]["last_seen_at"].endswith("Z")


def test_export_excludes_review_even_when_search_returns_unknown(database_url, tmp_path):
    grouped = dedup_demo_records()
    load(database_url, {source: records[:1] for source, records in grouped.items()})
    run_dedup(database_url, dataset="demo")
    changed = dedup_demo_records("conflicting")
    load(database_url, {source: records[:1] for source, records in changed.items()})
    path = tmp_path / "review.csv"
    result = export_csv(
        database_url, dataset="demo", profile=SearchProfile(country="SK"), output=path
    )
    assert result["written"] == 0 and result["excluded_review"] == 1
    with path.open(encoding="utf-8", newline="") as stream:
        assert list(csv.DictReader(stream)) == []


def test_export_uses_same_filter_counts_and_retains_unknown(database_url, tmp_path):
    load(database_url, demo_records())
    profile = SearchProfile(cities=["Košice"], country="SK")
    path = tmp_path / "filtered.csv"
    result = export_csv(database_url, dataset="demo", profile=profile, output=path)
    assert result["written"] == 3 and result["excluded_mismatch"] == 1
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {row["filter_status"] for row in rows} == {"match", "unknown"}


def test_extended_profile_is_used_by_search_and_csv(database_url, tmp_path):
    value = demo_records()["demo_board_b"][0] | {
        "source": "demo_profile",
        "external_id": "conditional-role",
        "eligible_countries": None,
        "eligible_country_inclusions": ["SK"],
        "work_authorization_requirement": "residence_country",
    }
    load(database_url, {"demo_profile": [value]})
    unset = search_jobs(
        database_url, dataset="demo", profile=SearchProfile(country="SK", work_modes=["remote"])
    )
    assert unset["counts"]["unknown"] == 1
    allowed = SearchProfile(
        country="SK",
        work_modes=["remote"],
        residence_country="SK",
        work_authorization={"SK": "yes", "DE": "yes"},
    )
    found = search_jobs(database_url, dataset="demo", profile=allowed)
    assert found["counts"]["match"] == 1
    authorization = next(
        reason
        for reason in found["jobs"][0]["reasons"]
        if reason["code"] == "work_authorization_match"
    )
    assert authorization["profile_evidence"]["work_authorization"] == {"SK": "yes"}
    path = tmp_path / "profile.csv"
    assert export_csv(database_url, dataset="demo", profile=allowed, output=path)["written"] == 1
    with path.open(encoding="utf-8", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["filter_status"] == "match"
    assert any(
        reason["code"] == "work_authorization_match" for reason in json.loads(row["reasons"])
    )
    denied = search_jobs(
        database_url,
        dataset="demo",
        profile=SearchProfile(
            country="SK",
            residence_country="SK",
            work_authorization={"SK": "no"},
        ),
    )
    assert denied["returned"] == 0 and denied["counts"]["mismatch"] == 1


def test_work_country_does_not_fill_residence_in_database_search(database_url):
    value = demo_records()["demo_board_b"][0] | {
        "source": "demo_residence",
        "required_residence_countries": ["DE"],
        "eligibility_scope": "unrestricted",
        "eligible_countries": None,
    }
    load(database_url, {"demo_residence": [value]})
    unset = search_jobs(database_url, dataset="demo", profile=SearchProfile(country="SK"))
    assert unset["counts"]["unknown"] == 1
    mismatch = search_jobs(
        database_url, dataset="demo", profile=SearchProfile(country="SK", residence_country="SK")
    )
    assert mismatch["counts"]["mismatch"] == 1
    match = search_jobs(
        database_url, dataset="demo", profile=SearchProfile(country="SK", residence_country="DE")
    )
    assert match["counts"]["match"] == 1
