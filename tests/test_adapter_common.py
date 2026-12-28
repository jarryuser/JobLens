import io
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError

import pytest

from joblens.adapters import common


def test_html_preserves_word_boundaries_and_discards_scripts():
    assert common.html_to_text("<p>Python</p><p>SQL &amp; tests</p><script>hidden</script>") == (
        "Python SQL & tests"
    )
    assert common.html_to_text(None) is None


@pytest.mark.parametrize("value", [None, "2026-12-10", "garbage", True, float("inf")])
def test_ambiguous_time_is_unknown(value):
    assert common.parse_timestamp(value) is None


def test_timezone_is_explicit_and_normalized():
    assert common.parse_timestamp("2026-12-10T12:00:00+02:00") == "2026-12-10T10:00:00+00:00"
    assert common.parse_timestamp(datetime(2026, 12, 10, tzinfo=UTC))
    assert common.parse_timestamp(0) == "1970-01-01T00:00:00+00:00"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/api/jobs",
        "http://jobicy.com/api/jobs",
        "https://jobicy.com/other",
        "https://user@jobicy.com/api/jobs",
    ],
)
def test_api_urls_are_restricted(url):
    with pytest.raises(common.AdapterError):
        common.fetch_json(url)


def mock_response(monkeypatch, body):
    class Opener:
        def open(self, request, timeout):
            assert timeout == 20
            return io.BytesIO(body)

    monkeypatch.setattr(common, "build_opener", lambda *a: Opener())


@pytest.mark.parametrize("body", [b"[]", b"not json", b'{"number": NaN}'])
def test_invalid_responses_are_safe_errors(monkeypatch, body):
    mock_response(monkeypatch, body)
    with pytest.raises(common.AdapterError):
        common.fetch_json("https://jobicy.com/api/jobs")


def test_valid_json_and_size_limit(monkeypatch):
    mock_response(monkeypatch, b'{"jobs": []}')
    assert common.fetch_json("https://jobicy.com/api/jobs") == {"jobs": []}
    monkeypatch.setattr(common, "MAX_RESPONSE_BYTES", 2)
    with pytest.raises(common.AdapterError, match="size limit"):
        common.fetch_json("https://jobicy.com/api/jobs")


def test_malformed_redirect_is_a_source_error():
    from urllib.request import Request

    handler = common._SourceRedirectHandler()
    with pytest.raises(common.AdapterError, match="invalid API URL"):
        handler.redirect_request(
            Request("https://jobicy.com/api/jobs"), None, 302, "Found", {}, "https://[bad"
        )


@pytest.mark.parametrize(
    "error",
    [
        URLError("private details"),
        HTTPError("https://jobicy.com/api/jobs", 429, "private details", {}, None),
    ],
)
def test_network_errors_do_not_expose_details(monkeypatch, error):
    class Opener:
        def open(self, *args, **kwargs):
            raise error

    monkeypatch.setattr(common, "build_opener", lambda *a: Opener())
    with pytest.raises(common.AdapterError) as exc:
        common.fetch_json("https://jobicy.com/api/jobs")
    assert "private details" not in str(exc.value)
