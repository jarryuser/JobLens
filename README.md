[English](README.md) | [Русский](README.ru.md) | [Українська](README.uk.md) | [Deutsch](README.de.md) | [Slovenčina](README.sk.md)

<div align="center">

# JobLens

**Job import with change history, explainable deduplication, and search by work conditions**

Python · PostgreSQL · CLI

</div>

## Overview

When collecting jobs from several platforms, identical titles can hide different positions, and information about work arrangements and countries is often incomplete

JobLens preserves source records and their versions, merges jobs only when there is sufficient evidence, and explains search results

**Start with the demo** using the [step-by-step guide](docs/demo.md), which uses fictional data and a separate database

## Features

| Feature | Behavior |
|---|---|
| Import | Limited fetching from Arbeitnow and Jobicy, with a separate demo dataset |
| History | Repeated imports do not create duplicates, and changes are saved as versions |
| Deduplication | Checks job identity evidence and work conditions across all group members |
| Search | Returns match, mismatch, and unknown with reasons and links to source versions |
| Applications | Fictional markers for the demo remain linked after a merge |
| CSV | One row per job, with source links and filtering reasons |

## Architecture

```mermaid
flowchart LR
    A[Arbeitnow / Jobicy] --> C[Normalization]
    B[Fictional data] --> C
    C --> D[(PostgreSQL: records and versions)]
    D --> E[Deduplication and decision log]
    D --> F[Search and explanations]
    E --> F
    F --> G[CLI / CSV]
```

Import and deduplication run separately to preserve data provenance and decision history

## Quick demo

Requires Python 3.12+, uv, and Docker running with Compose

```bash
bash scripts/demo.sh
```

The command installs dependencies, starts PostgreSQL, and creates a separate database for each run, with results in `exports/`

Installing dependencies and pulling the image may require network access. The demo itself uses fictional data without querying the platforms

The [demo guide](docs/demo.md) covers the steps, expected results, and how to view the CSV

## Manual setup

To work with a local database

```bash
uv sync --locked
docker compose up -d --wait
export DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens'

uv run joblens db init
uv run joblens import-demo
uv run joblens import-demo
uv run joblens stats
```

After the second import, the four source records and four versions remain unchanged, and only the run log changes

To check merging and search in this database

```bash
uv run joblens import-dedup-demo
uv run joblens dedup --dataset demo
uv run joblens decisions --dataset demo
uv run joblens search --dataset demo --city Košice --country SK --include-mismatches
```

## Live sources

```bash
uv run joblens import-live --source all --max-pages 1 --page-size 3
uv run joblens dedup --dataset live
uv run joblens search --dataset live --country SK --work-mode remote
mkdir -p exports
uv run joblens export-csv --dataset live --country SK --work-mode remote --output exports/live.csv
```

Fetching depends on source availability and saves a limited sample

Exit code 2 indicates a partial result or an argument error, while 1 indicates total failure

Sources for attribution are [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) and [Jobicy](https://jobicy.com/jobs-rss-feed)

Commercial use of Arbeitnow requires separate approval under its published API terms

## Search profile and CSV

Country of work, country of residence, work authorization, and office visits are set separately and apply only to the current command

```bash
uv run joblens search --dataset live --country SK --work-mode remote \
  --residence-country SK --work-authorization SK=unknown --office-visits unknown
```

The example shows a hypothetical profile with unknown work authorization. `--work-authorization` can be repeated for different countries, and unspecified information remains unknown. `--office-visits` accepts `unknown`, `none`, `occasional`, or `regular`

`export-csv` accepts the same profile parameters and requires `--output`

An existing file is replaced only with `--force`

The CSV includes `match` and `unknown` results, reasons, and links to all source records

Groups with `mismatch` or `requires_review` are excluded

## Documentation

- [Portfolio case study](docs/portfolio.md) - goals, decisions, and an example result
- [Demo guide](docs/demo.md) - database setup, commands, and expected results
- [Data contract](docs/data-contract.md) - fields, rules, and edge cases
- [Verification report](docs/verification.md) - checks performed and limitations

The linked documentation and CLI explanation text are currently in Russian

## Stack

Python 3.12+, PostgreSQL 17, psycopg 3, Pydantic 2, and pycountry

uv, Docker Compose, pytest, and Ruff are used for the environment and checks

## Checks

[GitHub Actions](.github/workflows/ci.yml) checks Python 3.12 and 3.13 with PostgreSQL 17: all tests, Ruff, wheel building and installation. The workflow runs on push, pull_request, and manual dispatch

The [CI and repository contents guide](docs/ci.md) covers local commands, file inclusion rules, and verification status. The [first GitHub run](https://github.com/jarryuser/JobLens/actions/runs/52387823981) passed on both Python versions

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

For integration tests, create a separate database once and set the connection

```bash
docker compose exec -T db createdb -U joblens joblens_test
export JOBLENS_TEST_DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens_test'
uv run pytest
```

Integration tests are skipped without `JOBLENS_TEST_DATABASE_URL`

The local Compose password is intended for development

To stop PostgreSQL while keeping its data, run `docker compose down`

## Limitations

- The interface runs in the terminal and does not send applications automatically
- Live adapters do not yet provide verified evidence identifying the employer's job opening, so cross-source merges are not guaranteed
- Unknown and conflicting conditions require clarification. `unknown` remains visible in search, while groups with `requires_review` are excluded from CSV
- Network verification covered a small sample, and job freshness and closure are not synchronized
- Disputed groups are reviewed manually, with no automatic splitting
