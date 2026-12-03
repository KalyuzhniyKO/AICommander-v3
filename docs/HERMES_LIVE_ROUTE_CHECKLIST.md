# Приёмка фиксированного маршрута Hermes / Fixed-route acceptance

Для ограниченной проверки планирования из [бюджетного runbook](HERMES_BUDGET_ACCEPTANCE.md).
Это не проверка Codex-исполнителя, QA изменений, публикации PR или склада.

## До запуска на Zorin

1. **Источник SDK.** Запишите проверяемый Git SHA сборки AICommander, точный
   Python активной установки Hermes, каталог исходников и commit из
   `install-stamp.json`. Не берите старый путь/commit из предыдущего отчёта.
   Совпадение метаданных не доказывает совместимость SDK.
2. **Маршрут.** Используйте отдельный ограниченный ключ и ровно один допустимый
   маршрут для теста. В админ-панели подтвердите точный base URL, идентификатор
   запрашиваемой модели, выбранный upstream и точную upstream-модель. Проверьте,
   что ключ разрешает этот идентификатор. Health и список моделей не доказывают,
   что запрос разрешён или что upstream ответит. Псевдоним комбо сам по себе
   ничего не гарантирует: не используйте `auto`, скрытые резервы, замену
   провайдера на ошибке или переход на платную модель.
3. **Цена и квота.** Подтвердите нулевую дополнительную стоимость именно для
   аккаунта, выбранного upstream и всех применимых категорий оплаты; подписка
   сама по себе этого не подтверждает. Зафиксируйте пределы запросов, токенов,
   payload и времени. Для полного harness нужны подтверждённые квоты на 8
   предельных запросов, включая роли Analyst, Architect, Developer и Reviewer.
   Если не подтверждён хотя бы один факт, не объявляйте маршрут проверенным.
4. **Файл политики.** Только после этого оператор формирует актуальную
   политику по [схеме runtime](RUNTIME_SPENDING.md): точный endpoint, модель,
   роли и отпечаток отдельного локального ключа. Флаги
   `fixed_route_verified`, `billing_categories_verified` и
   `provider_caps_verified` фиксируют проверенные оператором факты, а не
   выполняют проверку автоматически. Не копируйте промышленные данные,
   секреты, значения ключей или тестовые фикстуры в политику/отчёт. Срок
   доказательств не более суток, включая время запроса.
5. **Локальный preflight.** На проверяемой сборке запустите
   `python -m backend.app.taskflow.live_acceptance --check-only --spend-policy АБСОЛЮТНЫЙ_ПУТЬ`.
   Передайте JSON конфигурации из защищённого источника через stdin, не через
   аргументы или логи. Не передавайте `--workspace` и не поднимайте лимит
   `--approved-micro-usd` выше 0. Ожидается exit 0, `bridge_calls: 0`,
   `planned_bridge_calls: 8`, `live_verified: false`. При exit 1 сохраняйте
   только очищенный код отказа; не переписывайте attestations ради пропуска.
6. **Решение.** Локальный успех не доказывает достижимость провайдера,
   реальную цену/квоту, отсутствие скрытого fallback в самом OmniRoute или
   поддерживаемость установленного SDK. При сетевом отказе с неизвестным
   исходом сохраняйте финансовые evidence и не повторяйте на другом маршруте
   или новой БД. Live-включение только после отдельного подтверждения точного
   маршрута и условий теста. Отдельный ключ отзывается оператором после теста.

### Сверка кодов

| Код | Что проверить |
| --- | --- |
| `route_not_allowed` | Точная модель, endpoint и все четыре роли совпадают с политикой. |
| `account_policy_mismatch` | Используется тот же ограниченный ключ, чей отпечаток зафиксирован в политике. |
| `provider_caps_unknown` | Не подтверждены фиксированный upstream, категории оплаты или лимиты. |
| `pricing_evidence_expiring` | Подтверждение истекает до окончания возможного запроса. |
| `operation_unknown` | Остановиться и сохранить evidence; фактический результат вызова неизвестен. |

Независимая офлайн-проверка (не требует установленного Hermes или Zorin):
`python -m pytest -q tests/test_live_route_guard.py`.
Она проверяет отказ до вызова при неверной идентичности маршрута и при
неподтверждённых фактах, отсутствие переключения на другой платный маршрут
политики при неопределённом результате и отказ следующей роли при отзыве
подтверждения. Она не моделирует скрытое поведение реального маршрутизатора.

## English operator summary

Pin the AICommander commit, installed Hermes source stamp and active interpreter.
Using a restricted key, verify one exact endpoint, requested model ID, upstream
provider/model, allowed roles, zero incremental cost, no fallback/retry to another
route, and quota for eight worst-case calls. An enabled combo, HTTP health and a
model catalogue do not establish those facts. The policy flags are operator
attestations, not independent upstream verification. Run the documented
`--check-only` with a zero spend ceiling and protected stdin, without a workspace:
expect exit 0, zero bridge calls and `live_verified: false`. If anything is
unverified, stop before inference. Preserve unknown-outcome evidence and do not
retry or switch providers. Neither this checklist nor its tests authorizes a
paid call or proves live billing, provider reachability, or code execution.
