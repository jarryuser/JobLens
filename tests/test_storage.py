import json
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from joblens import storage


@pytest.fixture
def database_url():
    base_url = os.environ.get("JOBLENS_TEST_DATABASE_URL")
    if not base_url:
        pytest.skip("Set JOBLENS_TEST_DATABASE_URL to run PostgreSQL integration tests")
    schema = f"test_joblens_{uuid4().hex}"
    with psycopg.connect(base_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    isolated_url = make_conninfo(base_url, options=f"-csearch_path={schema}")
    try:
        storage.initialize_database(isolated_url)
        yield isolated_url
    finally:
        with psycopg.connect(base_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def record():
    return {
        "dataset": "demo",
        "source": "demo_alpha",
        "external_id": "1",
        "source_url": "https://alpha.example/jobs/1",
        "title": "Python Developer",
        "company_name": "Fictional Acme",
        "description_text": "Build tools",
        "evidence": [],
        "raw_payload": {"id": "1", "title": "Python Developer"},
        "observed_at": "2026-12-10T10:00:00Z",
    }


def import_demo(database_url, records, source="demo_alpha"):
    return storage.import_records(database_url, records, dataset="demo", source=source)


def query(database_url, statement):
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        return conn.execute(statement).fetchall()


def test_initialize_is_repeatable_and_stats_are_json_serializable(database_url):
    storage.initialize_database(database_url)
    assert query(database_url, "SELECT count(*) AS n FROM schema_migrations")[0]["n"] == 3
    result = storage.get_stats(database_url)
    assert result["counts"] == {
        "import_runs": 0,
        "source_records": 0,
        "record_versions": 0,
        "jobs": 0,
    }
    json.dumps(result)


def test_repeat_import_ignores_observation_time_and_json_key_order(database_url, record):
    first = import_demo(database_url, [record])
    later = deepcopy(record)
    later["observed_at"] = "2026-12-10T12:00:00Z"
    later["raw_payload"] = dict(reversed(list(later["raw_payload"].items())))
    second = import_demo(database_url, [later])
    assert (first["new"], first["status"]) == (1, "succeeded")
    assert (second["new"], second["unchanged"], second["status"]) == (0, 1, "succeeded")
    counts = storage.get_stats(database_url)["counts"]
    assert counts == {"import_runs": 2, "source_records": 1, "record_versions": 1, "jobs": 1}
    saved = query(database_url, "SELECT first_seen_at, last_seen_at FROM source_records")[0]
    assert saved["first_seen_at"].hour == 10
    assert saved["last_seen_at"].hour == 12
    json.dumps(storage.get_stats(database_url))


def test_content_can_change_and_return_to_original(database_url, record):
    import_demo(database_url, [record])
    changed = record | {
        "description_text": "Build different tools",
        "observed_at": "2026-12-10T11:00:00Z",
    }
    result = import_demo(database_url, [changed])
    restored = record | {"observed_at": "2026-12-10T12:00:00Z"}
    restore_result = import_demo(database_url, [restored])
    assert result["changed"] == restore_result["changed"] == 1
    assert storage.get_stats(database_url)["counts"]["record_versions"] == 3
    current = query(
        database_url,
        "SELECT v.normalized_data FROM source_records r "
        "JOIN record_versions v ON v.id = r.current_version_id",
    )[0]
    assert current["normalized_data"]["description_text"] == "Build tools"


def test_same_external_id_in_other_source_is_independent(database_url, record):
    import_demo(database_url, [record])
    import_demo(database_url, [record | {"source": "demo_beta"}], source="demo_beta")
    counts = storage.get_stats(database_url)["counts"]
    assert counts["source_records"] == counts["record_versions"] == counts["jobs"] == 2


def test_invalid_records_are_rejected_without_leaking_input(database_url, record):
    invalid = record | {"source_url": "postgresql://private:secret@host/database"}
    mismatch = record | {"dataset": "live", "source": "jobicy"}
    result = import_demo(database_url, [record, invalid, mismatch])
    assert (result["status"], result["seen"], result["new"], result["rejected"]) == (
        "partial",
        3,
        1,
        2,
    )
    assert "secret" not in json.dumps(result)
    assert result["errors"][1]["code"] == "source_mismatch"
    assert storage.get_stats(database_url)["counts"]["source_records"] == 1


def test_all_rejected_run_is_failed_and_empty_run_succeeds(database_url):
    rejected = import_demo(database_url, [{}])
    empty = import_demo(database_url, [])
    assert rejected["status"] == "failed"
    assert empty["status"] == "succeeded"
    assert storage.get_stats(database_url)["counts"]["jobs"] == 0


def test_stale_observation_does_not_replace_newer_current_version(database_url, record):
    import_demo(database_url, [record])
    old = record | {"observed_at": "2026-12-09T10:00:00Z", "title": "Older title"}
    import_demo(database_url, [old])
    current = query(
        database_url,
        "SELECT r.first_seen_at, r.last_seen_at, v.normalized_data FROM source_records r "
        "JOIN record_versions v ON v.id = r.current_version_id",
    )[0]
    assert current["normalized_data"]["title"] == "Python Developer"
    assert current["first_seen_at"].day == 9
    assert current["last_seen_at"].day == 10


def test_stale_change_after_unchanged_observation_does_not_become_current(database_url, record):
    import_demo(database_url, [record])
    import_demo(database_url, [record | {"observed_at": "2026-12-10T12:00:00Z"}])
    stale = record | {"observed_at": "2026-12-10T11:00:00Z", "title": "Stale title"}
    import_demo(database_url, [stale])
    current = query(
        database_url,
        "SELECT r.last_seen_at, v.normalized_data FROM source_records r "
        "JOIN record_versions v ON v.id = r.current_version_id",
    )[0]
    assert current["normalized_data"]["title"] == "Python Developer"
    assert current["last_seen_at"].hour == 12
    assert storage.get_stats(database_url)["counts"]["record_versions"] == 2


def test_unexpected_error_rolls_back_batch_and_marks_run_failed(database_url, record, monkeypatch):
    original = storage._store_record
    calls = 0

    def broken_store(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("unexpected implementation failure")
        return original(*args)

    monkeypatch.setattr(storage, "_store_record", broken_store)
    with pytest.raises(RuntimeError, match="unexpected implementation failure"):
        import_demo(database_url, [record, record | {"external_id": "2"}])
    stats = storage.get_stats(database_url)
    assert stats["counts"] == {
        "import_runs": 1,
        "source_records": 0,
        "record_versions": 0,
        "jobs": 0,
    }
    assert stats["runs"][0]["status"] == "failed"
    assert stats["runs"][0]["new"] == 0


def test_concurrent_repeat_import_is_serialized(database_url, record):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: import_demo(database_url, [record]), range(2)))
    assert sorted(result["new"] for result in results) == [0, 1]
    assert sorted(result["unchanged"] for result in results) == [0, 1]
    counts = storage.get_stats(database_url)["counts"]
    assert counts["source_records"] == counts["jobs"] == counts["record_versions"] == 1


def test_modified_migration_is_detected(database_url):
    with psycopg.connect(database_url) as conn:
        conn.execute("UPDATE schema_migrations SET checksum = 'changed'")
    with pytest.raises(storage.StorageError, match="checksum"):
        storage.initialize_database(database_url)


def test_source_fetch_failure_is_visible_without_changing_records(database_url, record):
    import_demo(database_url, [record])
    failure = storage.record_source_failure(database_url, "jobicy")
    assert failure["status"] == "failed"
    stats = storage.get_stats(database_url)
    assert stats["counts"] == {
        "import_runs": 2,
        "source_records": 1,
        "record_versions": 1,
        "jobs": 1,
    }
    assert stats["runs"][0]["source"] == "jobicy"
    assert stats["runs"][0]["status"] == "failed"
    assert stats["runs"][0]["errors"] == [{"code": "source_fetch_failed"}]


@pytest.mark.parametrize("invalid", ["bad\x00text", "bad\ud800text", float("nan"), float("inf")])
def test_incompatible_record_does_not_rollback_valid_record(database_url, record, invalid):
    bad = record | {"external_id": "bad", "raw_payload": {"nested": [invalid]}}
    result = import_demo(database_url, [record, bad])
    assert result["status"] == "partial"
    assert result["new"] == result["rejected"] == 1
    stats = storage.get_stats(database_url)
    assert stats["counts"]["source_records"] == stats["counts"]["jobs"] == 1
    assert stats["counts"]["record_versions"] == 1
    assert stats["runs"][0]["status"] == "partial"
    assert result["errors"] == [{"index": 1, "code": "invalid_record", "fields": ["record"]}]
