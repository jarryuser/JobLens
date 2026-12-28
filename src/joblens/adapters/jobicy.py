from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import urlencode

import pycountry

from .common import AdapterError, fetch_json, html_to_text, parse_timestamp

SOURCE = "jobicy"
ENDPOINT = "https://jobicy.com/api/jobs"
COUNTRY_ALIASES = {
    "uk": "GB",
    "u.k.": "GB",
    "us": "US",
    "usa": "US",
    "u.s.": "US",
    "u.s.a.": "US",
}


def _country_code(value: str) -> str | None:
    token = " ".join(value.split()).casefold()
    if not token:
        return None
    if token in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[token]
    try:
        return pycountry.countries.lookup(token).alpha_2
    except LookupError:
        return None


def _eligibility(value: object) -> tuple[str, list[str] | None]:
    if not isinstance(value, str) or not value.strip():
        return "unknown", None
    if value.strip().casefold() in {"anywhere", "worldwide"}:
        return "unrestricted", None
    countries = []
    for name in value.split(","):
        country = _country_code(name)
        if country is None:
            return "restricted", None
        countries.append(country)
    return "restricted", sorted(set(countries))


def normalize_record(raw: dict, observed_at: datetime) -> dict:
    external_id = raw.get("id")
    if isinstance(external_id, int) and not isinstance(external_id, bool):
        external_id = str(external_id)
    geography = raw.get("jobGeo")
    scope, countries = _eligibility(geography)
    description = raw.get("jobDescription")
    evidence = [
        {"field": field, "kind": "source_field", "value": raw[key], "origin": key}
        for field, key in (
            ("external_id", "id"),
            ("source_url", "url"),
            ("title", "jobTitle"),
            ("company_name", "companyName"),
            ("eligibility_raw", "jobGeo"),
            ("description_text", "jobDescription"),
        )
        if key in raw
    ]
    if countries is not None:
        evidence.append(
            {
                "field": "eligible_countries",
                "kind": "country_normalization",
                "value": countries,
                "origin": "jobGeo",
            }
        )
    return {
        "dataset": "live",
        "source": SOURCE,
        "external_id": external_id,
        "source_url": raw.get("url"),
        "title": raw.get("jobTitle"),
        "company_name": raw.get("companyName"),
        "description_text": html_to_text(description if isinstance(description, str) else None),
        "location_raw": None,
        "work_mode": "remote",
        "eligibility_scope": scope,
        "eligible_countries": countries,
        "eligibility_raw": geography if isinstance(geography, str) else None,
        "published_at": parse_timestamp(raw.get("pubDate")),
        "expires_at": parse_timestamp(raw.get("expiryDate")),
        "availability": "unknown",
        "evidence": evidence,
        "raw_payload": raw,
        "observed_at": observed_at.isoformat(),
    }


def iter_pages(*, max_pages: int = 1, page_size: int = 20) -> Iterator[list[dict]]:
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("max_pages must be a positive integer")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
        raise ValueError("page_size must be between 1 and 100")
    params = {"count": page_size}
    cursors: set[str] = set()
    for _ in range(max_pages):
        payload = fetch_json(f"{ENDPOINT}?{urlencode(params)}")
        if not isinstance(payload, dict) or payload.get("success") is False:
            raise AdapterError("Jobicy returned an invalid response")
        jobs = payload.get("jobs")
        cursor = payload.get("nextCursor")
        if (
            not isinstance(jobs, list)
            or "nextCursor" not in payload
            or not (cursor is None or isinstance(cursor, str))
        ):
            raise AdapterError("Jobicy returned an invalid response structure")
        if cursor == "" or cursor in cursors:
            raise AdapterError("Jobicy returned an invalid or repeated cursor")
        observed_at = datetime.now(UTC)
        yield [
            normalize_record(raw, observed_at)
            if isinstance(raw, dict)
            else {"dataset": "live", "source": SOURCE}
            for raw in jobs
        ]
        if cursor is None:
            return
        cursors.add(cursor)
        params["cursor"] = cursor
