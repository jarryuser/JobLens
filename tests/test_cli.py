import json
from copy import deepcopy

import psycopg
import pytest

from joblens import cli
from joblens.demo import demo_records


def test_help_without_database(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    assert "import-demo" in capsys.readouterr().out


def test_missing_database(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert cli.main(["stats"]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert "DATABASE_URL" in output.err


@pytest.mark.parametrize(
    "args",
    [
        ["--max-pages", "0"],
        ["--page-size", "0"],
        ["--page-size", "101"],
    ],
)
def test_invalid_live_import_bounds(args, capsys):
    try:
        result = cli.main(["import-live", *args])
    except SystemExit as exc:
        result = exc.code
    assert result == 2


@pytest.mark.parametrize("status,exit_code", [("succeeded", 0), ("partial", 2), ("failed", 1)])
def test_live_import_command(monkeypatch, capsys, status, exit_code):
    from joblens import importing

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    calls = []

    def run(url, **kwargs):
        calls.append(kwargs)
        return {"status": status}

    monkeypatch.setattr(importing, "import_live", run)
    assert cli.main(["import-live", "--source", "jobicy", "--max-pages", "2"]) == exit_code
    assert calls == [{"source": "jobicy", "max_pages": 2, "page_size": 20}]
    assert json.loads(capsys.readouterr().out)["status"] == status


@pytest.mark.parametrize("command", ["dedup", "decisions", "jobs"])
def test_dedup_requires_explicit_dataset(command):
    with pytest.raises(SystemExit) as exc:
        cli.main([command])
    assert exc.value.code == 2


@pytest.mark.parametrize(
    "command,function",
    [
        ("dedup", "run_dedup"),
        ("decisions", "list_decisions"),
        ("jobs", "list_jobs"),
    ],
)
def test_dedup_command_dispatch(monkeypatch, capsys, command, function):
    from joblens import dedup_storage

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    calls = []

    def operation(url, *, dataset):
        calls.append(dataset)
        return {"dataset": dataset, "status": "succeeded"}

    monkeypatch.setattr(dedup_storage, function, operation)
    assert cli.main([command, "--dataset", "demo"]) == 0
    assert calls == ["demo"]
    assert json.loads(capsys.readouterr().out)["dataset"] == "demo"


def test_dedup_database_failure_hides_connection_details(monkeypatch, capsys):
    from joblens import dedup_storage

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")

    def fail(*args, **kwargs):
        raise cli.storage.StorageError("password private-secret")

    monkeypatch.setattr(dedup_storage, "run_dedup", fail)
    assert cli.main(["dedup", "--dataset", "demo"]) == 1
    output = capsys.readouterr()
    assert "private-secret" not in output.out + output.err


def test_search_profile_flags_and_audit_dispatch(monkeypatch, capsys):
    from joblens import search

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    calls = []

    def operation(url, **kwargs):
        calls.append(kwargs)
        return {"counts": {"match": 0}, "jobs": []}

    monkeypatch.setattr(search, "search_jobs", operation)
    assert (
        cli.main(
            [
                "search",
                "--dataset",
                "demo",
                "--city",
                "Košice",
                "--country",
                "sk",
                "--work-mode",
                "remote",
                "--hide-applied",
                "--include-mismatches",
            ]
        )
        == 0
    )
    assert calls[0]["profile"].country == "SK"
    assert calls[0]["profile"].cities == ["Košice"]
    assert calls[0]["profile"].hide_applied is True
    assert calls[0]["include_mismatches"] is True
    assert json.loads(capsys.readouterr().out)["jobs"] == []


@pytest.mark.parametrize("flags", [["--country", "ZZ"], ["--city", "  "]])
def test_invalid_search_profile_is_usage_error(monkeypatch, capsys, flags):
    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    assert cli.main(["search", "--dataset", "demo", *flags]) == 2
    assert "Invalid search profile" in capsys.readouterr().err


def test_demo_application_command_dispatch(monkeypatch, capsys):
    from joblens import applications

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    calls = []

    def operation(url, **kwargs):
        calls.append(kwargs)
        return {"created": True}

    monkeypatch.setattr(applications, "add_demo_application", operation)
    assert (
        cli.main(
            [
                "demo-applications",
                "add",
                "--source",
                "demo_board_a",
                "--external-id",
                "101",
                "--applied-at",
                "2026-12-11T12:00:00+01:00",
            ]
        )
        == 0
    )
    assert calls[0]["applied_at"].utcoffset().total_seconds() == 3600
    assert json.loads(capsys.readouterr().out)["created"] is True


def test_demo_application_domain_error_is_safe(monkeypatch, capsys):
    from joblens import applications

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")

    def operation(*args, **kwargs):
        raise ValueError("private internal detail")

    monkeypatch.setattr(applications, "add_demo_application", operation)
    assert cli.main(["demo-applications", "add", "--source", "jobicy", "--external-id", "1"]) == 2
    assert "private internal detail" not in capsys.readouterr().err


@pytest.mark.parametrize(
    "command", [["search", "--dataset", "live"], ["demo-applications", "list"]]
)
def test_new_commands_hide_database_errors(monkeypatch, capsys, command):
    from joblens import applications, search

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")

    def operation(*args, **kwargs):
        raise cli.storage.StorageError("private DSN")

    monkeypatch.setattr(applications, "list_demo_applications", operation)
    monkeypatch.setattr(search, "search_jobs", operation)
    assert cli.main(command) == 1
    assert "private DSN" not in capsys.readouterr().err


def test_export_cli_passes_profile_path_and_force(monkeypatch, capsys, tmp_path):
    from joblens import exporting

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    calls = []

    def operation(url, **kwargs):
        calls.append(kwargs)
        return {"written": 2}

    monkeypatch.setattr(exporting, "export_csv", operation)
    path = tmp_path / "result.csv"
    assert (
        cli.main(
            ["export-csv", "--dataset", "demo", "--country", "sk", "--output", str(path), "--force"]
        )
        == 0
    )
    assert calls[0]["output"] == path
    assert calls[0]["overwrite"] is True
    assert calls[0]["profile"].country == "SK"
    assert json.loads(capsys.readouterr().out)["written"] == 2


def test_extended_profile_flags_are_explicit_and_scoped(monkeypatch, capsys):
    from joblens import search

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    profiles = []

    def operation(url, **kwargs):
        profiles.append(kwargs["profile"])
        return {"jobs": []}

    monkeypatch.setattr(search, "search_jobs", operation)
    assert (
        cli.main(
            [
                "search",
                "--dataset",
                "live",
                "--country",
                "SK",
                "--residence-country",
                "sk",
                "--work-authorization",
                "sk=yes",
                "--work-authorization",
                "DE=unknown",
                "--office-visits",
                "occasional",
            ]
        )
        == 0
    )
    assert profiles[0].residence_country == "SK"
    assert profiles[0].work_authorization == {"SK": "yes", "DE": "unknown"}
    assert profiles[0].office_visits == "occasional"


@pytest.mark.parametrize(
    "flags",
    [
        ["--residence-country", "ZZ"],
        ["--work-authorization", "yes"],
        ["--work-authorization", "ZZ=yes"],
        ["--work-authorization", "SK=true"],
        ["--work-authorization", "SK=yes", "--work-authorization", "sk=no"],
    ],
)
def test_invalid_extended_profile_is_rejected(monkeypatch, capsys, flags):
    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    assert cli.main(["search", "--dataset", "live", *flags]) == 2
    assert "Invalid search profile" in capsys.readouterr().err


def test_csv_export_receives_same_extended_profile(monkeypatch, capsys, tmp_path):
    from joblens import exporting

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    profiles = []

    def operation(url, **kwargs):
        profiles.append(kwargs["profile"])
        return {"written": 0}

    monkeypatch.setattr(exporting, "export_csv", operation)
    assert (
        cli.main(
            [
                "export-csv",
                "--dataset",
                "live",
                "--output",
                str(tmp_path / "result.csv"),
                "--residence-country",
                "SK",
                "--work-authorization",
                "SK=no",
                "--office-visits",
                "none",
            ]
        )
        == 0
    )
    assert profiles[0].residence_country == "SK"
    assert profiles[0].work_authorization == {"SK": "no"}
    assert profiles[0].office_visits == "none"


@pytest.mark.parametrize("error,code", [(FileExistsError, 2), (PermissionError, 1)])
def test_export_cli_file_errors_are_safe(monkeypatch, capsys, error, code):
    from joblens import exporting

    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")

    def operation(*args, **kwargs):
        raise error("private filesystem details")

    monkeypatch.setattr(exporting, "export_csv", operation)
    assert cli.main(["export-csv", "--dataset", "demo", "--output", "result.csv"]) == code
    assert "private filesystem details" not in capsys.readouterr().err


def test_demo_imports_each_source(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    calls = []

    def import_records(url, records, *, dataset, source):
        calls.append((records, dataset, source))
        return {"status": "succeeded", "new": len(records)}

    monkeypatch.setattr(cli.storage, "import_records", import_records)
    assert cli.main(["import-demo"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "succeeded"
    assert len(calls) == 2
    assert sum(len(records) for records, _, _ in calls) == 4
    for records, dataset, source in calls:
        assert dataset == "demo"
        assert all(r["source"] == source for r in records)


def test_database_failure_does_not_leak_secrets_or_stop_other_source(monkeypatch, capsys):
    secret = "postgresql://user:very-secret@localhost/test"
    monkeypatch.setenv("DATABASE_URL", secret)
    calls = []

    def import_records(url, records, *, dataset, source):
        calls.append(source)
        if len(calls) == 1:
            raise psycopg.OperationalError(f"Cannot connect to {secret}")
        return {"status": "succeeded"}

    monkeypatch.setattr(cli.storage, "import_records", import_records)
    assert cli.main(["import-demo"]) == 1
    output = capsys.readouterr()
    assert len(calls) == 2
    assert "very-secret" not in output.out + output.err
    assert json.loads(output.out)["status"] == "failed"


def test_partial_import_has_nonzero_exit(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://local/test")
    monkeypatch.setattr(cli.storage, "import_records", lambda *a, **k: {"status": "partial"})
    assert cli.main(["import-demo"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "partial"


@pytest.mark.parametrize("command", [["stats"], ["db", "init"]])
@pytest.mark.parametrize("error_type", [psycopg.OperationalError, cli.storage.StorageError])
def test_database_command_failure_is_safe(command, error_type, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@localhost/test")

    def fail(url):
        raise error_type("password secret")

    monkeypatch.setattr(cli.storage, "get_stats", fail)
    monkeypatch.setattr(cli.storage, "initialize_database", fail)
    assert cli.main(command) == 1
    output = capsys.readouterr()
    assert "secret" not in output.out + output.err


def test_updated_demo_changes_one_record_only():
    original = deepcopy(demo_records())
    updated = demo_records("updated")
    changed = []
    for source in original:
        for before, after in zip(original[source], updated[source], strict=True):
            before.pop("observed_at")
            after.pop("observed_at")
            if before != after:
                changed.append((before, after))
    assert len(changed) == 1
    before, after = changed[0]
    assert before["description_text"] != after["description_text"]
    assert after["description_text"] == after["raw_payload"]["description"]


def test_original_demo_has_stable_content_and_independent_ids():
    first, second = demo_records(), demo_records()
    for source in first:
        for before, after in zip(first[source], second[source], strict=True):
            assert before.pop("observed_at")
            assert after.pop("observed_at")
            assert before == after
    assert first["demo_board_a"][0]["external_id"] == first["demo_board_b"][0]["external_id"]
