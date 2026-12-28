from datetime import UTC, datetime
from uuid import uuid4

import psycopg

from .storage import StorageError, _connect

STATUSES = {"applied", "interview", "rejected", "offer"}


def _serialize(row: dict) -> dict:
    result = dict(row)
    for key in ("id", "source_record_id", "job_id"):
        result[key] = str(result[key])
    for key in ("applied_at", "created_at"):
        result[key] = result[key].astimezone(UTC).isoformat()
    result["demo"] = True
    return result


def add_demo_application(
    database_url: str,
    *,
    source: str,
    external_id: str,
    status: str = "applied",
    applied_at: datetime | None = None,
) -> dict:
    if not isinstance(source, str) or not source.strip():
        raise ValueError("A nonempty source is required")
    if not isinstance(external_id, str) or not external_id.strip():
        raise ValueError("A nonempty external ID is required")
    if status not in STATUSES:
        raise ValueError("Unsupported demonstration application status")
    applied_at = datetime.now(UTC) if applied_at is None else applied_at
    if (
        not isinstance(applied_at, datetime)
        or applied_at.tzinfo is None
        or applied_at.utcoffset() is None
    ):
        raise ValueError("Application time must include a timezone")
    applied_at = applied_at.astimezone(UTC)
    try:
        with _connect(database_url) as conn, conn.transaction():
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("joblens:dataset:demo",),
            )
            record = conn.execute(
                "SELECT id FROM source_records WHERE dataset = 'demo' "
                "AND source = %s AND external_id = %s",
                (source, external_id),
            ).fetchone()
            if record is None:
                raise ValueError(
                    "Demonstration source record not found; live records are not allowed"
                )
            inserted = conn.execute(
                "INSERT INTO demo_applications (id, source_record_id, status, applied_at) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (source_record_id) DO NOTHING RETURNING id",
                (uuid4(), record["id"], status, applied_at),
            ).fetchone()
            row = conn.execute(
                "SELECT a.*, r.job_id, r.source, r.external_id FROM demo_applications a "
                "JOIN source_records r ON r.id = a.source_record_id WHERE a.source_record_id = %s",
                (record["id"],),
            ).fetchone()
            return {"created": inserted is not None, "application": _serialize(row)}
    except psycopg.Error:
        raise StorageError("Could not save demonstration application") from None


def list_demo_applications(database_url: str) -> dict:
    try:
        with _connect(database_url) as conn:
            rows = conn.execute(
                "SELECT a.*, r.job_id, r.source, r.external_id FROM demo_applications a "
                "JOIN source_records r ON r.id = a.source_record_id "
                "WHERE a.dataset = 'demo' AND r.dataset = 'demo' ORDER BY a.created_at, a.id"
            ).fetchall()
            return {"count": len(rows), "applications": [_serialize(row) for row in rows]}
    except psycopg.Error:
        raise StorageError("Could not read demonstration applications") from None
