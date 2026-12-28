import argparse
import json
import os
import sys

import psycopg

from . import storage
from .dedup_demo import dedup_demo_records
from .demo import demo_records


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def _authorization_entries(entries: list[str]) -> dict[str, str]:
    result = {}
    for entry in entries:
        if entry.count("=") != 1:
            raise ValueError("Use COUNTRY=yes/no/unknown")
        country, status = (part.strip() for part in entry.split("="))
        country, status = country.upper(), status.lower()
        if country in result and result[country] != status:
            raise ValueError("Conflicting authorization declarations")
        result[country] = status
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="JobLens: import and inspect job records")
    commands = parser.add_subparsers(dest="command", required=True)
    database = commands.add_parser("db", help="Manage the database")
    database.add_subparsers(dest="db_command", required=True).add_parser(
        "init", help="Apply database migrations"
    )
    demo = commands.add_parser("import-demo", help="Import four fictional job records")
    demo.add_argument("--variant", choices=("original", "updated"), default="original")
    dedup_demo = commands.add_parser(
        "import-dedup-demo", help="Import six fictional comparison cases"
    )
    dedup_demo.add_argument("--variant", choices=("original", "conflicting"), default="original")
    for name, help_text in (
        ("dedup", "Compare candidates and merge only confirmed positions"),
        ("decisions", "Explain saved deduplication decisions"),
        ("jobs", "List grouped jobs, sources and review status"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--dataset", choices=("demo", "live"), required=True)
    search = commands.add_parser("search", help="Filter jobs with explanations")
    export = commands.add_parser("export-csv", help="Export filtered jobs as UTF-8 CSV")
    for command in (search, export):
        command.add_argument("--dataset", choices=("demo", "live"), required=True)
        command.add_argument("--city", action="append", default=[])
        command.add_argument("--country")
        command.add_argument("--residence-country", help="Residence country ISO code, optional")
        command.add_argument(
            "--work-authorization",
            action="append",
            default=[],
            metavar="COUNTRY=STATUS",
            help="Self-reported right to work: COUNTRY=yes/no/unknown; may be repeated",
        )
        command.add_argument(
            "--office-visits",
            choices=("unknown", "none", "occasional", "regular"),
            default="unknown",
            help="Acceptable office visits; does not imply relocation",
        )
        command.add_argument(
            "--work-mode", action="append", choices=("onsite", "hybrid", "remote"), default=[]
        )
        command.add_argument("--hide-applied", action="store_true")
    search.add_argument("--include-mismatches", action="store_true")
    export.add_argument("--output", required=True, help="Destination CSV file")
    export.add_argument("--force", action="store_true", help="Replace an existing destination file")
    applications = commands.add_parser("demo-applications", help="Manage fictional applications")
    application_commands = applications.add_subparsers(dest="application_command", required=True)
    add = application_commands.add_parser("add", help="Record a fictional application")
    add.add_argument("--source", required=True)
    add.add_argument("--external-id", required=True)
    add.add_argument(
        "--status", choices=("applied", "interview", "rejected", "offer"), default="applied"
    )
    add.add_argument("--applied-at", help="ISO timestamp with timezone, default: now")
    application_commands.add_parser("list", help="List fictional applications")
    live = commands.add_parser("import-live", help="Import a bounded sample of real jobs")
    live.add_argument("--source", choices=("all", "arbeitnow", "jobicy"), default="all")
    live.add_argument("--max-pages", type=_positive_int, default=1)
    live.add_argument("--page-size", type=_positive_int, default=20)
    commands.add_parser("stats", help="Show stored record and import counts")
    return parser


def _print_json(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False))


def _database_error() -> None:
    print(
        "Database operation failed; check DATABASE_URL, server availability "
        "and run 'joblens db init'.",
        file=sys.stderr,
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "import-live" and args.page_size > 100:
        print("--page-size must be between 1 and 100.", file=sys.stderr)
        return 2
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        print("Set DATABASE_URL before running this command.", file=sys.stderr)
        return 2

    if args.command in {"search", "export-csv"}:
        from .filtering import SearchProfile
        from .search import search_jobs

        try:
            profile = SearchProfile(
                cities=args.city,
                country=args.country,
                residence_country=args.residence_country,
                work_authorization=_authorization_entries(args.work_authorization),
                office_visits=args.office_visits,
                work_modes=args.work_mode,
                hide_applied=args.hide_applied,
            )
        except ValueError:
            print(
                "Invalid search profile; check ISO countries, city names "
                "and COUNTRY=yes/no/unknown.",
                file=sys.stderr,
            )
            return 2
        try:
            if args.command == "export-csv":
                from pathlib import Path

                from .exporting import export_csv

                result = export_csv(
                    database_url,
                    dataset=args.dataset,
                    profile=profile,
                    output=Path(args.output),
                    overwrite=args.force,
                )
            else:
                result = search_jobs(
                    database_url,
                    dataset=args.dataset,
                    profile=profile,
                    include_mismatches=args.include_mismatches,
                )
        except FileExistsError:
            print("Destination exists; choose another path or use --force.", file=sys.stderr)
            return 2
        except (OSError, ValueError):
            print(
                "Could not export CSV; check the destination and file permissions.", file=sys.stderr
            )
            return 1
        except (psycopg.Error, storage.StorageError):
            _database_error()
            return 1
        _print_json(result)
        return 0

    if args.command == "demo-applications":
        from datetime import datetime

        from .applications import add_demo_application, list_demo_applications

        try:
            if args.application_command == "list":
                result = list_demo_applications(database_url)
            else:
                applied_at = datetime.fromisoformat(args.applied_at) if args.applied_at else None
                result = add_demo_application(
                    database_url,
                    source=args.source,
                    external_id=args.external_id,
                    status=args.status,
                    applied_at=applied_at,
                )
        except ValueError:
            print(
                "Invalid demo application; choose an existing demo record and aware timestamp.",
                file=sys.stderr,
            )
            return 2
        except (psycopg.Error, storage.StorageError):
            _database_error()
            return 1
        _print_json(result)
        return 0

    if args.command == "import-live":
        from .importing import import_live

        result = import_live(
            database_url, source=args.source, max_pages=args.max_pages, page_size=args.page_size
        )
        _print_json(result)
        if result["status"] != "succeeded":
            print(
                "Live import incomplete; see per-source errors and runs in JSON.", file=sys.stderr
            )
        return {"succeeded": 0, "partial": 2, "failed": 1}[result["status"]]

    if args.command in {"dedup", "decisions", "jobs"}:
        from . import dedup_storage

        operation = {
            "dedup": dedup_storage.run_dedup,
            "decisions": dedup_storage.list_decisions,
            "jobs": dedup_storage.list_jobs,
        }[args.command]
        try:
            result = operation(database_url, dataset=args.dataset)
        except (psycopg.Error, storage.StorageError):
            _database_error()
            return 1
        _print_json(result)
        return 0

    if args.command in {"import-demo", "import-dedup-demo"}:
        results = []
        failed = False
        records_factory = demo_records if args.command == "import-demo" else dedup_demo_records
        for source, records in records_factory(args.variant).items():
            try:
                result = storage.import_records(
                    database_url, records, dataset="demo", source=source
                )
            except (psycopg.Error, storage.StorageError):
                _database_error()
                result = {"status": "failed", "source": source}
                failed = True
            else:
                failed = failed or result["status"] == "failed"
                if result["status"] != "succeeded":
                    print(f"Import for {source}: {result['status']}", file=sys.stderr)
            results.append(result)
        status = (
            "failed"
            if failed
            else ("partial" if any(r["status"] != "succeeded" for r in results) else "succeeded")
        )
        _print_json({"dataset": "demo", "variant": args.variant, "status": status, "runs": results})
        return 1 if failed else (2 if status == "partial" else 0)

    try:
        if args.command == "db":
            storage.initialize_database(database_url)
            _print_json({"status": "succeeded", "operation": "db_init"})
        elif args.command == "stats":
            _print_json(storage.get_stats(database_url))
    except (psycopg.Error, storage.StorageError):
        _database_error()
        return 1
    return 0
