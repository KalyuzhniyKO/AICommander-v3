# Установка AICommander на Fedora, Ubuntu и Zorin

Профиль рассчитан на Fedora Workstation 45, Ubuntu 24.04 LTS и Zorin OS 18.x.
Команды с `sudo` устанавливают только системные зависимости на целевой машине.
Остальные команды выполняются от своего Linux-пользователя, которому принадлежат
checkout, окружения и `systemd --user`.

## Выбрать Node и Python

**Fedora 45**

```bash
sudo dnf install git curl ca-certificates tar xz python3.14
```

**Ubuntu 24.04 / Zorin 18.x**

```bash
sudo apt update
sudo apt install git curl ca-certificates tar xz-utils python3 python3-venv
```

| Компонент | Fedora 45 | Ubuntu 24.04 / Zorin 18.x |
| --- | --- | --- |
| AICommander | Python 3.14, отдельная `.venv` | Python 3.12, отдельная `.venv` |
| OmniRoute и установка Codex через npm | Node.js 24 LTS с npm | Node.js 24 LTS с npm |
| Hermes Agent | Python 3.14, которым управляет установщик Hermes | Python 3.14, которым управляет установщик Hermes |

Для обоих семейств скачайте актуальный patch-релиз [Node.js 24 LTS](https://nodejs.org/en/download)
для Linux x64 или ARM64 и сверьте архив с официальными подписанными контрольными суммами.
Распакуйте его в принадлежащий пользователю каталог `$HOME/.local/opt` и создайте
ссылку `$HOME/.local/opt/node24` на каталог версии. В результате
`$HOME/.local/opt/node24/bin` должен содержать `node` и `npm`.
При обновлении сначала подготовьте новый каталог версии, затем переключите ссылку.
На Fedora также доступен [пакет Node 24](https://packages.fedoraproject.org/pkgs/nodejs24/nodejs24/).
При использовании другой установки Node укажите абсолютный путь к Node 24 в
`AICOMMANDER_NODE` и замените первый каталог в `PATH` unit-файла OmniRoute через
`systemctl --user edit omniroute`. В этом каталоге должны работать и `node`, и `npm`.

Из свежего checkout AICommander по пути `$HOME/.local/share/aicommander`:

```bash
bash scripts/linux-preflight.sh
# Дополнительно из текущей графической или консольной сессии Linux:
bash scripts/linux-preflight.sh --user-manager
```

Preflight читает `os-release`, проверяет Python с venv/ensurepip/SQLite и Node/npm.
Он предпочитает Python 3.14 на Fedora и 3.12 на Ubuntu/Zorin. Для уже установленного
Python из диапазона 3.11–3.14 задайте `AICOMMANDER_PYTHON`. Создайте окружение
тем же Python, который выбрал preflight. В Fedora 45 системный `python3`
указывает на 3.15, поэтому используйте версионированную команду:

```bash
# Fedora 45
"${AICOMMANDER_PYTHON:-python3.14}" -m venv .venv
# Ubuntu/Zorin: в строке выше используйте python3.12 вместо python3.14
.venv/bin/python -m pip install --upgrade 'pip>=26.2.1'
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip check
```

## Установить CLI без настройки маршрутов

Выберите точные версии из официальных релизов и зафиксируйте их в журнале установки.

**OmniRoute и Codex.** Укажите версию Codex в `CODEX_VERSION`. Пример OmniRoute
использует версию 3.8.55, для которой сверены Node engines и режим `serve`.

```bash
export PATH="$HOME/.local/opt/node24/bin:$HOME/.local/bin:$PATH"
npm install --global --prefix "$HOME/.local" omniroute@3.8.55
npm install --global --prefix "$HOME/.local" "@openai/codex@${CODEX_VERSION:?укажите версию}"
omniroute --version
codex --version
codex app-server --help
```

Для проверки протокола без создания треда сгенерируйте схему выбранной версии
командой `codex app-server generate-json-schema --out ./schemas` в пустом временном
каталоге. Клиент запускает App Server через `codex app-server --listen stdio://`.
Для проверки установки достаточно локальных команд выше. Подключение клиента
и реальное выполнение Codex отдельно не проверялись.
[OmniRoute setup](https://github.com/cheaper-inference/OmniRoute/blob/release/v3.8.55/docs/guides/SETUP_GUIDE.md) ·
[Codex CLI](https://github.com/openai/codex#quickstart) ·
[Codex App Server](https://developers.openai.com/codex/app-server)

**Hermes.** Сохраните скрипт из официальной инструкции в отдельный каталог,
просмотрите его и запустите без интерактивной настройки. Для воспроизводимости
используйте проверенный скрипт и полный SHA выбранного выпуска в `HERMES_REVISION`.

```bash
curl -fsSLo hermes-install.sh https://hermes-agent.nousresearch.com/install.sh
bash hermes-install.sh --commit "${HERMES_REVISION:?укажите SHA}" \
  --non-interactive --skip-browser --skip-computer-use
"$HOME/.local/bin/hermes" --version
```

Для будущей проверки SDK запишите абсолютные пути интерпретатора активной
установки и checkout, затем сверьте SHA checkout с записью установки. Для
`HERMES_PYTHON` нужен Python из окружения Hermes. AICommander запускает адаптер
как дочерний процесс, поэтому отдельный messaging gateway для этого профиля
не требуется. До отдельной приёмки оставьте `HERMES_ENABLED=false`.
[Официальная установка Hermes](https://hermes-agent.nousresearch.com/docs/getting-started/installation)

## Подготовить systemd --user

Из свежего checkout и текущего Linux-сеанса скопируйте примеры в каталог
пользовательских unit-файлов. При наличии одноимённых unit-файлов сначала
сверьте их и используйте drop-in для нужных путей.

```bash
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
install -d -m 700 "$config_home/systemd/user" "$config_home/aicommander"
cp -n docs/systemd-user/*.service "$config_home/systemd/user/"
```

В `$config_home/aicommander/panel.env` укажите локальные настройки панели
с правами файла `0600`. Для первого офлайн-запуска используйте следующие
значения и добавьте собственный пароль панели длиной не менее 32 символов.
Храните файл локально. В окружении офлайн-запуска оставьте ключи провайдеров
и путь к политике расходов пустыми.

```dotenv
HERMES_ENABLED=false
OMNIROUTE_ENABLED=false
OPENROUTER_API_KEY=
OMNIROUTE_API_KEY=
SPEND_POLICY_FILE=
```

Unit панели использует checkout под домашним каталогом, а рабочие данные
сервисов отделены от checkout через `StateDirectory`. Пути конфигурации и
состояния разворачивает сам systemd. При другом расположении checkout
переопределите `WorkingDirectory` и `ExecStart` в drop-in. В `ExecStart`
сначала сбросьте старую команду пустой строкой `ExecStart=`, затем задайте
новую команду с абсолютным путём к Python из venv.

```bash
systemd-analyze --user verify "$config_home/systemd/user/aicommander.service" \
  "$config_home/systemd/user/omniroute.service"
systemctl --user daemon-reload
systemctl --user start aicommander.service
systemctl --user is-active aicommander.service
```

Для отдельной проверки запуска OmniRoute используйте пустой новый
`StateDirectory` без подключённых провайдеров, настроек маршрутов и прежних
данных. Перед первым запуском настройте локальную защиту Dashboard согласно
документации OmniRoute. После этого `systemctl --user start omniroute.service`
запускает gateway на loopback. Dashboard можно открыть вручную в локальном
браузере. Проверка службы и слушателя через
`systemctl --user is-active omniroute.service` и `ss -ltn` не требует запроса
к модели. Автозапуск через `systemctl --user enable` имеет смысл после проверки
юнитов в сессии. Приёмка запуска после перезагрузки выполняется отдельно.

## Офлайн-проверка

```bash
.venv/bin/python -m pytest -q tests/test_linux_preflight.py \
  tests/test_hermes_taskflow.py tests/test_live_acceptance.py tests/test_omniroute_wiring.py
```

Фикстуры используют временные SQLite и синтетический транспорт. Офлайн-
пилот с передачей плана в QA доступен отдельно в черновике
[#74](https://github.com/KalyuzhniyKO/AICommander-v3/pull/74); проверки строгого
допуска к маршруту добавлены в [#75](https://github.com/KalyuzhniyKO/AICommander-v3/pull/75)
поверх #74. Этот runbook и дистрибутивный preflight опираются на `main`.

Маршрут `CODEX_LOCAL` присутствовал в прежней конфигурации. Его доступность,
привязка к upstream и отсутствие внутреннего платного fallback требуют
отдельной живой проверки. Для офлайн-приёмки оставьте его выключенным.
Контейнерные проверки покрывают дистрибутивные зависимости и синтетические
сценарии. Пользовательская сессия, реальные сервисы, оборудование и запуск
после перезагрузки требуют проверки на целевом хосте.
