# StudyManager

[English](README.md) | **Русский**

Платформа для учёта расписания, посещаемости и дежурств учебных групп через Telegram Mini App и VK Mini App с синхронизацией по WebSocket и ботом-мостом между чатами Telegram и ВКонтакте.

Вход в приложение работает по криптографической проверке данных платформы (`Telegram initData` или параметры запуска `VK Mini Apps`) без пользовательских паролей и отдельной формы логина.

---

## Архитектура

Проект состоит из трёх частей: **Backend** (Python / FastAPI + PostgreSQL + Redis), **Mini App Frontend** (Vue 3 + TypeScript) и **Bot Worker** (`tgbot/` на Aiogram 3 + VK LongPoll).

```text
┌────────────────────────────────────────────────────────────────────────┐
│                       Mini App Frontend (SPA)                          │
│       Vue 3 + TypeScript  │  Telegram WebApp / VK Bridge  │  Pinia     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ HTTPS / WSS (/api/*, /ws)
┌───────────────────────────────────▼────────────────────────────────────┐
│                       Backend (FastAPI, VPS)                           │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │ REST API (/api/*) и WebSocket (/ws) — Pydantic v2, RBAC по группе│  │
│  ├──────────────────────────────────────────────────────────────────┤  │
│  │ Services & Repositories — бизнес-логика, аудит, SQLAlchemy Async │  │
│  └────────────────┬─────────────────────────────────┬───────────────┘  │
└───────────────────┼─────────────────────────────────┼──────────────────┘
                    │                                 │
┌───────────────────▼─────────────┐   ┌───────────────▼──────────────────┐
│          PostgreSQL 16          │   │             Redis 7              │
│ Группы, пары, посещаемость,     │   │ Кэш прав, расписания и стат.,    │
│ дежурства, журнал, мост чатов   │   │ распределённые блокировки        │
└─────────────────────────────────┘   └──────────────────────────────────┘
                    ▲
                    │ HTTP /internal/* (X-Internal-Secret)
┌───────────────────┴────────────────────────────────────────────────────┐
│                       Bot Worker (tgbot/bot.py)                        │
│    Aiogram 3 + VK LongPoll  │  Excel-ведомости  │  Мост TG <-> VK      │
│    Routers -> Services -> BackendApiRepository / VkApiRepository       │
└────────────────────────────────────────────────────────────────────────┘
```

### Ключевые архитектурные детали
* **Слои бэкенда (`app/`):** тонкие FastAPI-роутеры и зависимости (`app/api/v1/`, `app/api/dependencies.py`), сервисы с проверкой доступа и транзакциями (`app/services/`), асинхронные репозитории (`app/repositories/`), модели SQLAlchemy 2.0 (`app/models/`), схемы Pydantic v2 (`app/schemas/`), интеграции (`app/integrations/`) и менеджер WebSocket (`app/websocket/`).
* **Real-time обновления (`/ws`):** после подключения клиент передаёт строку авторизации (`initData` или query-строку VK) первым сообщением и получает события обновления посещаемости (`update_attendance`, `update_day`), замен (`override`), дежурств (`update_duties`), новых записей журнала (`new_log`) и статуса администраторов (`admin_status`).
* **Кэширование в Redis:** права и роли пользователя кэшируются на ~30 минут с распределённой блокировкой (`redis.lock`) и сбрасываются при изменении состава или удалении группы; базовое расписание кэшируется на 1 час, статистика — на 2–3 минуты с инвалидацией при изменениях.

---

## Основной функционал

### Группы, роли и участники
* **Мультигрупповой доступ:** пользователь может состоять в нескольких группах с независимыми ролями (`curator`, `headman`, `deputy`, `student`), которые хранятся в `group_members`. Права суперадмина задаются флагом `users.is_superadmin` и переменной `DEVELOPER_ID`.
* **Управление составом:** группы создаются и редактируются суперадмином; участников добавляют и редактируют вручную `curator`, `headman` или суперадмин по `tg_user_id` и/или `vk_user_id` (без инвайт-кодов). Для участника можно выставить освобождение от дежурств (`is_duty_exempt`) и от учёта посещаемости (`is_attendance_exempt`).

### Расписание и оперативные изменения
* **Базовое расписание:** задаётся по дням недели (`0` — Пн … `6` — Вс) через конструктор расписания или API. У каждой пары есть номер, время начала/окончания, преподаватель, аудитория, необязательный период действия (`valid_from`, `valid_until`) и флаги `is_homeroom` (классный час длительностью 60 минут вместо 90, отметки посещаемости запрещены) и `is_hidden` (скрытые пары, учитываемые при пересчёте нумерации остальных пар).
* **Замены и правки на день (`overrides`):** для конкретной даты и времени можно переименовать пару, заменить преподавателя, указать или изменить кабинет (`new_classroom`), перенести время начала (`new_time`, с автоматическим переносом отметок посещаемости и проверкой конфликтов слота `409`), добавить дополнительную пару, отменить/восстановить базовое занятие (при отмене отметки посещаемости за слот удаляются) или полностью удалить вручную добавленную пару (`DELETE /api/override`).

### Посещаемость и статистика
* **Отметка посещаемости:** поддерживаются три статуса — `0` (присутствует), `1` (неуважительный пропуск `Н`) и `2` (уважительный пропуск `У`), а также текстовая причина (в UI есть быстрые шаблоны: «Больничный», «Заявление», «Объяснительная», «Врач», «Военкомат», «Автошкола»). Можно отметить студента как на одну пару, так и на весь учебный день сразу (`/api/attendance/day`).
* **Аналитика:** подсчёт пропущенных и общих академических часов (`1` пара = `2` часа) за месяц, семестр (сентябрь–декабрь и январь–август) и за весь период с даты `valid_from`. В карточке студента доступны история пропусков и разбивка по предметам.
* **Экспорт в Excel:** из вкладки статистики администраторы могут перейти по deep-link в Telegram-бота для формирования месячной ведомости (`.xlsx`) через `openpyxl`.

### Дежурства
* **Очередь и отметки:** список студентов группы формируется без освобождённых (`is_duty_exempt`, `is_attendance_exempt`), сортируется так, чтобы в начале были те, кто ещё не дежурил или дежурил раньше остальных, и показывает флаг `is_absent_now` (отсутствие на текущей или последней прошедшей паре).
* **Назначение и отмена:** администратор вручную выбирает дежурных на дату; бэкенд сохраняет назначение, отправляет уведомление в чат группы (Telegram и VK) и прикрепляет в Telegram inline-кнопку отмены (`web_undo`, таблица `web_undos`), которая откатывает даты и обновляет веб-клиенты по WebSocket.

### Telegram и VK-бот (`tgbot/`)
Бот организован по слоям (`routers` с однострочными хендлерами и `ResponseMiddleware` поверх `BotReply`, `services`, `repositories`, `filters`, `middlewares`, `schemas`, `utils`) и работает исключительно через внутренний HTTP API бэкенда (`/internal/*` с заголовком `X-Internal-Secret`) без прямых SQL-запросов. При заданном `VK_TOKEN` параллельно запускается `VK LongPoll` для групп с заполненными `tg_chat_id` и `vk_peer_id` (контекст групп и имён синхронизируется с бэкендом каждые 15 секунд).

* **Мост TG ↔ VK:** пересылает сообщения в обе стороны (текст, ответы, пересланные сообщения, фото и альбомы, документы, голосовые сообщения, видео, стикеры), сохраняет связку ID в таблице `message_bridge` и переносит редактирование текста.
* **Команды (доступны `headman`, `deputy`, `curator` и `is_superadmin`):**
  * `/start report_<year>_<month>_<group_id>` — генерация и отправка `.xlsx`-ведомости посещаемости за месяц;
  * `/vk_names` — проверка привязки `vk_user_id` пользователей через VK API;
  * `/clear_media` — замена пересланных из ВК медиасообщений в Telegram (начиная с указанного в reply) на текст без вложений;
  * `/help` — справка по командам администратора.

### Безопасность и авторизация
* **Криптографическая проверка подписи:**
  * **Telegram Mini App:** заголовок `X-Telegram-Init-Data` проверяется через `HMAC-SHA256` с ключом `WebAppData` + `BOT_TOKEN`, также проверяется возраст `auth_date` (до 7 дней).
  * **VK Mini App:** заголовок `X-VK-Sign` проверяется через `HMAC-SHA256` по отсортированным параметрам `vk_*` с ключом `VK_PROTECTED_KEY`.
  * **WebSocket и браузерная заглушка:** при подключении к `/ws` клиент передаёт те же данные авторизации первым сообщением. При открытии фронтенда в обычном браузере без контекста Telegram/VK показывается экран закрытого доступа.
* **Роли и аудит:** значимые операции (изменение отметок, замен, дежурств, подключения к WS) пишутся в `action_logs` (хранятся 7 дней) и транслируются в админ-панель. Действия `DEVELOPER_ID` не логируются и скрыты в списке онлайна (`admins_online`); только разработчик может удалять записи журнала и пользоваться встроенным меню переключения ролей / консолью логов в UI.
* **Внутренние и probe-эндпоинты:** маршруты `/internal/*` защищены заголовком `X-Internal-Secret` (если задана переменная `INTERNAL_SECRET`) и проверкой локальной/приватной сети (`require_internal_network`); `/health` и `/ready` также доступны только из внутренней/loopback сети и не засоряют логи при ответах `200`.
* **CORS:** задаётся через переменную `CORS_ORIGINS` (по умолчанию `[]` — `CORSMiddleware` отключён в продакшене на одном домене за Nginx; для кросс-доменной локальной разработки можно указать, например, `CORS_ORIGINS=["http://localhost:3000"]`).

---

## Стек технологий

| Компонент | Технологии |
|---|---|
| **Backend** | Python 3.12, FastAPI, Uvicorn, Pydantic v2, `pydantic-settings`, SQLAlchemy 2.0 (Async), `asyncpg`, `httpx`, `zoneinfo` (`Europe/Moscow`) |
| **БД и кэш** | PostgreSQL 16, Redis 7, Alembic |
| **Mini App Frontend** | Vue 3, TypeScript (`vue-tsc`), Vite, Pinia, Tailwind CSS, `lucide-vue-next`, `@vkontakte/vk-bridge` (навигация через Pinia store и `<KeepAlive>`, без Vue Router) |
| **Bot Worker** | Python 3.12, Aiogram 3, `aiohttp`, `openpyxl`, `python-dotenv`, VK API (LongPoll) |
| **Инфраструктура и QA** | Docker, Docker Compose, GitHub Actions, Nginx, `ruff`, `mypy`, `pytest` |

---

## Структура репозитория

```text
.
├── app/                      # FastAPI бэкенд: api/v1, core, db, integrations, models, repositories, schemas, services, websocket
├── frontend/                 # Vue 3 + TypeScript клиент для Telegram и VK Mini Apps
├── migrations/               # Миграции Alembic (0001_initial_tables .. 0008_add_new_classroom_to_overrides)
├── tests/                    # Модульные и API-тесты бэкенда
├── tgbot/                    # Telegram/VK бот-воркер (core, filters, middlewares, repositories, routers, schemas, services, tests, utils)
├── .github/workflows/        # CI/CD: проверки бота и бэкенда, сборка frontend, SSH-деплой, уведомление в TG
├── docker-compose.yml        # Сервисы: db (PostgreSQL 16), redis (Redis 7), backend (127.0.0.1:51234 -> 8000), bot
├── Dockerfile                # Образ бэкенда на python:3.12-slim
├── requirements.txt          # Runtime-зависимости backend
├── requirements-dev.txt      # Dev-зависимости (pytest, ruff, mypy, pre-commit и др.)
├── pyproject.toml            # Конфигурация ruff и pytest
├── mypy.ini                  # Конфигурация mypy
├── alembic.ini               # Настройки Alembic
├── README.md                 # Документация на английском (основная)
├── README.ru.md              # Документация на русском
└── .env.example              # Шаблон переменных окружения
```

---

## Сборка и запуск

### 1. Переменные окружения

Клонируйте репозиторий и создайте `.env`:

```bash
git clone https://github.com/Chabupelik/StudyManager.git
cd StudyManager
cp .env.example .env
```

Основные переменные в `.env`:

```env
POSTGRES_USER=studymanager
POSTGRES_PASSWORD=strong_password_here
POSTGRES_DB=studymanager_db
POSTGRES_HOST=db
POSTGRES_PORT=5432

REDIS_HOST=redis
REDIS_PORT=6379
REDIS_DB=0

BOT_TOKEN=1234567890:AAGrAa4b2f2OiT-example
GROUP_ID=-1001234567890
DEVELOPER_ID=123456789

# Опционально (для VK Mini App и моста TG <-> VK)
VK_GROUP_ID=123456789
VK_CHAT_PEER_ID=2000000001
VK_TOKEN=vk1.a.your_vk_token
VK_PROTECTED_KEY=your_vk_protected_key

INTERNAL_SECRET=
CORS_ORIGINS=[]
SHOW_DOCS=False
```

Примечание: поля `ADMIN_IDS`, `CURATOR_ID`, `API_KEYS`, `AI_LOGS_PASSWORD_HASH` и `LOGS_SECRET_KEY` в [`.env.example`](.env.example) остались от прежних версий и текущей логикой не используются.

### 2. Запуск через Docker Compose (VPS)

```bash
docker compose up -d --build
docker compose exec -T backend alembic upgrade head
```

Сборка фронтенда:

```bash
cd frontend
npm ci
npm run build
```

Контейнер `backend` слушает `127.0.0.1:51234` (внутренние проверки: `/health` и `/ready`), а порты `db` и `redis` наружу не пробрасываются. В продакшене перед бэкендом рекомендуется поставить Nginx с TLS, раздающий статику из `frontend/dist` и проксирующий `/api` и `/ws` на `127.0.0.1:51234`.

### 3. Локальная разработка и проверки

В `docker-compose.yml` порты `db` и `redis` на хост не проброшены, поэтому для запуска вне Docker используйте локально запущенные PostgreSQL 16 и Redis 7 (либо пробросьте порты `5432` и `6379` через `docker-compose.override.yml`), указав в `.env` `POSTGRES_HOST=localhost` и `REDIS_HOST=localhost`.

```bash
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pre-commit install --hook-type pre-commit --hook-type commit-msg
```

Локальный запуск сервисов:

```bash
# Backend (порт 51234 совпадает с прокси в frontend/vite.config.ts)
alembic upgrade head
uvicorn app.main:app --reload --port 51234

# Bot Worker (опционально; при запуске на хосте задайте BACKEND_URL=http://127.0.0.1:51234)
pip install -r tgbot/requirements.txt
python -m tgbot.bot

# Frontend (dev-сервер на :3000 с прокси /api и /ws на :51234)
cd frontend && npm ci && npm run dev
```

Команды проверки качества кода (идентичны CI в `.github/workflows/deploy.yml`):

```bash
ruff check .
ruff format --check .
mypy app tgbot --ignore-missing-imports
python -m pytest -v tests tgbot/tests
cd frontend && npx vue-tsc --noEmit && npm run build
```

### 4. CI/CD (`.github/workflows/deploy.yml`)

Запускается при пуше в `main` или вручную (`workflow_dispatch`):
1. **`test-bot`** — проверяет `ruff check tgbot`, `ruff format --check tgbot`, `mypy tgbot --ignore-missing-imports`, `pytest -v tgbot/tests`.
2. **`test-backend`** — проверяет `ruff check app tests migrations`, `ruff format --check app tests migrations`, `mypy app --ignore-missing-imports`, `pytest -v tests`.
3. **`build-frontend`** — выполняет `npm ci`, `npx vue-tsc --noEmit` и `npm run build` в `frontend/`, загружает `frontend/dist` как артефакт.
4. **`deploy`** — подключается по SSH (`SERVER_IP`, `SERVER_USER`, `SSH_PRIVATE_KEY`, переменная `SERVER_PORT` по умолчанию `22`), сбрасывает `~/StudyManager` на `origin/main`, выполняет `docker compose up -d --build`, `alembic upgrade head`, `docker image prune -f` и загружает собранный `frontend/dist` по SCP.
5. **`notify`** — отправляет сводку статусов и длительность пайплайна в Telegram (`BOT_TOKEN`, `TG_NOTIFY_CHAT_ID`).

---

## Лицензия

Проект распространяется под лицензией **[MIT](LICENSE)**.
