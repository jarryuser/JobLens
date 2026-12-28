from joblens import importing
from joblens.adapters.common import AdapterError
from joblens.storage import StorageError


def test_source_failure_is_logged_and_other_source_continues(monkeypatch):
    calls = []

    class Broken:
        def iter_pages(**kwargs):
            raise AdapterError("Source returned HTTP 503")

    class Working:
        def iter_pages(**kwargs):
            yield [{"external_id": "fictional"}]

    monkeypatch.setattr(importing, "ADAPTERS", {"arbeitnow": Broken, "jobicy": Working})

    def store(url, records, *, dataset, source):
        calls.append((dataset, source))
        return {"status": "succeeded", "new": 1, "changed": 0, "unchanged": 0}

    def failed(url, source):
        calls.append(("failure", source))
        return {"status": "failed", "new": 0, "changed": 0, "unchanged": 0}

    monkeypatch.setattr(importing.storage, "import_records", store)
    monkeypatch.setattr(importing.storage, "record_source_failure", failed)
    result = importing.import_live("local", source="all", max_pages=1, page_size=2)
    assert result["status"] == "partial"
    assert calls == [("failure", "arbeitnow"), ("live", "jobicy")]


def test_later_page_failure_preserves_completed_page(monkeypatch):
    class Adapter:
        def iter_pages(**kwargs):
            yield [{}]
            raise AdapterError("Source returned invalid JSON")

    monkeypatch.setattr(importing, "ADAPTERS", {"arbeitnow": Adapter})
    monkeypatch.setattr(
        importing.storage,
        "import_records",
        lambda *a, **k: {
            "status": "succeeded",
            "new": 1,
            "changed": 0,
            "unchanged": 0,
        },
    )
    monkeypatch.setattr(
        importing.storage,
        "record_source_failure",
        lambda *a: {
            "status": "failed",
            "new": 0,
            "changed": 0,
            "unchanged": 0,
        },
    )
    result = importing.import_live("local", source="arbeitnow", max_pages=2, page_size=2)
    assert result["status"] == "partial"
    assert result["sources"][0]["pages"] == 1
    assert len(result["sources"][0]["runs"]) == 2


def test_malformed_pagination_continues_other_source(monkeypatch):
    from joblens.adapters import arbeitnow

    monkeypatch.setattr(
        arbeitnow,
        "fetch_json",
        lambda url: {
            "data": [],
            "links": {"next": "https://[bad"},
        },
    )

    class Working:
        def iter_pages(**kwargs):
            yield []

    monkeypatch.setattr(importing, "ADAPTERS", {"arbeitnow": arbeitnow, "jobicy": Working})
    monkeypatch.setattr(
        importing.storage,
        "record_source_failure",
        lambda *a: {
            "status": "failed",
            "new": 0,
            "changed": 0,
            "unchanged": 0,
        },
    )
    monkeypatch.setattr(
        importing.storage,
        "import_records",
        lambda *a, **k: {
            "status": "succeeded",
            "new": 0,
            "changed": 0,
            "unchanged": 0,
        },
    )
    result = importing.import_live("local", source="all", max_pages=1, page_size=2)
    assert result["status"] == "partial"
    assert result["sources"][1]["status"] == "succeeded"


def test_database_failure_continues_other_source(monkeypatch):
    class Adapter:
        def iter_pages(**kwargs):
            yield [{}]

    monkeypatch.setattr(importing, "ADAPTERS", {"arbeitnow": Adapter, "jobicy": Adapter})
    calls = []

    def store(*args, source, **kwargs):
        calls.append(source)
        if source == "arbeitnow":
            raise StorageError("private DSN")
        return {"status": "succeeded", "new": 1, "changed": 0, "unchanged": 0}

    monkeypatch.setattr(importing.storage, "import_records", store)
    result = importing.import_live("local", source="all", max_pages=1, page_size=2)
    assert calls == ["arbeitnow", "jobicy"]
    assert result["status"] == "partial"
    assert "private DSN" not in str(result)


def test_failure_logging_database_error_is_contained(monkeypatch):
    class Broken:
        def iter_pages(**kwargs):
            raise AdapterError("Source unavailable")

    class Working:
        def iter_pages(**kwargs):
            yield []

    def fail(*args):
        raise StorageError("private DSN")

    monkeypatch.setattr(importing, "ADAPTERS", {"arbeitnow": Broken, "jobicy": Working})
    monkeypatch.setattr(importing.storage, "record_source_failure", fail)
    monkeypatch.setattr(
        importing.storage,
        "import_records",
        lambda *a, **k: {
            "status": "succeeded",
            "new": 0,
            "changed": 0,
            "unchanged": 0,
        },
    )
    result = importing.import_live("local", source="all", max_pages=1, page_size=2)
    assert result["status"] == "partial"
    assert result["sources"][1]["status"] == "succeeded"
    assert "private DSN" not in str(result)
