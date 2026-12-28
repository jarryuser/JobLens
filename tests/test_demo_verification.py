import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_demo.py"


@pytest.fixture
def empty_schema():
    base = os.environ.get("JOBLENS_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set JOBLENS_TEST_DATABASE_URL for PostgreSQL integration tests")
    schema = f"test_demo_{uuid4().hex}"
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        yield make_conninfo(base, options=f"-csearch_path={schema}")
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def run_script(url, output):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--database-url", url, "--output-dir", str(output)],
        text=True,
        capture_output=True,
        timeout=90,
    )


def test_complete_demo_and_refusal_to_reuse_database(empty_schema, tmp_path):
    output = tmp_path / "run"
    process = run_script(empty_schema, output)
    assert process.returncode == 0, process.stderr
    result = json.loads((output / "summary.json").read_text())
    assert result["network_used"] is False
    assert result["base_counts"] == {
        "import_runs": 16,
        "source_records": 10,
        "record_versions": 13,
        "jobs": 9,
    }
    assert result["counts"] == {
        "import_runs": 18,
        "source_records": 15,
        "record_versions": 18,
        "jobs": 14,
    }
    assert result["steps"] == 37
    scenarios = result["profile_scenarios"]
    assert scenarios["unknown"]["counts"] == {"match": 0, "mismatch": 0, "unknown": 5}
    assert scenarios["positive"]["counts"] == {"match": 4, "mismatch": 0, "unknown": 1}
    assert scenarios["negative"]["counts"] == {"match": 0, "mismatch": 5, "unknown": 0}
    assert scenarios["positive"]["roles"]["visits_as_required"]["reason_status"] == "unknown"
    assert (
        result["baseline_rows"],
        result["hide_applied_rows"],
        result["conflict_rows"],
        result["restored_rows"],
    ) == (8, 7, 7, 8)
    second = run_script(empty_schema, tmp_path / "second")
    assert second.returncode == 1 and "empty database/schema" in second.stderr
    assert not (tmp_path / "second").exists()
    with psycopg.connect(empty_schema) as conn:
        assert conn.execute("SELECT count(*) FROM import_runs").fetchone()[0] == 18


def test_existing_output_directory_prevents_initialization(empty_schema, tmp_path):
    process = run_script(empty_schema, tmp_path)
    assert process.returncode == 1 and "Output directory already exists" in process.stderr
    with psycopg.connect(empty_schema) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM pg_tables WHERE schemaname=current_schema()"
            ).fetchone()[0]
            == 0
        )


def test_secondary_schema_cannot_bypass_empty_guard(empty_schema, tmp_path):
    secondary = f"test_existing_{uuid4().hex}"
    with psycopg.connect(empty_schema, autocommit=True) as conn:
        primary = conn.execute("SELECT current_schema()").fetchone()[0]
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(secondary)))
        conn.execute(
            sql.SQL("CREATE TABLE {}.sentinel (id integer)").format(sql.Identifier(secondary))
        )
    try:
        url = make_conninfo(empty_schema, options=f"-csearch_path={primary},{secondary}")
        process = run_script(url, tmp_path / "run")
        assert process.returncode == 1 and "exactly one effective schema" in process.stderr
        assert not (tmp_path / "run").exists()
        with psycopg.connect(empty_schema) as conn:
            assert (
                conn.execute(
                    "SELECT count(*) FROM pg_tables WHERE schemaname=current_schema()"
                ).fetchone()[0]
                == 0
            )
            assert (
                conn.execute(
                    sql.SQL("SELECT count(*) FROM {}.sentinel").format(sql.Identifier(secondary))
                ).fetchone()[0]
                == 0
            )
    finally:
        with psycopg.connect(empty_schema, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(secondary)))


def test_view_in_demo_schema_cannot_write_to_another_schema(empty_schema, tmp_path):
    secondary = f"test_sentinel_{uuid4().hex}"
    with psycopg.connect(empty_schema, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(secondary)))
        conn.execute(
            sql.SQL("CREATE TABLE {}.sentinel (version integer PRIMARY KEY)").format(
                sql.Identifier(secondary)
            )
        )
        conn.execute(
            sql.SQL("INSERT INTO {}.sentinel VALUES (42)").format(sql.Identifier(secondary))
        )
        conn.execute(
            sql.SQL("CREATE VIEW schema_migrations AS SELECT * FROM {}.sentinel").format(
                sql.Identifier(secondary)
            )
        )
    try:
        output = tmp_path / "run"
        process = run_script(empty_schema, output)
        assert process.returncode == 1 and "empty database/schema" in process.stderr
        assert not output.exists()
        with psycopg.connect(empty_schema) as conn:
            assert conn.execute("SELECT version FROM schema_migrations").fetchall() == [(42,)]
            assert conn.execute(
                sql.SQL("SELECT version FROM {}.sentinel").format(sql.Identifier(secondary))
            ).fetchall() == [(42,)]
    finally:
        with psycopg.connect(empty_schema, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(secondary)))
