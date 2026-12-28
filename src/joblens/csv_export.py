import csv
import json
import unicodedata
from datetime import UTC, datetime
from typing import TextIO

CSV_COLUMNS = (
    "job_id",
    "dataset",
    "title",
    "company_name",
    "locations",
    "work_mode",
    "eligibility_scope",
    "eligible_countries",
    "sources",
    "source_urls",
    "employer_job_url",
    "dedup_status",
    "filter_status",
    "reasons",
    "demo_application_status",
    "last_seen_at",
)


def _safe_scalar(value: object) -> str:
    text = "unknown" if value is None else str(value)
    probe = text
    while probe and (probe[0].isspace() or unicodedata.category(probe[0]) in {"Cc", "Cf"}):
        probe = probe[1:]
    if text.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _json_cell(value: object) -> str:
    if value is None:
        return "unknown"
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _utc_timestamp(value: str | None) -> str:
    if value is None:
        return "unknown"
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("Export timestamps must include a timezone")
    return timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _csv_row(job: dict, dataset: str) -> list[str]:
    fields = job["export_fields"]
    sources = job["sources"]
    values = {
        "job_id": _safe_scalar(job["job_id"]),
        "dataset": _safe_scalar(dataset),
        "title": _safe_scalar(job.get("title")),
        "company_name": _safe_scalar(job.get("company_name")),
        "locations": _json_cell(fields.get("locations")),
        "work_mode": _safe_scalar(fields.get("work_mode")),
        "eligibility_scope": _safe_scalar(fields.get("eligibility_scope")),
        "eligible_countries": _json_cell(fields.get("eligible_countries")),
        "sources": _json_cell(sorted({source["source"] for source in sources})),
        "source_urls": _json_cell(sorted({source["source_url"] for source in sources})),
        "employer_job_url": _safe_scalar(fields.get("employer_job_url")),
        "dedup_status": _safe_scalar(fields.get("dedup_status")),
        "filter_status": _safe_scalar(job["status"]),
        "reasons": _json_cell(job.get("reasons")),
        "demo_application_status": _json_cell(
            sorted({application["status"] for application in job.get("demo_applications", [])})
        ),
        "last_seen_at": _utc_timestamp(fields.get("last_seen_at")),
    }
    return [values[column] for column in CSV_COLUMNS]


def write_csv(result: dict, stream: TextIO) -> dict:
    """Write a spreadsheet-safe view without modifying the search result."""
    dataset = result["dataset"]
    if dataset not in {"live", "demo"}:
        raise ValueError("Export dataset must be live or demo")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    summary = {"written": 0, "excluded_review": 0, "excluded_mismatch": 0}
    for job in sorted(result["jobs"], key=lambda value: value["job_id"]):
        if job.get("requires_review"):
            summary["excluded_review"] += 1
            continue
        if job["status"] == "mismatch":
            summary["excluded_mismatch"] += 1
            continue
        if job["status"] not in {"match", "unknown"}:
            raise ValueError("Unsupported export filter status")
        writer.writerow(_csv_row(job, dataset))
        summary["written"] += 1
    return summary
