# CI и состав репозитория

## Автоматические проверки

[Workflow](../.github/workflows/ci.yml) запускается при push, pull_request и вручную через workflow_dispatch

На Ubuntu выполняются две независимые задачи для Python 3.12 и 3.13; каждая получает отдельный сервис PostgreSQL 17 с тестовой базой joblens_test и healthcheck

| Этап | Команда |
|---|---|
| Зависимости из lock-файла | uv sync --locked --dev |
| Статический анализ | uv run --no-sync ruff check . |
| Форматирование | uv run --no-sync ruff format --check . |
| Все тесты с PostgreSQL | uv run --no-sync pytest |
| Исходный архив и wheel | uv build |
| Установка wheel | Изолированный запуск joblens --help и чтение SQL-миграций из установленного пакета |

JOBLENS_TEST_DATABASE_URL задан на уровне задачи, поэтому интеграционные тесты получают подключение к PostgreSQL; без этой переменной локально они пропускаются

CI использует порт 5432, локальный compose.yaml использует 55432; подключение CI относится только к временному сервису данной задачи

Workflow имеет permissions contents: read и ограничение времени 20 минут; публикации пакетов или развёртывания в нём нет

Actions закреплены полными SHA; настройка соответствует [документации uv](https://docs.astral.sh/uv/guides/integration/github/) и использует официальные checkout, setup-python и setup-uv

## Локальная проверка

Нужны запущенная PostgreSQL из compose.yaml и отдельная база joblens_test; команду createdb выполняют один раз при отсутствии этой базы

```bash
uv sync --locked --dev
docker compose up -d --wait
docker compose exec -T db createdb -U joblens joblens_test
export JOBLENS_TEST_DATABASE_URL='postgresql://joblens:joblens_local@localhost:55432/joblens_test'

uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv build
```

Тесты создают и удаляют собственные временные схемы; демонстрационные и рабочие базы для них не нужны

## Что входит в репозиторий

- src/joblens, SQL-миграции и tests
- scripts/demo.sh и scripts/verify_demo.py
- README.md, docs и вымышленный пример docs/examples/demo-summary.json
- pyproject.toml и uv.lock для воспроизводимых зависимостей
- compose.yaml и .env.example с локальными демонстрационными настройками
- .github/workflows/ci.yml и .gitignore

## Что остаётся локально

.gitignore исключает exports/, dist/, .venv/, кэши, файлы байткода, .DS_Store и .env с вариантами .env.*; исключение для .env.example сохраняет образец конфигурации в репозитории

В exports/ находятся реальные выгрузки и локальные отчёты, в Docker volume находится PostgreSQL; они не нужны для запуска проекта из исходников и не входят в проверенный состав файлов

Пароли в compose.yaml, .env.example и CI относятся к локальному окружению разработки или временному тестовому сервису; настройки настоящих подключений сохраняют в игнорируемом .env

## Статус проверки

28 декабря 2026 года локально прошли по 578 тестов на Python 3.12.13 и 3.13.9 с PostgreSQL 17, без пропусков; Ruff, сборка и изолированный запуск wheel прошли

Workflow проверен actionlint 1.7.12; исходный архив и wheel просмотрены на наличие локальных данных и обязательных файлов, SQL-миграции входят в wheel, вымышленный пример входит в исходный архив

Состав файлов сначала проверен с действующим .gitignore через временное Git-окружение; теперь проект инициализирован локально на ветке main

Первый [запуск GitHub Actions](https://github.com/jarryuser/JobLens/actions/runs/52387823981) для коммита 5934c7a завершился успешно 28 декабря 2026 года на Ubuntu 26.04 с PostgreSQL 17

| Версия Python | Тесты | Ruff | Сборка и установленный wheel |
|---|---|---|---|
| 3.12.16 | 578 passed, без пропусков | Успешно | Успешно |
| 3.13.18 | 578 passed, без пропусков | Успешно | Успешно |

## Первый push

На GitHub нужен пустой репозиторий без автоматически добавленных README, .gitignore или LICENSE; локальный проект уже содержит подготовленные файлы

После выбора адреса проверьте состояние локальной ветки и удалённого репозитория

```bash
git status --short --branch
git remote -v
git ls-remote --refs '<URL-репозитория>'
```

Последняя команда должна завершиться успешно и не вывести ссылок на ветки или теги; ошибка доступа не означает, что репозиторий пуст

Если origin ещё не задан, подключите проверенный адрес

```bash
git remote add origin '<URL-репозитория>'
```

Когда принято решение отправить первый коммит, выполните

```bash
git push --set-upstream origin main
git status --short --branch
```

Обычный push отправляет коммит и связывает main с origin/main; после него проверьте две задачи Python в разделе Actions на GitHub
