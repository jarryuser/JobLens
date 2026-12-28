import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from importlib.resources import files
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from joblens import dedup_storage, storage


@pytest.fixture
def blank_database_url():
    base = os.environ.get("JOBLENS_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set JOBLENS_TEST_DATABASE_URL for PostgreSQL integration tests")
    schema = f"test_dedup_{uuid4().hex}"
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        yield make_conninfo(base, options=f"-csearch_path={schema}")
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def database_url(blank_database_url):
    storage.initialize_database(blank_database_url)
    return blank_database_url


def record(source="demo_a", identity=True):
    value = {
        "dataset": "demo",
        "source": source,
        "external_id": "1",
        "source_url": f"https://example.com/{source}/jobs/1",
        "title": "Python Developer",
        "company_name": "Fictional Acme",
        "description_text": "Build fictional tools",
        "work_mode": "remote",
        "eligibility_scope": "restricted",
        "eligible_countries": ["SK"],
        "raw_payload": {"fictional": True},
        "evidence": [],
        "observed_at": "2026-12-10T10:00:00Z",
    }
    if identity:
        value.update(employer_identity_namespace="ats:fictional", employer_job_id="position-1")
        value["evidence"] = [
            {
                "field": "employer_job_id",
                "kind": "verified_employer_identity",
                "value": {"namespace": "ats:fictional", "id": "position-1"},
                "origin": "https://fictional.example/jobs/position-1",
            }
        ]
    return value


def put(database_url, value):
    result = storage.import_records(
        database_url, [value], dataset=value["dataset"], source=value["source"]
    )
    assert result["rejected"] == 0
    return result


def test_merge_keeps_originals_history_and_attribution(database_url):
    put(database_url, record())
    put(database_url, record("demo_b"))
    result = dedup_storage.run_dedup(database_url, dataset="demo")
    assert result["merged_jobs"] == 1
    assert result["jobs"] == 1
    counts = storage.get_stats(database_url)["counts"]
    assert counts["source_records"] == counts["record_versions"] == 2
    jobs = dedup_storage.list_jobs(database_url, dataset="demo")
    assert len(jobs["jobs"][0]["sources"]) == 2
    decisions = dedup_storage.list_decisions(database_url, dataset="demo")
    assert decisions["count"] == 1
    decision = decisions["decisions"][0]
    assert decision["outcome"] == "merge"
    assert len(decision["previous_memberships"]) == 2
    json.dumps(jobs)
    json.dumps(decisions)
    repeated = dedup_storage.run_dedup(database_url, dataset="demo")
    assert repeated["merged_jobs"] == repeated["new_decisions"] == 0


def test_update_marks_decision_stale_and_conflicting_group_for_review(database_url):
    put(database_url, record())
    other = record("demo_b")
    put(database_url, other)
    dedup_storage.run_dedup(database_url, dataset="demo")
    other.update(eligible_countries=["PL"], observed_at="2026-12-10T11:00:00Z")
    put(database_url, other)
    assert dedup_storage.list_decisions(database_url, dataset="demo")["decisions"][0]["stale"]
    assert dedup_storage.list_jobs(database_url, dataset="demo")["jobs"][0]["requires_review"]
    result = dedup_storage.run_dedup(database_url, dataset="demo")
    assert result["jobs"] == result["requires_review"] == 1
    assert result["merged_jobs"] == 0
    assert result["outcomes"]["insufficient_evidence"] == 1
    other.update(eligible_countries=["SK"], observed_at="2026-12-10T12:00:00Z")
    put(database_url, other)
    restored = dedup_storage.run_dedup(database_url, dataset="demo")
    assert restored["requires_review"] == 0
    assert dedup_storage.list_decisions(database_url, dataset="demo")["count"] == 3


def test_unchanged_or_stale_observation_does_not_invalidate_decision(database_url):
    first = record()
    put(database_url, first)
    put(database_url, record("demo_b"))
    dedup_storage.run_dedup(database_url, dataset="demo")
    put(database_url, first | {"observed_at": "2026-12-10T11:00:00Z"})
    put(database_url, first | {"observed_at": "2026-12-09T10:00:00Z", "title": "Old title"})
    assert not dedup_storage.list_decisions(database_url, dataset="demo")["decisions"][0]["stale"]
    assert not dedup_storage.list_jobs(database_url, dataset="demo")["jobs"][0]["requires_review"]


def test_transitive_proof_cannot_bypass_unconfirmed_pair(database_url):
    first, middle, last = record(), record("demo_b"), record("demo_c", identity=False)
    url = "https://fictional.example/jobs/url-only-position"
    for value in (middle, last):
        value["employer_job_url"] = url
        value["evidence"].append(
            {
                "field": "employer_job_url",
                "kind": "verified_employer_url",
                "value": url,
                "origin": url,
            }
        )
    for value in (first, middle, last):
        put(database_url, value)
    result = dedup_storage.run_dedup(database_url, dataset="demo")
    assert result["jobs"] == 2
    assert result["merged_jobs"] == 1
    assert any(
        d["reason_code"] == "group_not_confirmed"
        for d in dedup_storage.list_decisions(database_url, dataset="demo")["decisions"]
    )


def test_changed_third_member_invalidates_group_guard_and_keeps_merge_audit(database_url):
    first, third = record(), record("demo_c")
    url = "https://fictional.example/jobs/common-position"

    def attest_url(value):
        value["employer_job_url"] = url
        value["evidence"].append(
            {
                "field": "employer_job_url",
                "kind": "verified_employer_url",
                "value": url,
                "origin": url,
            }
        )

    attest_url(first)
    put(database_url, first)
    put(database_url, third)
    dedup_storage.run_dedup(database_url, dataset="demo")
    second = record("demo_b", identity=False)
    attest_url(second)
    put(database_url, second)
    blocked = dedup_storage.run_dedup(database_url, dataset="demo")
    assert blocked["jobs"] == 2
    old_guards = [
        d
        for d in dedup_storage.list_decisions(database_url, dataset="demo")["decisions"]
        if d["reason_code"] == "group_not_confirmed"
    ]
    assert old_guards
    attest_url(third)
    third["observed_at"] = "2026-12-10T11:00:00Z"
    put(database_url, third)
    by_id = {
        d["id"]: d for d in dedup_storage.list_decisions(database_url, dataset="demo")["decisions"]
    }
    assert all(by_id[d["id"]]["stale"] for d in old_guards)
    merged = dedup_storage.run_dedup(database_url, dataset="demo")
    assert merged["jobs"] == 1
    decisions = dedup_storage.list_decisions(database_url, dataset="demo")["decisions"]
    assert any(d["outcome"] == "merge" and len(d["previous_memberships"]) == 3 for d in decisions)
    assert dedup_storage.run_dedup(database_url, dataset="demo")["new_decisions"] == 0


def test_current_group_conflict_does_not_report_successful_pair_merges(database_url):
    for source in ("demo_a", "demo_b", "demo_c"):
        put(database_url, record(source))
    assert dedup_storage.run_dedup(database_url, dataset="demo")["jobs"] == 1
    changed = record("demo_c") | {"work_mode": "onsite", "observed_at": "2026-12-10T11:00:00Z"}
    put(database_url, changed)
    result = dedup_storage.run_dedup(database_url, dataset="demo")
    assert result["outcomes"]["merge"] == 0
    assert result["requires_review"] == 1


def test_canonical_position_url_selects_candidate_with_different_titles(database_url):
    first, second = record(identity=False), record("demo_b", identity=False)
    second["title"] = "Different role wording"
    for value, url in (
        (first, "https://fictional.example/jobs/position/"),
        (second, "https://fictional.example/jobs/position"),
    ):
        value["employer_job_url"] = url
        value["evidence"] = [
            {
                "field": "employer_job_url",
                "kind": "verified_employer_url",
                "value": url,
                "origin": url,
            }
        ]
        put(database_url, value)
    result = dedup_storage.run_dedup(database_url, dataset="demo")
    assert result["candidates"] == result["merged_jobs"] == 1


def test_same_text_without_proof_is_not_merged_and_datasets_stay_separate(database_url):
    for source in ("demo_a", "demo_b"):
        put(database_url, record(source, identity=False))
    live = record("jobicy") | {"dataset": "live"}
    put(database_url, live)
    result = dedup_storage.run_dedup(database_url, dataset="demo")
    assert result["outcomes"]["insufficient_evidence"] == 1
    assert result["merged_jobs"] == 0
    assert dedup_storage.list_jobs(database_url, dataset="live")["count"] == 1
    assert dedup_storage.list_decisions(database_url, dataset="live")["count"] == 0


def test_historical_pair_is_rechecked_after_title_and_company_change(database_url):
    first, other = record(identity=False), record("demo_b", identity=False)
    put(database_url, first)
    put(database_url, other)
    dedup_storage.run_dedup(database_url, dataset="demo")
    other.update(
        title="Unrelated title",
        company_name="Other fictional company",
        observed_at="2026-12-10T11:00:00Z",
    )
    put(database_url, other)
    result = dedup_storage.run_dedup(database_url, dataset="demo")
    assert result["candidates"] == result["new_decisions"] == 1


def test_candidate_cap_aborts_without_partial_decisions(database_url, monkeypatch):
    for source in ("demo_a", "demo_b", "demo_c"):
        put(database_url, record(source))
    monkeypatch.setattr(dedup_storage, "MAX_CANDIDATES", 1)
    with pytest.raises(storage.StorageError, match="Too many"):
        dedup_storage.run_dedup(database_url, dataset="demo")
    assert dedup_storage.list_decisions(database_url, dataset="demo")["count"] == 0
    assert dedup_storage.list_jobs(database_url, dataset="demo")["count"] == 3


def test_concurrent_dedup_runs_do_not_duplicate_history(database_url):
    put(database_url, record())
    put(database_url, record("demo_b"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: dedup_storage.run_dedup(database_url, dataset="demo"), range(2))
        )
    assert sum(result["merged_jobs"] for result in results) == 1
    assert dedup_storage.list_decisions(database_url, dataset="demo")["count"] == 1


def test_upgrade_v1_preserves_records_and_checksums(blank_database_url):
    migration = files("joblens").joinpath("migrations/001_initial.sql").read_text()
    with psycopg.connect(blank_database_url) as conn:
        conn.execute(
            "CREATE TABLE schema_migrations (version integer PRIMARY KEY, "
            "checksum text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
        conn.execute(migration)
        conn.execute(
            "INSERT INTO schema_migrations (version, checksum) VALUES (1, %s)",
            (hashlib.sha256(migration.encode()).hexdigest(),),
        )
    put(blank_database_url, record())
    before = deepcopy(storage.get_stats(blank_database_url)["counts"])
    storage.initialize_database(blank_database_url)
    storage.initialize_database(blank_database_url)
    assert storage.get_stats(blank_database_url)["counts"] == before
    with psycopg.connect(blank_database_url, row_factory=dict_row) as conn:
        assert conn.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"] == 3
    assert not dedup_storage.list_jobs(blank_database_url, dataset="demo")["jobs"][0][
        "requires_review"
    ]
