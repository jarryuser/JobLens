[English](README.md) | [Русский](README.ru.md) | [Українська](README.uk.md) | [Deutsch](README.de.md) | [Slovenčina](README.sk.md)

<div align="center">

# JobLens

**Імпорт вакансій з історією змін, дедуплікацією з поясненнями та пошуком за умовами роботи**

Python · PostgreSQL · CLI

</div>

## Огляд

Під час збирання вакансій із кількох платформ однакові назви можуть приховувати різні позиції, а відомості про формат і країну роботи часто неповні

JobLens зберігає вихідні записи та їхні версії, об’єднує вакансії лише за наявності достатніх доказів і пояснює результати пошуку

**Почати з демонстрації** можна за [покроковим сценарієм](docs/demo.md), який використовує вигадані дані та окрему базу

## Можливості

| Можливість | Поведінка |
|---|---|
| Імпорт | Обмежене завантаження з Arbeitnow і Jobicy, окремий набір для демонстрації |
| Історія | Повторний імпорт не створює дублікатів, зміни зберігаються як версії |
| Дедуплікація | Перевіряє докази того, що записи стосуються тієї самої вакансії роботодавця, й умови всіх записів групи |
| Пошук | Повертає match, mismatch і unknown з причинами та посиланнями на вихідні версії |
| Відгуки | Вигадані позначки для демонстрації, зв’язок зберігається після об’єднання |
| CSV | Один рядок на вакансію, вихідні посилання та причини фільтрації |

## Архітектура

```mermaid
flowchart LR
    A[Arbeitnow / Jobicy] --> C[Нормалізація]
    B[Вигадані дані] --> C
    C --> D[(PostgreSQL: записи та версії)]
    D --> E[Дедуплікація та журнал рішень]
    D --> F[Пошук і пояснення]
    E --> F
    F --> G[CLI / CSV]
```

Імпорт і дедуплікація виконуються окремо, щоб зберегти походження даних та історію рішень

## Швидка демонстрація

Потрібні Python 3.12+, uv і запущений Docker із Compose

```bash
bash scripts/demo.sh
```

Команда встановлює залежності, запускає PostgreSQL і створює окрему базу для кожного запуску з результатами в `exports/`

Встановлення залежностей і завантаження образу можуть потребувати доступу до мережі. Сама демонстрація використовує вигадані дані без запитів до платформ

У [сценарії демонстрації](docs/demo.md) описано кроки, очікувані результати та перегляд CSV

## Ручний запуск

Для роботи з локальною базою

```bash
uv sync --locked
docker compose up -d --wait
export DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens'

uv run joblens db init
uv run joblens import-demo
uv run joblens import-demo
uv run joblens stats
```

Після повторного імпорту чотири вихідні записи й чотири версії залишаються незмінними, змінюється лише журнал запусків

Щоб перевірити об’єднання та пошук у цій базі

```bash
uv run joblens import-dedup-demo
uv run joblens dedup --dataset demo
uv run joblens decisions --dataset demo
uv run joblens search --dataset demo --city Košice --country SK --include-mismatches
```

## Реальні джерела

```bash
uv run joblens import-live --source all --max-pages 1 --page-size 3
uv run joblens dedup --dataset live
uv run joblens search --dataset live --country SK --work-mode remote
mkdir -p exports
uv run joblens export-csv --dataset live --country SK --work-mode remote --output exports/live.csv
```

Завантаження залежить від доступності джерел і зберігає обмежену вибірку

Код завершення 2 вказує на частковий результат або помилку аргументів, 1 вказує на повну відмову

Джерела для атрибуції - [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) і [Jobicy](https://jobicy.com/jobs-rss-feed)

Комерційне використання Arbeitnow потребує окремого погодження за опублікованими умовами API

## Профіль пошуку та CSV

Країна роботи, країна проживання, право на роботу та відвідування офісу задаються окремо й діють лише для поточної команди

```bash
uv run joblens search --dataset live --country SK --work-mode remote \
  --residence-country SK --work-authorization SK=unknown --office-visits unknown
```

Приклад показує умовний профіль із невідомим правом на роботу. `--work-authorization` можна повторювати для різних країн, а незадані відомості залишаються невідомими. `--office-visits` приймає `unknown`, `none`, `occasional` або `regular`

`export-csv` приймає ті самі параметри профілю та обов’язковий `--output`

Наявний файл замінюється лише з `--force`

До CSV входять результати `match` і `unknown`, причини та посилання на всі вихідні записи

Групи з `mismatch` або `requires_review` виключаються

## Документація

- [Портфоліо-кейс](docs/portfolio.md) - завдання, рішення та приклад результату
- [Сценарій демонстрації](docs/demo.md) - підготовка бази, команди й очікувані результати
- [Контракт даних](docs/data-contract.md) - поля, правила та граничні випадки
- [Звіт про перевірку](docs/verification.md) - виконані перевірки й обмеження

Документація за посиланнями та текст пояснень CLI наразі доступні російською

## Стек

Python 3.12+, PostgreSQL 17, psycopg 3, Pydantic 2 і pycountry

Для середовища та перевірок використовуються uv, Docker Compose, pytest і Ruff

## Перевірки

[GitHub Actions](.github/workflows/ci.yml) перевіряє Python 3.12 і 3.13 з PostgreSQL 17: усі тести, Ruff, збирання та встановлення wheel. Workflow запускається при push, pull_request і вручну

[Опис CI та складу репозиторію](docs/ci.md) містить локальні команди, правила включення файлів і статус перевірки. [Перший запуск на GitHub](https://github.com/jarryuser/JobLens/actions/runs/52387823981) пройшов на обох версіях Python

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Для інтеграційних тестів один раз створіть окрему базу та задайте підключення

```bash
docker compose exec -T db createdb -U joblens joblens_test
export JOBLENS_TEST_DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens_test'
uv run pytest
```

Без `JOBLENS_TEST_DATABASE_URL` інтеграційні тести пропускаються

Локальний пароль Compose призначений для розробки

Щоб зупинити PostgreSQL зі збереженням даних, виконайте `docker compose down`

## Обмеження

- Інтерфейс працює в терміналі, автоматичного надсилання відгуків немає
- Адаптери реальних джерел поки не надають перевірених доказів, що ідентифікують вакансію роботодавця, тому об’єднання записів із різних джерел не гарантується
- Невідомі й суперечливі умови потребують уточнення. `unknown` залишається видимим у пошуку, а групи з `requires_review` виключаються з CSV
- Мережева перевірка охоплювала невелику вибірку, актуальність і закриття вакансій не синхронізуються
- Спірні групи перевіряються вручну, автоматичного поділу немає
