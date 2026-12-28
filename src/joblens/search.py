from collections import defaultdict

import psycopg

from .dedup_storage import _current_records, _validate_dataset
from .filtering import SearchProfile, evaluate_job
from .storage import StorageError, _connect


def search_jobs(
    database_url: str, *, dataset: str, profile: SearchProfile, include_mismatches: bool = False
) -> dict:
    _validate_dataset(dataset)
    try:
        with _connect(database_url) as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            rows = _current_records(conn, dataset)
            possible_duplicates = set()
            for decision in conn.execute(
                "SELECT d.left_record_id, d.right_record_id FROM dedup_decisions d "
                "JOIN source_records l ON l.id=d.left_record_id "
                "JOIN source_records r ON r.id=d.right_record_id "
                "WHERE l.dataset=%s AND NOT d.stale AND d.outcome='insufficient_evidence' "
                "AND l.current_version_id=d.left_version_id "
                "AND r.current_version_id=d.right_version_id",
                (dataset,),
            ):
                possible_duplicates.update(
                    (decision["left_record_id"], decision["right_record_id"])
                )
            applications = defaultdict(list)
            if dataset == "demo":
                for application in conn.execute("SELECT * FROM demo_applications"):
                    application = dict(application)
                    application["id"] = str(application["id"])
                    record_id = str(application["source_record_id"])
                    application["source_record_id"] = record_id
                    application["applied_at"] = application["applied_at"].isoformat()
                    application["created_at"] = application["created_at"].isoformat()
                    application["demo"] = True
                    applications[record_id].append(application)
            groups = defaultdict(list)
            for row in rows:
                groups[row["job_id"]].append(row)
            counts = {"match": 0, "mismatch": 0, "unknown": 0}
            jobs = []
            for job_id, members in sorted(groups.items()):
                members.sort(key=lambda member: (member["source"], member["external_id"]))
                records = [
                    {
                        "record_id": str(row["id"]),
                        "version_id": str(row["current_version_id"]),
                        "data": row["normalized_data"],
                    }
                    for row in members
                ]
                job_applications = [
                    app for record in records for app in applications[record["record_id"]]
                ]
                result = evaluate_job(
                    records,
                    profile,
                    applications=job_applications,
                    requires_review=members[0]["requires_review"],
                )
                counts[result["status"]] += 1
                if result["status"] == "mismatch" and not include_mismatches:
                    continue
                data = members[0]["normalized_data"]
                locations = sorted(
                    {
                        location
                        for row in members
                        for location in (
                            [row["normalized_data"]["location_raw"]]
                            if row["normalized_data"].get("location_raw")
                            else row["normalized_data"].get("office_cities") or []
                        )
                    }
                )
                jobs.append(
                    {
                        "job_id": str(job_id),
                        "title": data.get("title"),
                        "company_name": data.get("company_name"),
                        "requires_review": members[0]["requires_review"],
                        "sources": [
                            {
                                "record_id": str(row["id"]),
                                "version_id": str(row["current_version_id"]),
                                "source": row["source"],
                                "external_id": row["external_id"],
                                "source_url": row["source_url"],
                            }
                            for row in members
                        ],
                        "demo_applications": job_applications,
                        "export_fields": {
                            "locations": locations or None,
                            "work_mode": data.get("work_mode", "unknown"),
                            "eligibility_scope": data.get("eligibility_scope", "unknown"),
                            "eligible_countries": data.get("eligible_countries"),
                            "employer_job_url": data.get("employer_job_url"),
                            "dedup_status": "merged"
                            if len(members) > 1
                            else (
                                "possible_duplicate"
                                if members[0]["id"] in possible_duplicates
                                else "single"
                            ),
                            "last_seen_at": max(row["last_seen_at"] for row in members).isoformat(),
                        },
                        **result,
                    }
                )
            return {
                "dataset": dataset,
                "profile": profile.model_dump(),
                "counts": counts,
                "total": len(groups),
                "returned": len(jobs),
                "jobs": jobs,
            }
    except psycopg.Error:
        raise StorageError("Could not search vacancies") from None
