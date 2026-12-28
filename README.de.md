[English](README.md) | [Русский](README.ru.md) | [Українська](README.uk.md) | [Deutsch](README.de.md) | [Slovenčina](README.sk.md)

<div align="center">

# JobLens

**Import von Stellenanzeigen mit Änderungshistorie, nachvollziehbarer Deduplizierung und Suche nach Arbeitsbedingungen**

Python · PostgreSQL · CLI

</div>

## Überblick

Beim Sammeln von Stellenanzeigen aus mehreren Quellen können sich hinter gleichen Titeln unterschiedliche Positionen verbergen. Angaben zum Arbeitsmodell und zum Arbeitsland sind oft unvollständig

JobLens speichert Originaleinträge und ihre Versionen, führt Stellenanzeigen nur bei ausreichenden Belegen zusammen und zeigt die Gründe für die Suchergebnisse

**Der Einstieg über die Demo** gelingt mit der [Schritt-für-Schritt-Anleitung](docs/demo.md), die fiktive Daten und eine separate Datenbank verwendet

## Funktionen

| Funktion | Verhalten |
|---|---|
| Import | Begrenzter Abruf von Arbeitnow und Jobicy, separater Datensatz für die Demo |
| Verlauf | Ein erneuter Import erzeugt keine Duplikate, Änderungen werden als Versionen gespeichert |
| Deduplizierung | Prüfung der Nachweise für dieselbe Stelle beim Arbeitgeber und der Bedingungen aller Gruppenmitglieder |
| Suche | Ergebnisse match, mismatch und unknown mit Gründen und Verweisen auf die Quellversionen |
| Bewerbungen | Fiktive Bewerbungsvermerke für die Demo, deren Zuordnung nach dem Zusammenführen erhalten bleibt |
| CSV | Eine Zeile pro Stelle, Quelllinks und Gründe für die Filterung |

## Architektur

```mermaid
flowchart LR
    A[Arbeitnow / Jobicy] --> C[Normalisierung]
    B[Fiktive Daten] --> C
    C --> D[(PostgreSQL: Einträge und Versionen)]
    D --> E[Deduplizierung und Entscheidungsprotokoll]
    D --> F[Suche und Erklärungen]
    E --> F
    F --> G[CLI / CSV]
```

Import und Deduplizierung laufen getrennt, damit die Herkunft der Daten und die Entscheidungshistorie erhalten bleiben

## Schnelle Demo

Benötigt werden Python 3.12+, uv und eine laufende Docker-Installation mit Compose

```bash
bash scripts/demo.sh
```

Der Befehl installiert die Abhängigkeiten, startet PostgreSQL und erstellt für jeden Durchlauf eine separate Datenbank. Die Ergebnisse liegen unter `exports/`

Die Installation der Abhängigkeiten und das Herunterladen des Images können einen Netzwerkzugang erfordern. Die Demo selbst verwendet fiktive Daten und fragt keine Stellenportale ab

Die [Demo-Anleitung](docs/demo.md) beschreibt die Schritte, die erwarteten Ergebnisse und die Ansicht der CSV-Dateien

## Manueller Start

Für die Arbeit mit einer lokalen Datenbank

```bash
uv sync --locked
docker compose up -d --wait
export DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens'

uv run joblens db init
uv run joblens import-demo
uv run joblens import-demo
uv run joblens stats
```

Beim erneuten Import bleiben die vier Originaleinträge und vier Versionen unverändert. Nur das Protokoll der Importläufe ändert sich

Zum Prüfen der Zusammenführung und der Suche in dieser Datenbank

```bash
uv run joblens import-dedup-demo
uv run joblens dedup --dataset demo
uv run joblens decisions --dataset demo
uv run joblens search --dataset demo --city Košice --country SK --include-mismatches
```

## Reale Quellen

```bash
uv run joblens import-live --source all --max-pages 1 --page-size 3
uv run joblens dedup --dataset live
uv run joblens search --dataset live --country SK --work-mode remote
mkdir -p exports
uv run joblens export-csv --dataset live --country SK --work-mode remote --output exports/live.csv
```

Der Abruf hängt von der Verfügbarkeit der Quellen ab und speichert eine begrenzte Auswahl

Exit-Code 2 bedeutet ein Teilergebnis oder einen Argumentfehler, Exit-Code 1 einen vollständigen Fehlschlag

Die Quellenangaben verweisen auf [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) und [Jobicy](https://jobicy.com/jobs-rss-feed)

Die kommerzielle Nutzung von Arbeitnow erfordert laut den veröffentlichten API-Bedingungen eine gesonderte Vereinbarung

## Suchprofil und CSV

Die Parameter für Arbeitsland, Wohnsitzland, Arbeitsberechtigung und Bürobesuche werden getrennt angegeben und gelten nur für den aktuellen Befehl

```bash
uv run joblens search --dataset live --country SK --work-mode remote \
  --residence-country SK --work-authorization SK=unknown --office-visits unknown
```

Das Beispiel zeigt ein fiktives Profil mit unbekannter Arbeitsberechtigung. `--work-authorization` kann für verschiedene Länder wiederholt werden, nicht angegebene Informationen bleiben unbekannt. `--office-visits` akzeptiert `unknown`, `none`, `occasional` oder `regular`

`export-csv` akzeptiert dieselben Profilparameter und das erforderliche Argument `--output`

Eine vorhandene Datei wird nur mit `--force` überschrieben

Die CSV-Datei enthält Ergebnisse mit `match` und `unknown` sowie die Gründe und Links aller Originaleinträge

Gruppen mit `mismatch` oder `requires_review` werden ausgeschlossen

## Dokumentation

- [Portfolio-Fallstudie](docs/portfolio.md) - Aufgaben, Lösungen und ein Ergebnisbeispiel
- [Demo-Anleitung](docs/demo.md) - Datenbankvorbereitung, Befehle und erwartete Ergebnisse
- [Datenvertrag](docs/data-contract.md) - Felder, Regeln und Grenzfälle
- [Prüfbericht](docs/verification.md) - durchgeführte Prüfungen und Einschränkungen

Die verlinkte Dokumentation und die Begründungen der CLI sind derzeit auf Russisch

## Technologie

Python 3.12+, PostgreSQL 17, psycopg 3, Pydantic 2 und pycountry

Für die Umgebung und die Prüfungen werden uv, Docker Compose, pytest und Ruff verwendet

## Prüfungen

[GitHub Actions](.github/workflows/ci.yml) prüft Python 3.12 und 3.13 mit PostgreSQL 17. Der Workflow führt alle Tests und Ruff aus, baut und installiert das Wheel und startet bei push, pull_request sowie manuell

Die [Beschreibung von CI und Repository-Inhalt](docs/ci.md) enthält lokale Befehle, Regeln zur Aufnahme von Dateien und den Prüfstatus. Der [erste Lauf auf GitHub](https://github.com/jarryuser/JobLens/actions/runs/52387823981) war mit beiden Python-Versionen erfolgreich

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Für Integrationstests einmalig eine separate Datenbank erstellen und die Verbindung setzen

```bash
docker compose exec -T db createdb -U joblens joblens_test
export JOBLENS_TEST_DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens_test'
uv run pytest
```

Ohne `JOBLENS_TEST_DATABASE_URL` werden die Integrationstests übersprungen

Das lokale Compose-Passwort ist für die Entwicklung vorgesehen

PostgreSQL mit Erhalt der Daten anhalten - `docker compose down`

## Einschränkungen

- Die Oberfläche läuft im Terminal, Bewerbungen werden nicht automatisch versendet
- Die Adapter für reale Quellen liefern bislang keine geprüften Nachweise für die Identität einer Stelle beim Arbeitgeber, daher ist eine Zusammenführung über Quellen hinweg nicht garantiert
- Unbekannte und widersprüchliche Bedingungen erfordern Klärung. `unknown` bleibt in der Suche sichtbar, Gruppen mit `requires_review` werden aus der CSV-Datei ausgeschlossen.
- Die Netzwerkprüfung umfasste eine kleine Stichprobe, Aktualität und Schließung von Stellen werden nicht synchronisiert
- Umstrittene Gruppen werden manuell geprüft, eine automatische Trennung gibt es nicht
