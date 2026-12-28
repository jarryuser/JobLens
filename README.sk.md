[English](README.md) | [Русский](README.ru.md) | [Українська](README.uk.md) | [Deutsch](README.de.md) | [Slovenčina](README.sk.md)

<div align="center">

# JobLens

**Import pracovných ponúk s históriou zmien, vysvetliteľnou deduplikáciou a vyhľadávaním podľa pracovných podmienok**

Python · PostgreSQL · CLI

</div>

## Prehľad

Pri zhromažďovaní pracovných ponúk z viacerých platforiem sa za rovnakými názvami môžu skrývať rôzne pozície a údaje o forme a krajine práce sú často neúplné

JobLens uchováva pôvodné záznamy aj ich verzie, zlučuje ponuky len pri dostatočných dôkazoch a uvádza dôvody výsledkov vyhľadávania

**Začnite ukážkou** podľa [podrobného postupu](docs/demo.md), ktorý používa fiktívne údaje a samostatnú databázu

## Funkcie

| Funkcia | Správanie |
|---|---|
| Import | Obmedzené načítanie z Arbeitnow a Jobicy, samostatná množina údajov pre ukážku |
| História | Opakovaný import nevytvára duplikáty, zmeny sa ukladajú ako verzie |
| Deduplikácia | Kontrola dôkazov o totožnosti pracovného miesta u zamestnávateľa a podmienok všetkých členov skupiny |
| Vyhľadávanie | Výsledky match, mismatch a unknown s dôvodmi a odkazmi na verzie zdrojových záznamov |
| Evidencia prihlášok | Fiktívne záznamy o prihláškach v ukážke, ktorých prepojenie sa po zlúčení zachová |
| CSV | Jeden riadok na ponuku, odkazy na zdroje a dôvody filtrovania |

## Architektúra

```mermaid
flowchart LR
    A[Arbeitnow / Jobicy] --> C[Normalizácia]
    B[Fiktívne údaje] --> C
    C --> D[(PostgreSQL: záznamy a verzie)]
    D --> E[Deduplikácia a denník rozhodnutí]
    D --> F[Vyhľadávanie a vysvetlenia]
    E --> F
    F --> G[CLI / CSV]
```

Import a deduplikácia sa vykonávajú samostatne, aby sa zachoval pôvod údajov a história rozhodnutí

## Rýchla ukážka

Potrebujete Python 3.12+, uv a spustený Docker s Compose

```bash
bash scripts/demo.sh
```

Príkaz nainštaluje závislosti, spustí PostgreSQL a pre každý beh vytvorí samostatnú databázu s výsledkami v `exports/`

Inštalácia závislostí a stiahnutie obrazu môžu vyžadovať prístup k sieti. Samotná ukážka používa fiktívne údaje bez požiadaviek na pracovné portály

[Postup ukážky](docs/demo.md) opisuje kroky, očakávané výsledky a zobrazenie CSV

## Manuálne spustenie

Na prácu s lokálnou databázou

```bash
uv sync --locked
docker compose up -d --wait
export DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens'

uv run joblens db init
uv run joblens import-demo
uv run joblens import-demo
uv run joblens stats
```

Pri opakovanom importe zostanú štyri pôvodné záznamy a štyri verzie nezmenené, zmení sa len denník behov

Na overenie zlučovania a vyhľadávania v tejto databáze

```bash
uv run joblens import-dedup-demo
uv run joblens dedup --dataset demo
uv run joblens decisions --dataset demo
uv run joblens search --dataset demo --city Košice --country SK --include-mismatches
```

## Reálne zdroje

```bash
uv run joblens import-live --source all --max-pages 1 --page-size 3
uv run joblens dedup --dataset live
uv run joblens search --dataset live --country SK --work-mode remote
mkdir -p exports
uv run joblens export-csv --dataset live --country SK --work-mode remote --output exports/live.csv
```

Načítanie závisí od dostupnosti zdrojov a ukladá obmedzenú vzorku

Návratový kód 2 označuje čiastočný výsledok alebo chybu argumentov, kód 1 úplné zlyhanie

Zdroje sa uvádzajú ako [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) a [Jobicy](https://jobicy.com/jobs-rss-feed)

Komerčné využitie Arbeitnow podľa zverejnených podmienok API vyžaduje samostatný súhlas

## Profil vyhľadávania a CSV

Parametre krajiny práce, krajiny pobytu, oprávnenia pracovať a návštev kancelárie sa zadávajú samostatne a platia len pre aktuálny príkaz

```bash
uv run joblens search --dataset live --country SK --work-mode remote \
  --residence-country SK --work-authorization SK=unknown --office-visits unknown
```

Príklad ukazuje fiktívny profil s neznámym oprávnením pracovať. Parameter `--work-authorization` možno opakovať pre rôzne krajiny a nezadané údaje zostávajú neznáme. Parameter `--office-visits` prijíma hodnoty `unknown`, `none`, `occasional` alebo `regular`

`export-csv` prijíma rovnaké parametre profilu a povinný parameter `--output`

Existujúci súbor sa prepíše len s `--force`

CSV obsahuje výsledky `match` a `unknown`, dôvody a odkazy na všetky pôvodné záznamy

Skupiny s `mismatch` alebo `requires_review` sa vynechajú

## Dokumentácia

- [Prípadová štúdia do portfólia](docs/portfolio.md) - úlohy, riešenia a ukážka výsledku
- [Postup ukážky](docs/demo.md) - príprava databázy, príkazy a očakávané výsledky
- [Dátový kontrakt](docs/data-contract.md) - polia, pravidlá a hraničné prípady
- [Správa o overení](docs/verification.md) - vykonané kontroly a obmedzenia

Prepojená dokumentácia a texty vysvetlení v CLI sú momentálne v ruštine

## Technológie

Python 3.12+, PostgreSQL 17, psycopg 3, Pydantic 2 a pycountry

Na prostredie a kontroly sa používajú uv, Docker Compose, pytest a Ruff

## Kontroly

[GitHub Actions](.github/workflows/ci.yml) kontroluje Python 3.12 a 3.13 s PostgreSQL 17: všetky testy, Ruff, zostavenie a inštaláciu wheel. Workflow sa spúšťa pri push, pull_request aj ručne

[Opis CI a obsahu repozitára](docs/ci.md) obsahuje lokálne príkazy, pravidlá zahrnutia súborov a stav overenia. [Prvý beh na GitHube](https://github.com/jarryuser/JobLens/actions/runs/52387823981) prešiel na oboch verziách Pythonu

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Pre integračné testy raz vytvorte samostatnú databázu a nastavte pripojenie

```bash
docker compose exec -T db createdb -U joblens joblens_test
export JOBLENS_TEST_DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens_test'
uv run pytest
```

Bez `JOBLENS_TEST_DATABASE_URL` sa integračné testy preskočia

Lokálne heslo Compose je určené na vývoj

PostgreSQL so zachovaním údajov zastavíte príkazom `docker compose down`

## Obmedzenia

- Rozhranie funguje v termináli, automatické odosielanie žiadostí o prácu nie je dostupné
- Adaptéry reálnych zdrojov zatiaľ neposkytujú overené dôkazy o totožnosti pracovného miesta u zamestnávateľa, preto zlúčenie naprieč zdrojmi nie je zaručené
- Neznáme a protichodné podmienky si vyžadujú objasnenie. `unknown` zostáva vo vyhľadávaní viditeľné, skupiny s `requires_review` sa z CSV vylučujú.
- Sieťové overenie zahŕňalo malú vzorku, aktuálnosť a uzatváranie ponúk sa nesynchronizujú
- Sporné skupiny sa kontrolujú ručne, automatické rozdelenie nie je dostupné
