# Vaelor Server

Сервер игрового мира Vaelor: aiohttp (HTTP API + WebSocket), SQLAlchemy/Alembic,
SQLite.

## Установка и запуск

```bash
uv sync --all-groups
uv run alembic upgrade head
uv run vaelor-server
```

Сервер слушает `0.0.0.0:8080`. Для локальной разработки по умолчанию
используется `database.db` (SQLite).

### Переменные окружения

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `VAELOR_DATABASE_URL` | `sqlite+aiosqlite:///database.db` | URL подключения SQLAlchemy |
| `VAELOR_SESSION_TTL_DAYS` | `30` | Срок жизни сессии (дней) |
| `VAELOR_DEV_SEED` | выключен | Включить создание dev-аккаунта (`1`/`true`) |
| `VAELOR_DEV_USERNAME` | `dev` | Имя dev-аккаунта |
| `VAELOR_DEV_PASSWORD` | генерируется | Пароль dev-аккаунта |
| `VAELOR_DEV_ACCESS_LEVEL` | `1` (player) | Уровень доступа dev-аккаунта (`1`, `2`, `3`) |
| `VAELOR_AOI_RADIUS` | `48.0` | Радиус зоны интереса (AOI) для сущностей и событий (метры) |
| `VAELOR_AUTOSAVE_INTERVAL_SECONDS` | `15` | Интервал периодического autosave позиций |
| `VAELOR_SAVE_RETRY_ATTEMPTS` | `3` | Число попыток сохранения позиции |
| `VAELOR_SQLITE_BUSY_TIMEOUT_MS` | `5000` | `busy_timeout` SQLite в миллисекундах |

## Аккаунты

### Production

На чистом старте сервер **не создаёт никаких аккаунтов** и не использует
пароли из исходников. Первого пользователя/администратора создайте вручную
после миграций:

```bash
# обычный игрок (пароль будет запрошен интерактивно)
uv run vaelor-server-admin create-account --username player1

# администратор/OBSERVER (уровень доступа 3)
uv run vaelor-server-admin create-account --username admin --admin
```

Пароль можно передать через `--password` или переменную окружения
`VAELOR_ACCOUNT_PASSWORD` (удобно для неинтерактивных деплоев):

```bash
VAELOR_ACCOUNT_PASSWORD='надёжный-пароль' \
  uv run vaelor-server-admin create-account --username admin --admin
```

Полезные команды:

```bash
uv run vaelor-server-admin list-accounts
uv run vaelor-server-admin set-password --username player1
uv run vaelor-server-admin revoke-sessions --username player1
uv run vaelor-server-admin delete-account --username player1
```

После входа в клиенте персонажа можно создать на экране выбора персонажа.

### Dev-режим

Создание тестового аккаунта включается только осознанно:

```bash
VAELOR_DEV_SEED=1 uv run vaelor-server
```

По умолчанию создаётся один аккаунт `dev` с уровнем `player` и случайным
паролем; пароль один раз печатается в stdout. OBSERVER по умолчанию не создаётся.
Свои учётные данные можно задать через `VAELOR_DEV_USERNAME`,
`VAELOR_DEV_PASSWORD` и `VAELOR_DEV_ACCESS_LEVEL` (например, `3` для OBSERVER).
Если аккаунт с таким именем уже существует, seed его не перезаписывает.

### Ротация и удаление старых дефолтных аккаунтов

В старых локальных БД могли остаться аккаунты из прежнего безусловного seed:
`fazzyt` (OBSERVER) и `test` с паролем `1234`. Проверьте свою БД и удалите или
смените им пароли:

```bash
uv run vaelor-server-admin list-accounts

# удалить
uv run vaelor-server-admin delete-account --username fazzyt
uv run vaelor-server-admin delete-account --username test

# либо сменить пароль (все сессии аккаунта будут отозваны)
uv run vaelor-server-admin set-password --username fazzyt
```

## Миграции

```bash
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "название"
```

## AOI, события и роли

- Зона интереса (AOI) ограничивает видимых игроков/NPC/объекты и адресные
  события радиусом `VAELOR_AOI_RADIUS` (по умолчанию 48 м) вокруг игрока.
- `interact_error` и `interact_success` доставляются только участнику;
  обычный чат — игрокам в AOI; системные сообщения `/spawn` — только автору
  команды с `role="system"`, `username="server"`.
- Роли: `player` (1), `moderator` (2), `observer` (3).
- NPC, созданные через `/spawn`, существуют в памяти до перезапуска сервера и
  в БД не сохраняются.

## Хранение позиций и SQLite

- Позиции игроков сохраняются периодически (`VAELOR_AUTOSAVE_INTERVAL_SECONDS`)
  и при штатном shutdown; ошибки записи повторяются
  (`VAELOR_SAVE_RETRY_ATTEMPTS`).
- При входе сохранённая позиция проверяется: конечные координаты, существующий
  чанк и допустимая высота относительно земли; иначе игрок спавнится заново.
- SQLite работает с `PRAGMA foreign_keys=ON`, `journal_mode=WAL` и
  `busy_timeout`; имена персонажей уникальны регистронезависимо (включая
  кириллицу) через нормализованный `name_key`.

## Аутентификация

- `POST /api/login` (`{"username": "...", "password": "..."}`) возвращает
  случайный токен сессии (`secrets.token_urlsafe(32)`), срок жизни по
  умолчанию 30 дней.
- В БД (`Sessions`) хранится только SHA-256 хеш токена; открытый токен
  показывается клиенту один раз при логине.
- Защищённые HTTP-запросы и WebSocket handshake передают заголовок
  `Authorization: Bearer <token>`. Числовой ID аккаунта токеном больше не
  является.
- `POST /api/logout` отзывает текущую сессию; тело `{"all": true}` (или
  `?all=1`) отзывает все сессии аккаунта. Отозванный/истёкший токен
  возвращает `401`.
- `/api/login` ограничен token bucket по IP и аккаунту; после нескольких
  неудачных попыток включается экспоненциальная задержка, при превышении
  лимита возвращается `429` с `Retry-After`. Неудачные попытки логируются
  без пароля.
- Пароли аккаунтов хранятся как PBKDF2-HMAC-SHA256 (600 000 итераций,
  версионированный формат) с солью. Вычисление хеша и проверка пароля
  выполняются в worker-потоке, старые хеши перехешируются при успешном входе.

## Валидация входящих сообщений

- Входящий JSON в HTTP API и WebSocket парсится строго: `NaN`, `Infinity`,
  `-Infinity`, переполняющие числа вроде `1e999` и не-объекты отклоняются.
- WS- и HTTP-сообщения проверяются Pydantic-схемами (`extra="forbid"`,
  `allow_inf_nan=False`, строгие типы, диапазоны `mx`/`mz`, лимиты длины
  строк).
- Ошибка валидации в WS не разрывает соединение: сервер отправляет
  `{"type":"message_error", ...}` и продолжает обработку. Тело HTTP-запроса
  ограничено 64 KiB, сообщение WS — 16 KiB, частота WS-сообщений — 120 в
  секунду на сессию.
- `/spawn` принимает только конечные координаты в допустимых пределах.
- Исходящие WS-сообщения отправляются per-session очередью с коалесценцией
  snapshot/delta и таймаутом `1s`; медленный клиент отключается, не блокируя
  тик-луп и остальных. Настроены heartbeat (`15s`), receive-timeout (`30s`) и
  лимит `world.events` (`500`).

## Тесты и линтер

```bash
uv run --no-sync pytest
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
```
