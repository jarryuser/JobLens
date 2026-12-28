import hashlib
import json
from importlib.resources import files
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from joblens.models import NORMALIZATION_VERSION, NormalizedRecord


class StorageError(RuntimeError):
    """A database failure safe to display without connection details."""


def _connect(database_url: str):
    return psycopg.connect(database_url, autocommit=True, row_factory=dict_row)


def initialize_database(database_url: str) -> None:
    try:
        with _connect(database_url) as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(743682190)")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version integer PRIMARY KEY, checksum text NOT NULL, "
                "applied_at timestamptz NOT NULL DEFAULT clock_timestamp())"
            )
            migrations = {
                1: "001_initial.sql",
                2: "002_dedup.sql",
                3: "003_demo_applications.sql",
            }
            applied = {
                row["version"]: row["checksum"]
                for row in conn.execute("SELECT version, checksum FROM schema_migrations")
            }
            if set(applied) - set(migrations):
                raise StorageError("Database schema is newer than this application")
            if set(applied) != set(range(1, len(applied) + 1)):
                raise StorageError("Database migration history is not contiguous")
            for version, filename in migrations.items():
                migration = files("joblens").joinpath(f"migrations/{filename}").read_text()
                checksum = hashlib.sha256(migration.encode()).hexdigest()
                if version in applied:
                    if applied[version] != checksum:
                        raise StorageError("Applied migration checksum does not match")
                    continue
                conn.execute(migration)
                conn.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
    except psycopg.Error:
        raise StorageError("Could not initialize PostgreSQL schema") from None


def _record_data(record: NormalizedRecord) -> tuple[dict, str]:
    data = record.model_dump(mode="json")
    data.pop("observed_at")
    digest_data = {"normalization_version": NORMALIZATION_VERSION, "record": data}
    canonical = json.dumps(digest_data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return data, hashlib.sha256(canonical.encode()).hexdigest()


def _store_record(conn, record: NormalizedRecord, run_id: str) -> str:
    data, content_hash = _record_data(record)
    current = conn.execute(
        "SELECT r.id, r.current_version_id, r.last_seen_at, v.content_hash, v.observed_at "
        "FROM source_records r LEFT JOIN record_versions v ON v.id = r.current_version_id "
        "WHERE r.dataset = %s AND r.source = %s AND r.external_id = %s FOR UPDATE OF r",
        (record.dataset, record.source, record.external_id),
    ).fetchone()
    if current is None:
        record_id, job_id = uuid4(), uuid4()
        conn.execute("INSERT INTO jobs (id, dataset) VALUES (%s, %s)", (job_id, record.dataset))
        conn.execute(
            "INSERT INTO source_records "
            "(id, dataset, source, external_id, source_url, job_id, first_seen_at, last_seen_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                record_id,
                record.dataset,
                record.source,
                record.external_id,
                str(record.source_url),
                job_id,
                record.observed_at,
                record.observed_at,
            ),
        )
        outcome = "new"
    else:
        record_id = current["id"]
        conn.execute(
            "UPDATE source_records SET first_seen_at = LEAST(first_seen_at, %s), "
            "last_seen_at = GREATEST(last_seen_at, %s) WHERE id = %s",
            (record.observed_at, record.observed_at, record_id),
        )
        if current["content_hash"] == content_hash:
            return "unchanged"
        outcome = "changed"

    version_id = uuid4()
    conn.execute(
        "INSERT INTO record_versions "
        "(id, source_record_id, import_run_id, normalization_version, content_hash, "
        "normalized_data, raw_payload, observed_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            version_id,
            record_id,
            run_id,
            NORMALIZATION_VERSION,
            content_hash,
            Jsonb({k: v for k, v in data.items() if k != "raw_payload"}),
            Jsonb(record.raw_payload),
            record.observed_at,
        ),
    )
    if current is None or record.observed_at >= current["last_seen_at"]:
        if current is not None:
            _invalidate_decisions(conn, record_id, current["current_version_id"])
        conn.execute(
            "UPDATE source_records SET current_version_id = %s, source_url = %s WHERE id = %s",
            (version_id, str(record.source_url), record_id),
        )
    return outcome


def _invalidate_decisions(conn, record_id, version_id) -> None:
    affected = conn.execute(
        "UPDATE dedup_decisions SET stale = true WHERE NOT stale AND "
        "((left_record_id = %s AND left_version_id = %s) OR "
        "(right_record_id = %s AND right_version_id = %s) OR "
        "context_versions ->> %s = %s) RETURNING outcome",
        (record_id, version_id, record_id, version_id, str(record_id), str(version_id)),
    ).fetchall()
    if any(row["outcome"] == "merge" for row in affected):
        conn.execute(
            "UPDATE jobs SET requires_review = true WHERE id = "
            "(SELECT job_id FROM source_records WHERE id = %s)",
            (record_id,),
        )


def import_records(database_url: str, records: list[dict], *, dataset: str, source: str) -> dict:
    if dataset not in {"live", "demo"} or not source or not source.strip():
        raise ValueError("A valid dataset and nonempty source are required")
    if (dataset == "live") != (source in {"arbeitnow", "jobicy"}):
        raise ValueError("Source does not belong to the requested dataset")
    result = {
        "run_id": str(uuid4()),
        "status": "running",
        "seen": len(records),
        "new": 0,
        "changed": 0,
        "unchanged": 0,
        "rejected": 0,
        "errors": [],
    }
    try:
        with _connect(database_url) as conn:
            conn.execute(
                "INSERT INTO import_runs (id, dataset, source, status, seen) "
                "VALUES (%s, %s, %s, 'running', %s)",
                (result["run_id"], dataset, source, len(records)),
            )
            try:
                with conn.transaction():
                    conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                        (f"joblens:dataset:{dataset}",),
                    )
                    lock_key = f"joblens:{dataset}:{source}"
                    conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock_key,)
                    )
                    for index, value in enumerate(records):
                        try:
                            record = NormalizedRecord.model_validate(value)
                        except ValidationError as exc:
                            result["rejected"] += 1
                            fields = sorted(
                                {".".join(map(str, e["loc"])) or "record" for e in exc.errors()}
                            )
                            result["errors"].append(
                                {"index": index, "code": "invalid_record", "fields": fields}
                            )
                            continue
                        if record.dataset != dataset or record.source != source:
                            result["rejected"] += 1
                            result["errors"].append({"index": index, "code": "source_mismatch"})
                            continue
                        outcome = _store_record(conn, record, result["run_id"])
                        result[outcome] += 1
                    accepted = len(records) - result["rejected"]
                    result["status"] = (
                        "succeeded"
                        if not result["rejected"]
                        else "partial"
                        if accepted
                        else "failed"
                    )
                    _finish_run(conn, result)
            except Exception:
                result.update(status="failed", new=0, changed=0, unchanged=0)
                result["errors"].append({"code": "import_aborted"})
                _finish_run(conn, result)
                raise
    except psycopg.Error:
        raise StorageError(
            "PostgreSQL import failed; no records from this batch were committed"
        ) from None
    return result


def _finish_run(conn, result: dict) -> None:
    conn.execute(
        "UPDATE import_runs SET status = %s, finished_at = clock_timestamp(), "
        "new = %s, changed = %s, unchanged = %s, rejected = %s, errors = %s WHERE id = %s",
        (
            result["status"],
            result["new"],
            result["changed"],
            result["unchanged"],
            result["rejected"],
            Jsonb(result["errors"]),
            result["run_id"],
        ),
    )


def record_source_failure(database_url: str, source: str) -> dict:
    if source not in {"arbeitnow", "jobicy"}:
        raise ValueError("Unsupported live source")
    result = {
        "run_id": str(uuid4()),
        "status": "failed",
        "seen": 0,
        "new": 0,
        "changed": 0,
        "unchanged": 0,
        "rejected": 0,
        "errors": [{"code": "source_fetch_failed"}],
    }
    try:
        with _connect(database_url) as conn, conn.transaction():
            conn.execute(
                "INSERT INTO import_runs (id, dataset, source, status, seen) "
                "VALUES (%s, 'live', %s, 'running', 0)",
                (result["run_id"], source),
            )
            _finish_run(conn, result)
    except psycopg.Error:
        raise StorageError("Could not record source failure") from None
    return result


def get_stats(database_url: str) -> dict:
    try:
        with _connect(database_url) as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            counts = {}
            for table in ("import_runs", "source_records", "record_versions", "jobs"):
                counts[table] = conn.execute(
                    psycopg.sql.SQL("SELECT count(*) AS count FROM {} ").format(
                        psycopg.sql.Identifier(table)
                    )
                ).fetchone()["count"]
            runs = conn.execute(
                "SELECT * FROM import_runs ORDER BY started_at DESC LIMIT 20"
            ).fetchall()
            for run in runs:
                run["id"] = str(run["id"])
                for key in ("started_at", "finished_at"):
                    if run[key] is not None:
                        run[key] = run[key].isoformat()
            return {"counts": counts, "runs": runs}
    except psycopg.Error:
        raise StorageError("Could not read PostgreSQL statistics") from None
