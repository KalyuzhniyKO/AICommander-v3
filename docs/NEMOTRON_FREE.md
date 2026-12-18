# Nemotron Free на Fedora

[English](NEMOTRON_FREE.en.md) · [Контроль расходов](RUNTIME_SPENDING.md)

Это дополнительный профиль для уже настроенной отдельной установки. В обычной
установке квоты остаются накопительными. Слияние PR не обновляет пользовательские
службы. Профиль работает только с текстовыми задачами планирования.

## Как расходуется квота

В 00:00 UTC панель перестаёт учитывать завершённые бесплатные запросы предыдущих
суток в лимите запросов и токенов. День определяется по времени завершения.
Запрос, начатый до полуночи и ещё не завершённый, продолжает занимать место.
Накопительные счётчики, денежные суммы, операции, блокировки и история остаются
в SQLite. Перенос часов назад не разрешает новые операции.

В панели показан локальный остаток. У шлюза общий журнал для CLI и панели,
а у OpenRouter могут быть другие клиенты. Действует самое строгое ограничение.
Проверяются 50 запросов за сутки UTC, 20 за скользящую минуту и положительный
остаток в `free_model_daily_requests`. При изменении тарифа или лимита профиль
закрывается до проверки оператором. При HTTP 429 сохраняется пауза не менее
минуты с учётом Retry-After. Повтор не запускается автоматически.
[Лимиты OpenRouter](https://openrouter.ai/docs/api/reference/limits).

Таймер раз в пять минут проверяет метаданные без вызова модели. Политика
действует до 24 часов и заменяется атомарно, когда осталось менее 12 часов
или продлено истёкшее окно. Окна global/project/task продлеваются только после
истечения, через штатный журнал с суммой 0 и allow_paid=false. На границе окна
возможна пауза до следующей проверки. При активной операции младше 120 секунд
обновление откладывается. При отказе проверки политика переносится в
`nemotron-policy.blocked`. Сам ключ таймер не продлевает.

Перед записью таймер ещё раз проверяет активные операции внутри транзакции. Фильтр отводит на очередь, проверку метаданных и ответ провайдера в сумме до 60 секунд. При истечении срока после начала отправки резерв сохраняется.

## Перед включением

1. Используйте отдельную установку из [инструкции Linux](LINUX_INSTALL.md)
   в `~/.local/share/aicommander` с собственной .venv и тестовой БД
   `~/.local/state/aicommander/app.db`. Сохраните резервную копию и старые
   unit-файлы. Не подключайте производственные данные. Не запускайте два
   экземпляра фильтра или таймера.
2. Настройте отдельный OpenRouter-ключ с нулевым лимитом, учётом BYOK и
   конечным сроком действия. Разрешите только NVIDIA и
   `nvidia/nemotron-3.5-super-vl:free`. На каждом POST проверяются цена,
   доступность, параметры, квота и срок ключа. Запрос фиксирует NVIDIA,
   запрещает fallback и задаёт нулевые максимальные цены. Предельный ответ
   составляет 768 токенов, для строгой схемы ревью — 2048.
3. У выделенной службы `omniroute-nemotron.service` на 127.0.0.1:24352 отключите
   auto, резервные маршруты и повторы. Ограничьте локальный ключ точным ID
   `openrouter/nvidia/nemotron-3.5-super-vl:free`. В конфигурации self-hosted
   оставьте один элемент providers с id openrouter, kind openai, baseUrl
   `http://127.0.0.1:24353/v1`, точным ID NVIDIA без префикса openrouter/
   и отдельным локальным apiKey для фильтра. Проверьте фактическую привязку
   службы и ключа вручную. Ответ health этого не доказывает.
4. Подготовьте приватные каталоги 0700 и файлы 0600 вне Git.
   `~/.config/hermes-nemotron/` содержит openrouter.key, hermes.key (локальный
   ключ панели), providers.json, журнал events.jsonl и флаг enabled.
   Пустой журнал создавайте только при первой установке. В
   `~/.hermes/profiles/nemotron/` используйте config.yaml в формате JSON,
   custom, адрес шлюза с /v1, пустые fallback_providers у модели и delegation,
   и .env с HERMES_NEMOTRON_KEY. В `~/.config/aicommander/panel.env` задайте
   параметры из [settings](../backend/app/nemotron/renew.py), путь к SDK,
   закреплённый commit и интерпретатор. SPEND_POLICY_FILE должен указывать на
   абсолютный путь к `~/.config/aicommander/nemotron-policy.json`.
5. После независимой проверки маршрута закрепите локальный шаблон один раз.
   При наличии шаблона не перезаписывайте его. При смене ключа повторите аудит.

```bash
cd ~/.local/share/aicommander
umask 077
.venv/bin/python -B - <<'PY'
import json
from backend.app.nemotron.profile import C, D, template, private
with (C/'nemotron-free-template.json').open('x') as f:
    json.dump(template(private(D/'hermes.key')), f)
PY
```

## Установка и откат

Сверьте [шаблоны](systemd-user/nemotron) с текущей установкой. Команды ниже
для первого включения. При обновлении сначала сравните старые файлы и убедитесь,
что выбранные службы действительно запускают новую версию.

```bash
u="$HOME/.config/systemd/user"
mkdir -p "$u/aicommander.service.d"
cp -n docs/systemd-user/nemotron/*.service docs/systemd-user/nemotron/*.timer "$u/"
cp -n docs/systemd-user/nemotron/nemotron.conf "$u/aicommander.service.d/"
systemctl --user daemon-reload
systemctl --user enable --now hermes-nemotron-guard.service
systemctl --user start aicommander-free-renew.service
systemctl --user enable --now aicommander-free-renew.timer
systemctl --user restart aicommander.service
systemctl --user list-timers aicommander-free-renew.timer
journalctl --user -u aicommander-free-renew.service -n 10
```

Для остановки сначала уберите флаг enabled, затем остановите таймер и фильтр.
Восстановите прежние настройки и перезапустите панель. Не очищайте events.jsonl,
unresolved или БД. При неопределённом результате сначала сверьте провайдера и
журнал. Новый день не снимает unknown или перерасход.

Офлайн-тесты с подменными ответами и временной БД запускаются командой
`python -m pytest -q tests/test_nemotron_free.py`. Они не проверяют живой аккаунт.
