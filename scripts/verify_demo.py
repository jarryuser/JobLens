"""Run the fictional demonstration against an empty PostgreSQL schema."""

import argparse
import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg

from joblens.csv_export import CSV_COLUMNS
from joblens.profile_demo import PROFILE_REASONS, PROFILE_SOURCE, profile_demo_records
from joblens.storage import import_records


class DemoError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise DemoError(message)


def run_demo(database_url: str, output_dir: Path) -> dict:
    with psycopg.connect(database_url) as conn:
        schema, search_path = conn.execute(
            "SELECT current_schema(), current_schemas(false)"
        ).fetchone()
        require(
            schema and search_path == [schema], "Select exactly one effective schema for the demo"
        )
        relations = conn.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() LIMIT 1"
        ).fetchall()
        require(
            not relations, "Use an empty database/schema; existing relations will not be changed"
        )
    require(not output_dir.exists(), "Output directory already exists; choose a fresh path")
    output_dir.mkdir(parents=True)
    child_env = os.environ | {"DATABASE_URL": database_url}
    step = 0

    def save_result(name, result):
        nonlocal step
        step += 1
        (output_dir / f"{step:02d}-{name}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"OK {step:02d} {name}")
        return result

    def command(name, *args):
        process = subprocess.run(
            [sys.executable, "-m", "joblens", *args],
            env=child_env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        require(process.returncode == 0, f"Step {name} failed (exit {process.returncode})")
        try:
            result = json.loads(process.stdout)
        except ValueError:
            raise DemoError(f"Step {name} did not return JSON") from None
        return save_result(name, result)

    def counts(name, records, versions, jobs):
        actual = command(name, "stats")["counts"]
        require(actual["source_records"] == records, f"{name}: unexpected source record count")
        require(actual["record_versions"] == versions, f"{name}: unexpected version count")
        require(actual["jobs"] == jobs, f"{name}: unexpected job count")
        return actual

    def csv_export(name, expected, *flags):
        path = output_dir / f"{name}.csv"
        summary = command(
            name,
            "export-csv",
            "--dataset",
            "demo",
            "--city",
            "Košice",
            "--country",
            "SK",
            "--output",
            str(path),
            *flags,
        )
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            require(reader.fieldnames == list(CSV_COLUMNS), f"{name}: unexpected CSV headers")
            rows = list(reader)
        require(len(rows) == expected == summary["written"], f"{name}: unexpected CSV row count")
        for row in rows:
            require(row["dataset"] == "demo", f"{name}: non-demo data in export")
            require(row["filter_status"] in {"match", "unknown"}, f"{name}: mismatch exported")
            require(row["last_seen_at"].endswith("Z"), f"{name}: timestamp is not UTC")
            for key in ("sources", "source_urls", "reasons", "demo_application_status"):
                require(isinstance(json.loads(row[key]), list), f"{name}: invalid JSON array")
        return summary, rows

    command("init", "db", "init")
    command("repeat-init", "db", "init")
    command("basic-import", "import-demo")
    command("repeat-basic", "import-demo")
    counts("basic-counts", 4, 4, 4)
    command("update-description", "import-demo", "--variant", "updated")
    command("repeat-update", "import-demo", "--variant", "updated")
    counts("updated-counts", 4, 5, 4)
    command("comparison-examples", "import-dedup-demo")
    command("repeat-comparison-examples", "import-dedup-demo")
    counts("before-merge", 10, 11, 10)
    merged = command("dedup", "dedup", "--dataset", "demo")
    require(merged["jobs"] == 9 and merged["merged_jobs"] == 1, "Confirmed pair was not merged")
    require(
        merged["outcomes"] == {"merge": 1, "keep_separate": 2, "insufficient_evidence": 1},
        "Unexpected comparison outcomes",
    )
    repeated = command("repeat-dedup", "dedup", "--dataset", "demo")
    require(repeated["new_decisions"] == repeated["merged_jobs"] == 0, "Dedup is not repeatable")
    command("decisions", "decisions", "--dataset", "demo")
    application = command(
        "application",
        "demo-applications",
        "add",
        "--source",
        "demo_dedup_a",
        "--external-id",
        "confirmed",
    )
    repeated_app = command(
        "repeat-application",
        "demo-applications",
        "add",
        "--source",
        "demo_dedup_a",
        "--external-id",
        "confirmed",
    )
    require(application["created"] and not repeated_app["created"], "Application was duplicated")
    require(
        application["application"]["id"] == repeated_app["application"]["id"],
        "Repeated application changed identity",
    )
    search = command("search", "search", "--dataset", "demo", "--city", "Košice", "--country", "SK")
    require(
        search["counts"] == {"match": 6, "mismatch": 1, "unknown": 2}, "Unexpected filter counts"
    )
    baseline, rows = csv_export("baseline", 8)
    merged_row = next((row for row in rows if row["dedup_status"] == "merged"), None)
    require(merged_row is not None, "Merged job missing from CSV")
    require(len(json.loads(merged_row["source_urls"])) == 2, "Merged attribution missing")
    require(json.loads(merged_row["demo_application_status"]) == ["applied"], "Application missing")
    hidden, _ = csv_export("hide-applied", 7, "--hide-applied")
    command("conflicting-update", "import-dedup-demo", "--variant", "conflicting")
    conflict = command("recheck-conflict", "dedup", "--dataset", "demo")
    require(
        conflict["requires_review"] == 1 and conflict["merged_jobs"] == 0,
        "Conflicting group was not marked for review",
    )
    counts("conflict-counts", 10, 12, 9)
    decisions = command("conflict-decisions", "decisions", "--dataset", "demo")["decisions"]
    require(
        any(row["stale"] and row["outcome"] == "merge" for row in decisions),
        "Old merge decision was not invalidated",
    )
    require(
        any(not row["stale"] and row["reason_code"] == "identity_conflict" for row in decisions),
        "Conflict explanation was not saved",
    )
    conflict_csv, _ = csv_export("conflict", 7)
    require(conflict_csv["excluded_review"] == 1, "Review group was exported")
    command("restore-conditions", "import-dedup-demo")
    restored = command("recheck-restored", "dedup", "--dataset", "demo")
    require(restored["requires_review"] == 0, "Restored group still requires review")
    base_counts = counts("base-counts", 10, 13, 9)
    restored_csv, _ = csv_export("restored", 8)

    def import_profile(name):
        result = save_result(
            name,
            import_records(
                database_url, profile_demo_records(), dataset="demo", source=PROFILE_SOURCE
            ),
        )
        require(result["status"] == "succeeded", f"{name}: profile import failed")
        return result

    imported = import_profile("profile-import")
    repeated = import_profile("repeat-profile-import")
    require(imported["new"] == 5 and repeated["unchanged"] == 5, "Profile import is not repeatable")
    require(repeated["new"] == repeated["changed"] == 0, "Profile records were duplicated")

    scenarios = (
        ("unknown", ("--work-authorization", "SK=yes"), ("unknown",) * 5),
        (
            "positive",
            (
                "--residence-country",
                "DE",
                "--work-authorization",
                "DE=yes",
                "--office-visits",
                "regular",
            ),
            ("match", "match", "match", "unknown", "match"),
        ),
        (
            "negative",
            (
                "--residence-country",
                "SK",
                "--work-authorization",
                "DE=no",
                "--work-authorization",
                "SK=no",
                "--office-visits",
                "none",
            ),
            ("mismatch",) * 5,
        ),
    )
    profile_scenarios = {}
    for name, flags, expected in scenarios:
        common = ("--dataset", "demo", "--city", "Košice", "--country", "SK", *flags)
        found = command(f"profile-{name}-search", "search", *common, "--include-mismatches")
        jobs = found["jobs"]
        roles = {
            source["external_id"]: job
            for job in jobs
            for source in job["sources"]
            if source["source"] == PROFILE_SOURCE
        }
        require(set(roles) == set(PROFILE_REASONS), f"{name}: missing profile roles")
        role_results = {}
        role_counts = {"match": 0, "mismatch": 0, "unknown": 0}
        for role, expected_status in zip(PROFILE_REASONS, expected, strict=True):
            job = roles[role]
            code = PROFILE_REASONS[role]
            reason = next(
                (item for item in job["reasons"] if item["code"].startswith(code + "_")), None
            )
            require(
                job["status"] == expected_status and reason and reason["status"] == expected_status,
                f"{name}: unexpected result for {role}",
            )
            role_counts[job["status"]] += 1
            role_results[role] = {
                "status": job["status"],
                "reason_code": reason["code"],
                "reason_status": reason["status"],
            }
        path = output_dir / f"profile-{name}.csv"
        exported = command(f"profile-{name}-export", "export-csv", *common, "--output", str(path))
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            require(reader.fieldnames == list(CSV_COLUMNS), f"{name}: unexpected CSV headers")
            csv_rows = list(reader)
        expected_jobs = {
            job["job_id"]: job
            for job in jobs
            if job["status"] != "mismatch" and not job["requires_review"]
        }
        require(
            len(csv_rows) == exported["written"] == len(expected_jobs)
            and {row["job_id"] for row in csv_rows} == set(expected_jobs),
            f"{name}: CSV jobs differ from search",
        )
        for row in csv_rows:
            job = expected_jobs[row["job_id"]]
            require(
                row["filter_status"] == job["status"]
                and json.loads(row["reasons"]) == job["reasons"],
                f"{name}: CSV reasons differ from search",
            )
        profile_scenarios[name] = {
            "counts": role_counts,
            "roles": role_results,
            "csv_rows": exported["written"],
        }
    final_counts = counts("final-counts", 15, 18, 14)
    summary = {
        "status": "succeeded",
        "network_used": False,
        "steps": step,
        "base_counts": base_counts,
        "counts": final_counts,
        "profile_scenarios": profile_scenarios,
        "baseline_rows": baseline["written"],
        "hide_applied_rows": hidden["written"],
        "conflict_rows": conflict_csv["written"],
        "restored_rows": restored_csv["written"],
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--output-dir", type=Path, default=Path("exports/demo-run"))
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error("Set DATABASE_URL or provide --database-url")
    try:
        summary = run_demo(args.database_url, args.output_dir)
    except DemoError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (psycopg.Error, OSError, ValueError, subprocess.TimeoutExpired):
        print(
            "Demo failed; check the database, output permissions and saved step results",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
