import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from importlib.resources import files
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from joblens import applications, dedup_storage, storage


@pytest.fixture
def blank_database_url():
    base = os.environ.get("JOBLENS_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set JOBLENS_TEST_DATABASE_URL for PostgreSQL integration tests")
    schema = f"test_applications_{uuid4().hex}"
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


def record(source="demo_a", dataset="demo"):
    return {
        "dataset": dataset,
        "source": source,
        "external_id": "1",
        "source_url": f"https://example.com/{source}/jobs/1",
        "title": "Python Developer",
        "company_name": "Fictional Acme",
        "work_mode": "remote",
        "eligibility_scope": "restricted",
        "eligible_countries": ["SK"],
        "employer_identity_namespace": "demo:fictional",
        "employer_job_id": "position-1",
        "evidence": [
            {
                "field": "employer_job_id",
                "kind": "verified_employer_identity",
                "value": {"namespace": "demo:fictional", "id": "position-1"},
                "origin": "https://fictional.example/jobs/position-1",
            }
        ],
        "raw_payload": {"fictional": True},
        "observed_at": "2026-12-11T10:00:00Z",
    }


def put(url, value):
    result = storage.import_records(url, [value], dataset=value["dataset"], source=value["source"])
    assert result["rejected"] == 0


def test_add_is_immutable_and_idempotent(database_url):
    put(database_url, record())
    first = applications.add_demo_application(
        database_url,
        source="demo_a",
        external_id="1",
        applied_at=datetime(2026, 12, 10, tzinfo=UTC),
    )
    repeated = applications.add_demo_application(
        database_url,
        source="demo_a",
        external_id="1",
        status="offer",
        applied_at=datetime(2026, 12, 11, tzinfo=UTC),
    )
    assert first["created"] is True
    assert repeated["created"] is False
    assert first["application"] == repeated["application"]
    assert repeated["application"]["status"] == "applied"
    result = applications.list_demo_applications(database_url)
    assert result["count"] == 1
    assert result["applications"][0]["demo"] is True
    json.dumps(result)


def test_merge_and_later_conflict_preserve_application(database_url):
    put(database_url, record())
    put(database_url, record("demo_b"))
    first = applications.add_demo_application(database_url, source="demo_a", external_id="1")
    assert dedup_storage.run_dedup(database_url, dataset="demo")["merged_jobs"] == 1
    rows = applications.list_demo_applications(database_url)["applications"]
    assert len(rows) == 1
    assert rows[0]["id"] == first["application"]["id"]
    merged = dedup_storage.list_jobs(database_url, dataset="demo")["jobs"][0]
    assert rows[0]["job_id"] == merged["job_id"]
    updated = record("demo_b") | {
        "eligible_countries": ["PL"],
        "observed_at": "2026-12-11T11:00:00Z",
    }
    put(database_url, updated)
    assert dedup_storage.run_dedup(database_url, dataset="demo")["requires_review"] == 1
    assert applications.list_demo_applications(database_url)["applications"] == rows


def test_live_record_and_unknown_record_are_rejected(database_url):
    put(database_url, record("jobicy", "live"))
    for source in ("jobicy", "missing"):
        with pytest.raises(ValueError, match="Demonstration source record not found"):
            applications.add_demo_application(database_url, source=source, external_id="1")
    assert applications.list_demo_applications(database_url)["count"] == 0


def test_database_constraints_reject_live_reference(database_url):
    put(database_url, record("jobicy", "live"))
    with psycopg.connect(database_url) as conn:
        record_id = conn.execute("SELECT id FROM source_records").fetchone()[0]
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with psycopg.connect(database_url) as conn:
            conn.execute(
                "INSERT INTO demo_applications (id,source_record_id,status,applied_at) "
                "VALUES (%s,%s,'applied',now())",
                (uuid4(), record_id),
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(database_url) as conn:
            conn.execute(
                "INSERT INTO demo_applications (id,source_record_id,dataset,status,applied_at) "
                "VALUES (%s,%s,'live','applied',now())",
                (uuid4(), record_id),
            )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"status": "withdrawn"},
        {"applied_at": datetime(2026, 12, 11)},
        {"source": " "},
        {"external_id": " "},
    ],
)
def test_invalid_application_input_is_rejected_before_connection(kwargs):
    values = {"source": "demo_a", "external_id": "1"} | kwargs
    with pytest.raises(ValueError):
        applications.add_demo_application("not a database URL", **values)


def test_concurrent_repeats_create_one_application(database_url):
    put(database_url, record())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: applications.add_demo_application(
                    database_url, source="demo_a", external_id="1"
                ),
                range(2),
            )
        )
    assert sorted(result["created"] for result in results) == [False, True]
    assert applications.list_demo_applications(database_url)["count"] == 1


def test_upgrade_v2_preserves_existing_records(blank_database_url):
    with psycopg.connect(blank_database_url) as conn:
        conn.execute(
            "CREATE TABLE schema_migrations (version integer PRIMARY KEY, "
            "checksum text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
        for version, filename in ((1, "001_initial.sql"), (2, "002_dedup.sql")):
            migration = files("joblens").joinpath(f"migrations/{filename}").read_text()
            conn.execute(migration)
            conn.execute(
                "INSERT INTO schema_migrations (version,checksum) VALUES (%s,%s)",
                (version, hashlib.sha256(migration.encode()).hexdigest()),
            )
    put(blank_database_url, record())
    before = storage.get_stats(blank_database_url)["counts"]
    storage.initialize_database(blank_database_url)
    storage.initialize_database(blank_database_url)
    assert storage.get_stats(blank_database_url)["counts"] == before
    applications.add_demo_application(blank_database_url, source="demo_a", external_id="1")
    assert applications.list_demo_applications(blank_database_url)["count"] == 1
