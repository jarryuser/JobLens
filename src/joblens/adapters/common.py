import json
import math
from datetime import UTC, datetime
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ENDPOINTS = {
    "www.arbeitnow.com": "/api/job-board-api",
    "jobicy.com": "/api/jobs",
}
MAX_RESPONSE_BYTES = 10 * 1024 * 1024


class AdapterError(RuntimeError):
    """An expected source failure with a message safe to display."""


def _validate_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
        allowed = (
            parsed.scheme == "https"
            and parsed.hostname in ENDPOINTS
            and parsed.port in (None, 443)
            and parsed.path == ENDPOINTS.get(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and not parsed.fragment
        )
    except ValueError:
        raise AdapterError("Source returned an invalid API URL") from None
    if not allowed:
        raise AdapterError("Source returned an unsupported API URL")


class _SourceRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl)
        if urlsplit(newurl).hostname != urlsplit(req.full_url).hostname:
            raise AdapterError("Source redirected to another host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_json(url: str) -> dict:
    _validate_url(url)
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "JobLens/0.1"})
    try:
        with build_opener(_SourceRedirectHandler()).open(request, timeout=20) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        if exc.code == 429:
            raise AdapterError("Source rate limit reached; wait before retrying") from None
        raise AdapterError(f"Source returned HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError, HTTPException):
        raise AdapterError(
            "Could not retrieve source data; check the network and retry later"
        ) from None
    if len(body) > MAX_RESPONSE_BYTES:
        raise AdapterError("Source response exceeds the size limit")
    try:
        value = json.loads(body, parse_constant=_reject_constant)
    except (ValueError, UnicodeError):
        raise AdapterError("Source returned invalid JSON") from None
    if not isinstance(value, dict):
        raise AdapterError("Source response must be a JSON object")
    return value


def _reject_constant(value: str):
    raise ValueError("Non-finite JSON value")


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden_depth += 1
        if not self.hidden_depth:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden_depth:
            self.hidden_depth -= 1
        if not self.hidden_depth:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden_depth:
            self.parts.append(data)


def html_to_text(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    parser = _TextParser()
    parser.feed(value)
    return " ".join("".join(parser.parts).split()) or None


def parse_timestamp(value) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)):
            if not math.isfinite(value):
                return None
            parsed = datetime.fromtimestamp(value, UTC)
        elif isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        elif isinstance(value, datetime):
            parsed = value
        else:
            return None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(UTC).isoformat()
    except (ValueError, OverflowError, OSError):
        return None
