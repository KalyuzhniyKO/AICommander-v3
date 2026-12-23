# AICommander 3.0 — виртуальная команда ИИ-разработчиков

[Автоплан и ревью Hermes](docs/HERMES_OWNER_CONTROLS.md) · [Nemotron Free](docs/NEMOTRON_FREE.md)


## Проверенное обновление — 4 ноября 2026

PR #62 подключает [runtime-контроль расходов](docs/RUNTIME_SPENDING.md) к текущим inference-путям: default deny, scoped резервы и разрешения владельца. PR #63 добавляет ручную передачу экспертизы в ChatGPT. Объединённый PR #64 включает [управление планированием Hermes](docs/HERMES_OWNER_CONTROLS.md) при подтверждённых capabilities и настроенном бюджете. Согласование плана сохраняет `code_executed=false` и `qa_verified=false`. На head PR #64 `0d36b3359488d901c22d5377222a620cb041cbba` успешны все 11 CI jobs; это не live-приёмка Zorin/провайдеров. Далее: итоговая live-приёмка Hermes, Codex/исполнитель → QA → независимый ревьюер кода → draft PR, затем пилот на отдельной тестовой копии склада.

[**English version / Английская версия**](README.en.md)

**Статус:** foundation и несколько проверяемых компонентов готовы, но автоматический сквозной цикл Hermes → исполнитель кода → QA → Reviewer → GitHub PR **ещё не соединён**. Hermes taskflow v2 создаёт реальные артефакты *планирования*, а локальный executor/QA выполняет тесты лишь в отдельном доверенном тестовом workflow. Версия 2 сохранена в [v2-legacy](https://github.com/KalyuzhniyKO/AICommander-v3/tree/v2-legacy).

## Текущий статус — 4 ноября 2026

- `main` — AICommander-v3; задачи #11–#13 закрыты после live-проверок OmniRoute/Hermes. [Hermes v2](docs/HERMES_TASKFLOW.md) передаёт настоящие артефакты планирования, но итоговая приёмка #14 ограничена квотами и остаётся открытой.
- [PR #52](https://github.com/KalyuzhniyKO/AICommander-v3/pull/52): offline worktree → настоящие pytest/Django checks → проверяемый локальный пакет для будущего независимого ревью; без Codex CLI, подключения taskflow или создания PR.
- [PR #54](https://github.com/KalyuzhniyKO/AICommander-v3/pull/54): кнопки сгруппированы, этапы показаны на «светофоре» с фактическими состояниями и диагностикой, исправлен переключатель RU/EN. Завершённый этап Hermes Reviewer означает **ревью плана**, не проверку кода.
- [PR #55](https://github.com/KalyuzhniyKO/AICommander-v3/pull/55): Python 3.11–3.14 в Linux/Windows CI и Python 3.14 на macOS ARM64 с Chromium.
- [PR #56](https://github.com/KalyuzhniyKO/AICommander-v3/pull/56): отдельный опциональный read-only просмотр сохранённых QA-пакетов и Git diff в панели. Проверка целостности пакета **не** подтверждает автора, актуальность исходников или готовность к merge.
- Бюджет #18, read-only GitHub CI #17, backup #22 и security #20 реализованы как отдельные части; сквозная интеграция, OS sandbox, независимый Reviewer, публикация draft PR и пилот #21 не завершены. Актуальные границы: [реализация](docs/IMPLEMENTATION.md), [дорожная карта](docs/ROADMAP.md).

## Что мы создаём

Ты ставишь задачу **с MacBook** и принимаешь результат. На домашнем **Zorin OS** уже установлены Hermes и OmniRouter. AICommander управляет прозрачным процессом разработки, **не дублируя** их собственные функции.

**Цепочка работы:** владелец → директор (Hermes) → аналитик → архитектор (если нужен) → программист (Codex для сложных работ) → автоматические тесты/QA → независимый ревьюер → GitHub Pull Request → твоё подтверждение.

Цель — настоящие изменения в Git-ветке и проверенные тесты, а не пять текстовых советов от разных моделей.

## Что уже перенесено из v2

- локальный FastAPI и минимальный веб-интерфейс;
- задачи, история раундов, результаты ролей в SQLite;
- базовые подсказки ролям и первоначальное распределение по ключевым словам;
- клиент совместимого с OpenRouter API, проверка моделей и резервные модели;
- базовые тесты без реальных API-ключей.

**Пока отсутствует в едином runtime-процессе:** запуск Codex CLI и исполнителя из Hermes/taskflow, автоматический QA и независимый Reviewer, OS sandbox, создание draft PR ; live-приёмка контроля расходов остаётся отдельным этапом. Отдельные библиотеки worktree, реальных pytest/Django checks и чтения QA-пакетов уже реализованы, но не делают mock- или Hermes-процесс готовым к merge. Проверки foundation подтверждены в [отчёте этапа 00](docs/IMPLEMENTATION.md), панели — в [отчёте #19](docs/QA_PANEL.md); это не проверка интеграции с Zorin.

**Не переносим из v2:** архивные мосты для macOS, Director/Judge/Final Auditor migration pack, старые планы, пустые обёртки ролей, ненужную интеграцию с отдельным OpenAI API Premium Review. ChatGPT в браузере используется **вручную** для сложных экспертных задач.

## Принципы работы

1. Используем уже настроенные Hermes и OmniRouter, не пишем их аналоги.
2. Бесплатные или дешёвые модели — обычные этапы; сложная реализация — Codex; ChatGPT Web — ручная экспертиза.
3. QA доказывает результат реальными тестами, а ревьюер проверяет Git diff.
4. Production, реальные базы склада и секреты агентам недоступны.
5. Каждая задача Codex — отдельная feature-ветка и PR; **независимые задачи можно выполнять параллельно**. Merge и деплой — только с одобрения владельца.

**Разработка через Dot:** [роли, порядок работы и критерии приёмки](docs/ADR-002-DOT-WORKFLOW.md).

## Документация

| Документ | Русский | English |
|---|---|---|
| Техническое задание | [PRODUCT_SPEC](docs/PRODUCT_SPEC.md) | [Product spec](docs/PRODUCT_SPEC.en.md) |
| Реализовано и не реализовано | [IMPLEMENTATION](docs/IMPLEMENTATION.md) | [Implementation](docs/IMPLEMENTATION.en.md) |
| Очерёдность работы Codex | [ROADMAP](docs/ROADMAP.md) | [Roadmap](docs/ROADMAP.en.md) |
| Выбор модели и уровня | [MODEL_SELECTION](docs/MODEL_SELECTION.md) | [Model selection](docs/MODEL_SELECTION.en.md) |
| Использование Open Source | [OPEN_SOURCE_REVIEW](docs/OPEN_SOURCE_REVIEW.md) | [Open-source review](docs/OPEN_SOURCE_REVIEW.en.md) |
| Решение по оркестрации (принято после live QA) | [ADR-001](docs/ADR-001-ORCHESTRATION.md) | [ADR-001 (RU)](docs/ADR-001-ORCHESTRATION.md) |
| Инструкции Codex | [AGENTS.md](AGENTS.md) | [Codex instructions](AGENTS.en.md) |
| Английские версии GitHub Issues | Основные описания — в Issues | [Issues EN](docs/ISSUES_EN.md) |
| Шаблоны GitHub и порядок работы | [WORKFLOW](docs/GITHUB_WORKFLOW.md) | [Workflow](docs/GITHUB_WORKFLOW.en.md) |
| Адаптер OmniRoute: opt-in и live smoke | [RU](docs/OMNIROUTE_ADAPTER.md) | [EN](docs/OMNIROUTE_ADAPTER.en.md) |
| SQLite backup/restore (подготовка #22) | [RU](docs/SQLITE_BACKUPS.md) | [EN](docs/SQLITE_BACKUPS.en.md) |
| Лимиты и бюджет (offline-подготовка #18) | [RU](docs/BUDGETS.md) | [EN](docs/BUDGETS.en.md) |
| Панель: история Hermes (подготовка #19) | [RU](docs/HERMES_PANEL.md) | [EN](docs/HERMES_PANEL.en.md) |
| Hermes Director: реальное планирование | [RU](docs/HERMES_TASKFLOW.md) | [EN](docs/HERMES_TASKFLOW.en.md) |
| Журнал операций taskflow (offline-часть #14) | [RU](docs/OPERATIONS.md) | [EN](docs/OPERATIONS.en.md) |
| Локальный цикл executor → QA → пакет ревью | [RU](docs/LOCAL_RUN.md) | [EN](docs/LOCAL_RUN.en.md) |
| Просмотр пакетов QA и Git diff | [RU](docs/LOCAL_REVIEW_PANEL.md) | [EN](docs/LOCAL_REVIEW_PANEL.en.md) |
| Работа с панелью MacBook | [RU](docs/MACBOOK_PANEL.md) | [EN summary](README.en.md) |

## Локальный запуск базовой версии

Для Fedora Workstation 45, Ubuntu 24.04 и Zorin 18.x см. [установку, preflight и systemd --user](docs/LINUX_INSTALL.md).

Python **3.11–3.15**. Версия Python 3.14 проверяется в CI на Linux/Windows и на macOS ARM64 (включая Chromium). Для MacBook Air M4 с установленным Python 3.14 используйте `python3 -m venv .venv` — установка 3.13 отдельно не требуется. Команды для Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade "pip>=26.2.1"
python -m pip install -r requirements-dev.txt
cp .env.example .env
cp config/models.example.json config/models.json
# Укажите PANEL_PASSWORD (минимум 32 символа) в .env.
python -m compileall backend
python -m pytest -q
python -m backend.app.main
```

Windows PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade "pip>=26.2.1"
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
Copy-Item config/models.example.json config/models.json
.\.venv\Scripts\python.exe -m compileall backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m backend.app.main
```

Тесты используют временные БД и конфигурации, не читают локальный `.env` и блокируют реальные HTTP-вызовы моделей. GitHub Actions выполняет compileall и pytest на Python 3.11–3.15 в Linux и Windows; на macOS ARM64 с Python 3.14 дополнительно проверяются Chromium UI и offline backend. Совместимость проверяется с последним patch-релизом 3.14 в GitHub runner, а не каждой минорной или patch-версией локальной системы. `MAX_MODEL_RETRIES` задаёт общее число попыток для каждой модели, включая первую; после их исчерпания используется следующая модель. Проверки не требуют API-ключа.

Все API требуют HTTP Basic; изменяющие запросы также требуют `X-AICommander-Request: 1`. После авторизации: `GET /health`, `POST /tasks` с JSON `{"description":"Проверить документацию"}`, `GET /tasks/1`, `GET /models/status`. `POST /models/check` и создание раунда вызывают модели, если ключ настроен; примеры ID нужно заменить перед такими запросами.

Открыть: `http://127.0.0.1:8000`. В конфигурации моделей указаны **заглушки**, их нужно заменить действительными ID. Панель требует браузерную авторизацию и серверный PANEL_PASSWORD. Для MacBook используйте только [SSH tunnel](docs/MACBOOK_PANEL.md); публичное размещение и прямой доступ из LAN не поддерживаются.

## Где находится v3

Основная ветка AICommander-v3 — `main`; v2 сохранена в `v2-legacy`. PR #30 объединяет интерфейс с уже реализованными offline taskflow и отдельной библиотекой executor, не вызывая внешний executor из mock-процесса.

## Панель владельца (#30, #54, #56)

Защищённая панель подключена к `/taskflow/*`: процессы, этапы, типизированные артефакты, timeline, approve/reject/cancel и возобновление. V1 — Mock Director без вызовов моделей и исполнения кода. После PR #64 Hermes поддерживает создание плана, Architect, start/resume/pause, явный шаг модели под runtime-бюджетом и согласование сохранённого плана. Действия зависят от capabilities; при недоступной конфигурации сохраняются просмотр и отмена. PR #54 добавил светофор реальных состояний и диагностику, а PR #56 — отдельный, по умолчанию выключенный просмотр локальных QA-пакетов; он не привязан к выбранному процессу и не даёт разрешения на merge. Legacy-раунды доступны отдельно через прежний API и показываются как история. [Запуск](docs/MACBOOK_PANEL.md), [проверки](docs/QA_PANEL.md).

## Аудит репозитория

[Аудит после PR #30 и #37](docs/AUDIT_2026-10-15.md) фиксирует состояние кода, CI и ограниченные подтверждения Zorin. Последующее [live QA #13](docs/qa-issue-13-live.json) подтвердило inventory и ограниченные Hermes → OmniRoute маршруты; это не сквозная команда разработки.


## Offline-подготовка бюджета #18

[Библиотека допуска запросов](docs/BUDGETS.md) проверяет разрешённые роли/модели,
лимиты запросов/токенов/времени и объявленный денежный резерв в отдельной SQLite.
Неизвестная цена и платный маршрут без разрешения блокируются; unknown удерживает
резерв и блокирует дальнейшие разрешения account. [Синтетический пример](docs/contracts/budget-offline.example.json)
воспроизводится командой `python -m backend.app.budgets.demo` без сети.
После PR #62 [runtime-контроль расходов](docs/RUNTIME_SPENDING.md) подключён к текущим inference-путям: default deny, scoped резервы и явные разрешения. Live-приёмка тарифов, usage и caps ещё требуется; полная #18 не закрыта.


## Offline-подготовка backup/restore #22

[Явный SQLite snapshot-инструмент](docs/SQLITE_BACKUPS.md) создаёт проверяемый
архив, включает WAL и восстанавливает данные только в новый файл. Сохраняются
артефакты v1/v2, операции и бюджетные резервы; неизвестные исходы не повторяются.
Снимки приватные, не зашифрованы и не должны попадать в Git. Полная установка
и эксплуатационная приёмка Zorin этим компонентом не завершены.


## Offline QA (#16)

[QA runner](docs/QA_RUNNER.md) запускает настоящий pytest и Django checks в
одноразовом доверенном worktree, сохраняет exit codes, отредактированные логи и
реальный Git diff. Ошибки и изменение кода блокируют QA; независимое review и
решение владельца остаются обязательными. В taskflow не подключён, OS sandbox
не заменяет; полная #16 остаётся открытой.


[Проверка прикладной защиты #20](docs/SECURITY_BOUNDARY.md) закрывает утечки в JSON keys,
новых текстах SQLite и legacy context, усиливает Host/duplicate headers и
защитные заголовки отказов. Исторические данные не переписываются; OS/network
isolation и полная #20 остаются открытыми.


[Аудит зависимостей](docs/DEPENDENCY_AUDIT.md): локальный установщик обновлён,
CI отдельно проверяет установленные Python-пакеты и сохраняет отчёт. Это не
аудит Zorin, всех платформ или полной поставки браузера.


[Read-only GitHub PR/CI (#17)](docs/GITHUB_STATUS.md) получает статус для
точного commit, обнаруживает неполные/устаревшие проверки и не даёт разрешения
на merge. Публикация draft PR и подключение к taskflow ещё не реализованы.


## Общий локальный прогон (#15/#16)

[Executor → QA → запрос ревью](docs/LOCAL_RUN.md) соединены в явную локальную
цепочку: одобренные текстовые edits в отдельном worktree, literal staging,
настоящие pytest/Django checks и единый пакет требований/diff/QA с hashes.
Одной командой можно запустить новый синтетический passing/failing demo.
Codex CLI/модели не вызываются, независимое review и решение владельца обязательны;
readiness False. В HTTP/UI/taskflow не подключено, полные #15/#16 не закрыты.

[Просмотр пакетов QA в панели](docs/LOCAL_REVIEW_PANEL.md): отдельный read-only раздел для сохранённых локальных отчётов и diff с проверкой целостности. Это не проверка актуальности исходников или независимое ревью.
