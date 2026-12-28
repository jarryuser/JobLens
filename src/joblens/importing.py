import psycopg

from . import storage
from .adapters import arbeitnow, jobicy
from .adapters.common import AdapterError

ADAPTERS = {"arbeitnow": arbeitnow, "jobicy": jobicy}


def import_live(database_url: str, *, source: str, max_pages: int, page_size: int) -> dict:
    results = []
    sources = list(ADAPTERS) if source == "all" else [source]
    for name in sources:
        pages = 0
        runs = []
        errors = []
        try:
            for records in ADAPTERS[name].iter_pages(max_pages=max_pages, page_size=page_size):
                result = storage.import_records(database_url, records, dataset="live", source=name)
                runs.append(result)
                pages += 1
        except AdapterError as exc:
            errors.append(str(exc))
            try:
                runs.append(storage.record_source_failure(database_url, name))
            except (storage.StorageError, psycopg.Error):
                errors.append("Could not save source failure to the database")
        except (storage.StorageError, psycopg.Error):
            errors.append("Database import failed; check the connection and schema")
        has_failed = bool(errors) or any(run["status"] == "failed" for run in runs)
        has_accepted = any(run["new"] + run["changed"] + run["unchanged"] for run in runs)
        if has_failed:
            status = "partial" if has_accepted else "failed"
        elif any(run["status"] == "partial" for run in runs):
            status = "partial"
        else:
            status = "succeeded"
        results.append(
            {"source": name, "status": status, "pages": pages, "runs": runs, "errors": errors}
        )
    statuses = {result["status"] for result in results}
    status = (
        "succeeded"
        if statuses == {"succeeded"}
        else "failed"
        if statuses == {"failed"}
        else "partial"
    )
    return {
        "dataset": "live",
        "status": status,
        "max_pages": max_pages,
        "page_size": page_size,
        "scope": "bounded_sample",
        "sources": results,
    }
