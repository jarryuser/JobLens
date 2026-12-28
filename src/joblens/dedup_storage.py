import hashlib
import json
from collections import defaultdict
from itertools import combinations
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from .dedup import RULE_VERSION, _position_url, compare_records
from .storage import StorageError, _connect

MAX_CANDIDATES = 10_000


def _validate_dataset(dataset):
    if dataset not in {"live", "demo"}:
        raise ValueError("dataset must be live or demo")


def _current_records(conn, dataset):
    return conn.execute(
        "SELECT r.id, r.source, r.external_id, r.source_url, r.job_id, "
        "r.current_version_id, r.last_seen_at, v.normalized_data, j.requires_review "
        "FROM source_records r JOIN record_versions v ON v.id = r.current_version_id "
        "JOIN jobs j ON j.id = r.job_id WHERE r.dataset = %s ORDER BY r.id",
        (dataset,),
    ).fetchall()


def _text(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


def _candidates(conn, rows):
    buckets = defaultdict(list)
    groups = defaultdict(list)
    pairs = set()

    def add(left, right):
        pairs.add(tuple(sorted((left, right))))
        if len(pairs) > MAX_CANDIDATES:
            raise StorageError("Too many deduplication candidates; no changes were committed")

    for row in rows:
        data = row["normalized_data"]
        company, title = _text(data.get("company_name")), _text(data.get("title"))
        if company and title:
            buckets[("title_company", company, title)].append(row)
        namespace, identity = data.get("employer_identity_namespace"), data.get("employer_job_id")
        if namespace and identity:
            buckets[("employer_id", namespace, identity)].append(row)
        employer_url = _position_url(data.get("employer_job_url"))
        if employer_url:
            buckets[("employer_url", employer_url)].append(row)
        groups[row["job_id"]].append(row)
    for bucket in buckets.values():
        for left, right in combinations(bucket, 2):
            if left["source"] != right["source"]:
                add(left["id"], right["id"])
    for group in groups.values():
        for left, right in combinations(group, 2):
            add(left["id"], right["id"])
    known_ids = {row["id"] for row in rows}
    for decision in (
        conn.execute(
            "SELECT DISTINCT d.left_record_id, d.right_record_id FROM dedup_decisions d "
            "JOIN source_records r ON r.id = d.left_record_id WHERE r.dataset = %s",
            (rows[0]["normalized_data"]["dataset"],),
        )
        if rows
        else []
    ):
        if decision["left_record_id"] in known_ids and decision["right_record_id"] in known_ids:
            add(decision["left_record_id"], decision["right_record_id"])
    return sorted(pairs)


def _save_decision(conn, left, right, decision, memberships):
    context_key = decision.get("context_key", "")
    return (
        conn.execute(
            "INSERT INTO dedup_decisions (id, left_record_id, right_record_id, "
            "left_version_id, right_version_id, rule_version, outcome, reason_code, reason, "
            "evidence, previous_memberships, context_key, context_versions) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (left_version_id, right_version_id, rule_version, outcome, reason_code, "
            "context_key) DO NOTHING RETURNING id",
            (
                uuid4(),
                left["id"],
                right["id"],
                left["current_version_id"],
                right["current_version_id"],
                RULE_VERSION,
                decision["outcome"],
                decision["reason_code"],
                decision["reason"],
                Jsonb(decision["evidence"]),
                Jsonb(memberships),
                context_key,
                Jsonb(decision.get("context_versions", {})),
            ),
        ).fetchone()
        is not None
    )


def _group_guard(members):
    for left, right in combinations(members, 2):
        result = compare_records(left["normalized_data"], right["normalized_data"])
        if result["outcome"] != "merge":
            return {
                "outcome": "insufficient_evidence",
                "reason_code": "group_not_confirmed",
                "reason": "Не все записи объединяемой группы подтверждены без противоречий",
                "rule_version": RULE_VERSION,
                "context_versions": {
                    str(member["id"]): str(member["current_version_id"]) for member in members
                },
                "context_key": hashlib.sha256(
                    json.dumps(
                        sorted(
                            (str(member["id"]), str(member["current_version_id"]))
                            for member in members
                        )
                    ).encode()
                ).hexdigest(),
                "evidence": [
                    {
                        "left_record_id": str(left["id"]),
                        "right_record_id": str(right["id"]),
                        "left_version_id": str(left["current_version_id"]),
                        "right_version_id": str(right["current_version_id"]),
                        "reason_code": result["reason_code"],
                        "outcome": result["outcome"],
                    }
                ],
            }
    return None


def run_dedup(database_url: str, *, dataset: str) -> dict:
    _validate_dataset(dataset)
    try:
        with _connect(database_url) as conn, conn.transaction():
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"joblens:dataset:{dataset}",),
            )
            rows = _current_records(conn, dataset)
            candidates = _candidates(conn, rows)
            by_id = {row["id"]: row for row in rows}
            groups = defaultdict(list)
            for row in rows:
                groups[row["job_id"]].append(row)
            summary = {
                "dataset": dataset,
                "status": "succeeded",
                "candidates": len(candidates),
                "new_decisions": 0,
                "merged_jobs": 0,
                "outcomes": {"merge": 0, "keep_separate": 0, "insufficient_evidence": 0},
            }
            for left_id, right_id in candidates:
                left, right = by_id[left_id], by_id[right_id]
                decision = compare_records(left["normalized_data"], right["normalized_data"])
                memberships = {}
                if decision["outcome"] == "merge":
                    members = groups[left["job_id"]]
                    if left["job_id"] != right["job_id"]:
                        members = members + groups[right["job_id"]]
                    blocked = _group_guard(members)
                    if blocked:
                        decision = blocked
                    elif left["job_id"] != right["job_id"]:
                        memberships = {str(row["id"]): str(row["job_id"]) for row in members}
                        survivor, removed = sorted((left["job_id"], right["job_id"]))
                        conn.execute(
                            "UPDATE source_records SET job_id = %s WHERE job_id = %s",
                            (survivor, removed),
                        )
                        conn.execute("DELETE FROM jobs WHERE id = %s", (removed,))
                        for row in members:
                            row["job_id"] = survivor
                        groups[survivor] = members
                        del groups[removed]
                        summary["merged_jobs"] += 1
                summary["new_decisions"] += _save_decision(conn, left, right, decision, memberships)
                summary["outcomes"][decision["outcome"]] += 1
            for job_id, members in groups.items():
                if len(members) > 1:
                    conn.execute(
                        "UPDATE jobs SET requires_review = %s WHERE id = %s",
                        (_group_guard(members) is not None, job_id),
                    )
            summary["requires_review"] = conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE dataset = %s AND requires_review",
                (dataset,),
            ).fetchone()["n"]
            summary["jobs"] = len(groups)
            return summary
    except psycopg.Error:
        raise StorageError("Could not apply deduplication; no changes were committed") from None


def list_decisions(database_url: str, *, dataset: str) -> dict:
    _validate_dataset(dataset)
    try:
        with _connect(database_url) as conn:
            rows = conn.execute(
                "SELECT d.*, l.source AS left_source, l.external_id AS left_external_id, "
                "r.source AS right_source, r.external_id AS right_external_id "
                "FROM dedup_decisions d JOIN source_records l ON l.id = d.left_record_id "
                "JOIN source_records r ON r.id = d.right_record_id "
                "WHERE l.dataset = %s ORDER BY d.created_at, d.id",
                (dataset,),
            ).fetchall()
            for row in rows:
                for key in (
                    "id",
                    "left_record_id",
                    "right_record_id",
                    "left_version_id",
                    "right_version_id",
                ):
                    row[key] = str(row[key])
                row["created_at"] = row["created_at"].isoformat()
            return {"dataset": dataset, "count": len(rows), "decisions": rows}
    except psycopg.Error:
        raise StorageError("Could not read deduplication decisions") from None


def list_jobs(database_url: str, *, dataset: str) -> dict:
    _validate_dataset(dataset)
    try:
        with _connect(database_url) as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            grouped = {}
            for row in _current_records(conn, dataset):
                key = str(row["job_id"])
                job = grouped.setdefault(
                    key, {"job_id": key, "requires_review": row["requires_review"], "sources": []}
                )
                job["sources"].append(
                    {
                        "record_id": str(row["id"]),
                        "source": row["source"],
                        "external_id": row["external_id"],
                        "source_url": row["source_url"],
                        "version_id": str(row["current_version_id"]),
                        "title": row["normalized_data"].get("title"),
                        "company_name": row["normalized_data"].get("company_name"),
                    }
                )
            jobs = sorted(grouped.values(), key=lambda job: job["job_id"])
            return {"dataset": dataset, "count": len(jobs), "jobs": jobs}
    except psycopg.Error:
        raise StorageError("Could not read vacancies") from None
