[English](README.md) | [Русский](README.ru.md) | [Українська](README.uk.md) | [Deutsch](README.de.md) | [Slovenčina](README.sk.md)

<div align="center">

# JobLens

**Импорт вакансий с историей изменений, объяснимой дедупликацией и поиском по условиям работы**

Python · PostgreSQL · CLI

</div>

## Обзор

При сборе вакансий с нескольких площадок одинаковые названия могут скрывать разные позиции, а сведения о формате и стране работы часто неполны

JobLens сохраняет исходные записи и их версии, объединяет вакансии только при достаточных доказательствах и показывает причины результатов поиска

**Начать с демонстрации** можно по [пошаговому сценарию](docs/demo.md), который использует вымышленные данные и отдельную базу

## Возможности

| Возможность | Поведение |
|---|---|
| Импорт | Ограниченная загрузка из Arbeitnow и Jobicy, отдельный набор для демонстрации |
| История | Повторный импорт не создаёт дубликатов, изменения сохраняются как версии |
| Дедупликация | Проверка доказательств позиции работодателя и условий всех участников группы |
| Поиск | Результаты match, mismatch и unknown с причинами и ссылками на исходные версии |
| Отклики | Вымышленные отметки для demo с сохранением связи после объединения |
| CSV | Одна строка на вакансию, исходные ссылки и причины фильтрации |

## Архитектура

```mermaid
flowchart LR
    A[Arbeitnow / Jobicy] --> C[Нормализация]
    B[Вымышленные данные] --> C
    C --> D[(PostgreSQL: записи и версии)]
    D --> E[Дедупликация и журнал решений]
    D --> F[Поиск и объяснения]
    E --> F
    F --> G[CLI / CSV]
```

Импорт и дедупликация выполняются отдельно, чтобы сохранить происхождение данных и историю решений

## Быстрая демонстрация

Нужны Python 3.12+, uv и запущенный Docker с Compose

```bash
bash scripts/demo.sh
```

Команда устанавливает зависимости, запускает PostgreSQL и создаёт отдельную базу для каждого прогона с результатами в `exports/`

Установка зависимостей и загрузка образа могут потребовать сеть. Сама демонстрация использует вымышленные данные без запросов к площадкам

В [сценарии демонстрации](docs/demo.md) описаны шаги, ожидаемые результаты и просмотр CSV

## Ручной запуск

Для работы с локальной базой

```bash
uv sync --locked
docker compose up -d --wait
export DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens'

uv run joblens db init
uv run joblens import-demo
uv run joblens import-demo
uv run joblens stats
```

При повторном импорте четыре исходные записи и четыре версии остаются прежними, меняется только журнал запусков

Для проверки объединения и поиска в этой базе

```bash
uv run joblens import-dedup-demo
uv run joblens dedup --dataset demo
uv run joblens decisions --dataset demo
uv run joblens search --dataset demo --city Košice --country SK --include-mismatches
```

## Реальные источники

```bash
uv run joblens import-live --source all --max-pages 1 --page-size 3
uv run joblens dedup --dataset live
uv run joblens search --dataset live --country SK --work-mode remote
mkdir -p exports
uv run joblens export-csv --dataset live --country SK --work-mode remote --output exports/live.csv
```

Загрузка зависит от доступности источников и сохраняет ограниченную выборку

Код завершения 2 указывает на частичный результат или ошибку аргументов, 1 - на полный отказ

Источники для атрибуции - [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) и [Jobicy](https://jobicy.com/jobs-rss-feed)

Коммерческое использование Arbeitnow требует отдельного согласования по опубликованным условиям API

## Профиль поиска и CSV

Параметры страны работы, страны проживания, права на работу и поездок в офис задаются отдельно и действуют только для текущей команды

```bash
uv run joblens search --dataset live --country SK --work-mode remote \
  --residence-country SK --work-authorization SK=unknown --office-visits unknown
```

Пример показывает условный профиль с неизвестным правом на работу. `--work-authorization` можно повторять для разных стран, а незаданные сведения остаются неизвестными. `--office-visits` принимает `unknown`, `none`, `occasional` или `regular`

`export-csv` принимает те же параметры профиля и обязательный `--output`

Существующий файл заменяется только с `--force`

В CSV входят результаты `match` и `unknown`, причины и ссылки всех исходных записей

Группы с `mismatch` или `requires_review` исключаются

## Документация

Техническая документация по ссылкам и объяснения CLI написаны на русском; переводы README не меняют язык приложения

- [Портфолио-кейс](docs/portfolio.md) - задачи, решения и пример результата
- [Сценарий демонстрации](docs/demo.md) - подготовка базы, команды и ожидаемые результаты
- [Договор о данных](docs/data-contract.md) - поля, правила и граничные случаи
- [Отчёт проверки](docs/verification.md) - выполненные проверки и ограничения

## Стек

Python 3.12+, PostgreSQL 17, psycopg 3, Pydantic 2 и pycountry

Для окружения и проверок используются uv, Docker Compose, pytest и Ruff

## Проверки

[GitHub Actions](.github/workflows/ci.yml) проверяет Python 3.12 и 3.13 с PostgreSQL 17: все тесты, Ruff, сборку и установку wheel; workflow запускается при push, pull_request и вручную

[Описание CI и состава репозитория](docs/ci.md) содержит локальные команды, правила включения файлов и статус проверки; [первый запуск на GitHub](https://github.com/jarryuser/JobLens/actions/runs/52387823981) прошёл на обеих версиях Python

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Для интеграционных тестов один раз создайте отдельную базу и задайте подключение

```bash
docker compose exec -T db createdb -U joblens joblens_test
export JOBLENS_TEST_DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens_test'
uv run pytest
```

Без `JOBLENS_TEST_DATABASE_URL` интеграционные тесты пропускаются

Локальный пароль Compose предназначен для разработки

Остановить PostgreSQL с сохранением данных - `docker compose down`

## Ограничения

- Интерфейс работает в терминале, автоматической отправки откликов нет
- Реальные адаптеры пока не предоставляют проверенных свидетельств позиции работодателя, поэтому межисточниковое объединение не гарантируется
- Неизвестные и противоречивые условия требуют уточнения; `unknown` остаётся видимым в поиске, а группы с `requires_review` исключаются из CSV
- Сетевая проверка охватывала небольшую выборку, актуальность и закрытие вакансий не синхронизируются
- Проверка спорных групп выполняется вручную, автоматического разделения нет
