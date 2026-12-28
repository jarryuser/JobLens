from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

from .common import AdapterError, fetch_json, html_to_text, parse_timestamp
from .work_conditions import extract_work_conditions

SOURCE = "arbeitnow"
ENDPOINT = "https://www.arbeitnow.com/api/job-board-api"


def normalize_record(raw: dict, observed_at: datetime) -> dict:
    description = raw.get("description")
    remote = raw.get("remote")
    evidence = []
    for field, origin in (
        ("title", "title"),
        ("company_name", "company_name"),
        ("location_raw", "location"),
    ):
        if isinstance(raw.get(origin), str) and raw[origin].strip():
            evidence.append(
                {"field": field, "kind": "source_field", "value": raw[origin], "origin": origin}
            )
    if isinstance(remote, bool):
        evidence.append(
            {"field": "work_mode", "kind": "source_field", "value": remote, "origin": "remote"}
        )
    created_at = raw.get("created_at")
    published_at = (
        parse_timestamp(created_at)
        if isinstance(created_at, (int, float)) and not isinstance(created_at, bool)
        else None
    )
    conditions = extract_work_conditions(raw)
    evidence.extend(conditions.pop("evidence"))
    return {
        "dataset": "live",
        "source": SOURCE,
        "external_id": raw.get("slug"),
        "source_url": raw.get("url"),
        "title": raw.get("title"),
        "company_name": raw.get("company_name"),
        "description_text": html_to_text(description) if isinstance(description, str) else None,
        "location_raw": raw.get("location") if isinstance(raw.get("location"), str) else None,
        **conditions,
        "published_at": published_at,
        "availability": "unknown",
        "evidence": evidence,
        "raw_payload": raw,
        "observed_at": observed_at.isoformat(),
    }


def _next_url(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise AdapterError("Arbeitnow returned an invalid pagination link")
    try:
        url = urljoin(ENDPOINT, value)
        parsed = urlsplit(url)
        allowed = (
            parsed.scheme == "https"
            and parsed.hostname == "www.arbeitnow.com"
            and parsed.port in (None, 443)
            and parsed.path == "/api/job-board-api"
            and not parsed.username
            and not parsed.password
            and not parsed.fragment
        )
    except ValueError:
        allowed = False
    if not allowed:
        raise AdapterError("Arbeitnow returned an unsupported pagination link")
    return url


def iter_pages(*, max_pages: int = 1, page_size: int = 20) -> Iterator[list[dict]]:
    """Yield at most page_size records per API page, sampling larger pages locally."""
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("max_pages must be a positive integer")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1:
        raise ValueError("page_size must be a positive integer")
    url = ENDPOINT
    visited = set()
    for _ in range(max_pages):
        if url in visited:
            raise AdapterError("Arbeitnow pagination contains a cycle")
        visited.add(url)
        response = fetch_json(url)
        if not isinstance(response, dict) or not isinstance(response.get("data"), list):
            raise AdapterError("Arbeitnow returned an invalid data array")
        links = response.get("links")
        if not isinstance(links, dict) or "next" not in links:
            raise AdapterError("Arbeitnow returned invalid pagination metadata")
        next_url = _next_url(links["next"])
        observed_at = datetime.now(UTC)
        records = []
        for raw in response["data"][:page_size]:
            if isinstance(raw, dict):
                records.append(normalize_record(raw, observed_at))
            else:
                records.append({"dataset": "live", "source": SOURCE})
        yield records
        if next_url is None:
            return
        url = next_url
