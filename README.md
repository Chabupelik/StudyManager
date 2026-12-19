# StudyManager

**English** | [Русский](README.ru.md)

A platform for managing academic group schedules, attendance, and duty rosters via Telegram Mini App and VK Mini App, with real-time WebSocket synchronization and a bidirectional chat bridge bot between Telegram and VKontakte.

Authentication relies on cryptographic platform verification (`Telegram initData` or `VK Mini Apps` launch parameters) with no user passwords or separate login form.

---

## Architecture

The project consists of three services: **Backend** (Python / FastAPI + PostgreSQL + Redis), **Mini App Frontend** (Vue 3 + TypeScript), and **Bot Worker** (`tgbot/` built on Aiogram 3 + VK LongPoll).

```text
┌────────────────────────────────────────────────────────────────────────┐
│                       Mini App Frontend (SPA)                          │
│       Vue 3 + TypeScript  │  Telegram WebApp / VK Bridge  │  Pinia     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ HTTPS / WSS (/api/*, /ws)
┌───────────────────────────────────▼────────────────────────────────────┐
│                       Backend (FastAPI, VPS)                           │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │ REST API (/api/*) & WebSocket (/ws) — Pydantic v2, group RBAC    │  │
│  ├──────────────────────────────────────────────────────────────────┤  │
│  │ Services & Repositories — business logic, audit, SQLAlchemy Async│  │
│  └────────────────┬─────────────────────────────────┬───────────────┘  │
└───────────────────┼─────────────────────────────────┼──────────────────┘
                    │                                 │
┌───────────────────▼─────────────┐   ┌───────────────▼──────────────────┐
│          PostgreSQL 16          │   │             Redis 7              │
│ Groups, lessons, attendance,    │   │ Permissions, schedule & stats    │
│ duties, audit log, chat bridge  │   │ cache, distributed locks         │
└─────────────────────────────────┘   └──────────────────────────────────┘
                    ▲
                    │ HTTP /internal/* (X-Internal-Secret)
┌───────────────────┴────────────────────────────────────────────────────┐
│                       Bot Worker (tgbot/bot.py)                        │
│    Aiogram 3 + VK LongPoll  │  Excel reports   │  TG <-> VK Bridge     │
│    Routers -> Services -> BackendApiRepository / VkApiRepository       │
└────────────────────────────────────────────────────────────────────────┘
```

### Key Architectural Details
* **Backend Layers (`app/`):** Thin FastAPI routers and dependencies (`app/api/v1/`, `app/api/dependencies.py`), services handling authorization and transactions (`app/services/`), async repositories (`app/repositories/`), SQLAlchemy 2.0 models (`app/models/`), Pydantic v2 schemas (`app/schemas/`), external integrations (`app/integrations/`), and a WebSocket connection manager (`app/websocket/`).
* **Real-Time Updates (`/ws`):** After connecting, clients send their auth payload (`initData` or VK launch query string) as the first WebSocket message and receive live events for attendance (`update_attendance`, `update_day`), daily overrides (`override`), duty rosters (`update_duties`), audit log entries (`new_log`), and online admin status (`admin_status`).
* **Redis Caching:** User permissions and group roles are cached for ~30 minutes under a distributed lock (`redis.lock`) and invalidated on membership or group updates; base schedules are cached for 1 hour, and attendance statistics for 2–3 minutes with invalidation on changes.

---

## Core Features

### Groups, Roles, and Members
* **Multi-Group Access:** A user can belong to multiple groups with independent roles (`curator`, `headman`, `deputy`, `student`) stored in `group_members`. Superadmin privileges are granted via `users.is_superadmin` and the `DEVELOPER_ID` setting.
* **Roster Management:** Superadmins create and edit groups; `curator`, `headman`, or superadmins add and edit members manually by `tg_user_id` and/or `vk_user_id` (no invite codes). Each member can be marked exempt from duties (`is_duty_exempt`) or attendance tracking (`is_attendance_exempt`).

### Schedule and Daily Overrides
* **Base Schedule:** Configured per day of the week (`0` — Mon … `6` — Sun) via the schedule builder or API. Each lesson defines a number, start/end times, teacher, classroom, optional validity dates (`valid_from`, `valid_until`), and `is_homeroom` (60-minute homeroom class instead of 90 minutes, attendance marking disabled) / `is_hidden` (hidden lessons included when computing pair numbers) flags.
* **Daily Overrides (`overrides`):** For a specific date and slot, admins can rename a lesson, change its teacher, set or override its classroom (`new_classroom`), change its start time (`new_time`, automatically migrating existing attendance records and rejecting slot conflicts with HTTP `409`), add a custom one-off lesson, cancel/restore a base lesson (deleting its attendance marks on cancel), or completely delete a manually added lesson (`DELETE /api/override`).

### Attendance and Analytics
* **Attendance Marking:** Supports three statuses — `0` (present), `1` (unexcused absence `Н`), and `2` (excused absence `У`) — plus a free-text reason with quick UI presets («Больничный», «Заявление», «Объяснительная», «Врач», «Военкомат», «Автошкола»). Admins can mark a single lesson or the entire active day at once (`/api/attendance/day`).
* **Statistics:** Computes missed and total academic hours (`1` lesson = `2` hours) per month, semester (Sep–Dec and Jan–Aug), and lifetime starting from `valid_from`. Student cards display full absence history and per-subject breakdowns.
* **Excel Export:** From the stats tab, admins can open a Telegram bot deep link to generate a monthly attendance report (`.xlsx`) via `openpyxl`.

### Duties
* **Fair Queue & Status:** Lists eligible group students (excluding `is_duty_exempt` and `is_attendance_exempt`), sorted so students who have never been on duty or served earliest appear first, with an `is_absent_now` indicator based on the current or most recently completed lesson.
* **Assignment & Undo:** Admins pick duty students for a date; the backend saves the assignment, posts notifications to the group chats (Telegram and VK), and attaches an inline undo button in Telegram (`web_undo`, `web_undos` table) that reverts the dates and pushes a WebSocket update.

### Telegram & VK Bot (`tgbot/`)
The bot is structured into clean layers (`routers` with one-line handlers and `ResponseMiddleware` over `BotReply`, `services`, `repositories`, `filters`, `middlewares`, `schemas`, `utils`) and communicates exclusively with the backend's internal HTTP API (`/internal/*` with `X-Internal-Secret`) without direct SQL queries. When `VK_TOKEN` is set, `VK LongPoll` runs alongside Aiogram for groups with both `tg_chat_id` and `vk_peer_id` configured (group context and name maps sync with the backend every 15 seconds).

* **TG ↔ VK Bridge:** Forwards messages in both directions (text, replies, forwards, photos and media groups, documents, voice messages, videos, stickers), persists ID mappings in `message_bridge`, and syncs edited message text.
* **Bot Commands (for `headman`, `deputy`, `curator`, and `is_superadmin`):**
  * `/start report_<year>_<month>_<group_id>` — generate and send a monthly `.xlsx` attendance report;
  * `/vk_names` — inspect `vk_user_id` bindings across group members via VK API;
  * `/clear_media` — strip media attachments from forwarded VK messages in Telegram starting from the replied-to message;
  * `/help` — quick reference for admin commands.

### Security and Access Control
* **Cryptographic Auth:**
  * **Telegram Mini App:** `X-Telegram-Init-Data` is verified with `HMAC-SHA256` using the `WebAppData` + `BOT_TOKEN` key and an `auth_date` age limit (up to 7 days).
  * **VK Mini App:** `X-VK-Sign` is verified with `HMAC-SHA256` over sorted `vk_*` parameters using `VK_PROTECTED_KEY`.
  * **WebSocket & Browser Guard:** WebSocket connections authenticate using the same payload; opening the frontend in a regular browser outside Telegram/VK shows an access-restricted screen.
* **Roles & Audit Log:** Significant mutations (attendance updates, schedule overrides, duty assignments, WebSocket connections) are written to `action_logs` (7-day retention) and broadcast to the admin panel. Actions by `DEVELOPER_ID` are excluded from logs and online presence (`admins_online`); only the developer can purge audit entries or use the in-app role switcher and debug console.
* **Internal & Probe Endpoints:** `/internal/*` endpoints require `X-Internal-Secret` (when `INTERNAL_SECRET` is configured) and internal-network origin checks (`require_internal_network`); `/health` and `/ready` are also restricted to internal/loopback networks and keep successful `200` responses out of standard access logs.
* **CORS:** Configured via `CORS_ORIGINS` (defaults to `[]`, leaving `CORSMiddleware` disabled for same-origin production behind Nginx; set e.g. `CORS_ORIGINS=["http://localhost:3000"]` for cross-origin local development).

---

## Technology Stack

| Component | Technologies |
|---|---|
| **Backend** | Python 3.12, FastAPI, Uvicorn, Pydantic v2, `pydantic-settings`, SQLAlchemy 2.0 (Async), `asyncpg`, `httpx`, `zoneinfo` (`Europe/Moscow`) |
| **Database & Cache** | PostgreSQL 16, Redis 7, Alembic |
| **Mini App Frontend** | Vue 3, TypeScript (`vue-tsc`), Vite, Pinia, Tailwind CSS, `lucide-vue-next`, `@vkontakte/vk-bridge` (Pinia + `<KeepAlive>` navigation, no Vue Router) |
| **Bot Worker** | Python 3.12, Aiogram 3, `aiohttp`, `openpyxl`, `python-dotenv`, VK API (LongPoll) |
| **Infrastructure & QA** | Docker, Docker Compose, GitHub Actions, Nginx, `ruff`, `mypy`, `pytest` |

---

## Repository Structure

```text
.
├── app/                      # FastAPI backend: api/v1, core, db, integrations, models, repositories, schemas, services, websocket
├── frontend/                 # Vue 3 + TypeScript client for Telegram and VK Mini Apps
├── migrations/               # Alembic migrations (0001_initial_tables .. 0008_add_new_classroom_to_overrides)
├── tests/                    # Backend unit and API tests
├── tgbot/                    # Telegram/VK bot worker (core, filters, middlewares, repositories, routers, schemas, services, tests, utils)
├── .github/workflows/        # CI/CD: bot & backend QA, frontend Vite build, SSH deploy, Telegram notification
├── docker-compose.yml        # Services: db (Postgres 16), redis (Redis 7), backend (127.0.0.1:51234 -> 8000), bot
├── Dockerfile                # Backend container image based on python:3.12-slim
├── requirements.txt          # Backend runtime dependencies
├── requirements-dev.txt      # QA/dev dependencies (pytest, ruff, mypy, pre-commit, etc.)
├── pyproject.toml            # Ruff and Pytest configuration
├── mypy.ini                  # Mypy configuration
├── alembic.ini               # Alembic configuration
├── README.md                 # English documentation (primary)
├── README.ru.md              # Russian documentation
└── .env.example              # Environment variables template
```

---

## Build & Run

### 1. Environment Variables

Clone the repository and create `.env`:

```bash
git clone https://github.com/Chabupelik/StudyManager.git
cd StudyManager
cp .env.example .env
```

Main `.env` variables:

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

# Optional (for VK Mini App and TG <-> VK chat bridge)
VK_GROUP_ID=123456789
VK_CHAT_PEER_ID=2000000001
VK_TOKEN=vk1.a.your_vk_token
VK_PROTECTED_KEY=your_vk_protected_key

INTERNAL_SECRET=
CORS_ORIGINS=[]
SHOW_DOCS=False
```

Note: legacy keys in [`.env.example`](.env.example) such as `ADMIN_IDS`, `CURATOR_ID`, `API_KEYS`, `AI_LOGS_PASSWORD_HASH`, and `LOGS_SECRET_KEY` are kept from older versions and are unused by the current application logic.

### 2. Running with Docker Compose (VPS)

```bash
docker compose up -d --build
docker compose exec -T backend alembic upgrade head
```

Build the frontend bundle:

```bash
cd frontend
npm ci
npm run build
```

The `backend` container binds to `127.0.0.1:51234` (internal probes at `/health` and `/ready`), while `db` and `redis` ports are not exposed publicly. In production, place Nginx with TLS in front of it to serve `frontend/dist` and proxy `/api` and `/ws` to `127.0.0.1:51234`.

### 3. Local Development & Checks

Because `docker-compose.yml` does not publish `db` or `redis` ports to the host, run local PostgreSQL 16 and Redis 7 (or expose `5432` and `6379` via `docker-compose.override.yml`) and set `POSTGRES_HOST=localhost` and `REDIS_HOST=localhost` in `.env`.

```bash
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pre-commit install --hook-type pre-commit --hook-type commit-msg
```

Running services locally:

```bash
# Backend (port 51234 matches frontend/vite.config.ts proxy)
alembic upgrade head
uvicorn app.main:app --reload --port 51234

# Bot Worker (optional; set BACKEND_URL=http://127.0.0.1:51234)
pip install -r tgbot/requirements.txt
python -m tgbot.bot

# Frontend dev server (:3000 with /api and /ws proxied to :51234)
cd frontend && npm ci && npm run dev
```

Code quality checks (matching CI in `.github/workflows/deploy.yml`):

```bash
ruff check .
ruff format --check .
mypy app tgbot --ignore-missing-imports
python -m pytest -v tests tgbot/tests
cd frontend && npx vue-tsc --noEmit && npm run build
```

### 4. CI/CD (`.github/workflows/deploy.yml`)

Triggered on push to `main` or manually (`workflow_dispatch`):
1. **`test-bot`** — runs `ruff check tgbot`, `ruff format --check tgbot`, `mypy tgbot --ignore-missing-imports`, and `pytest -v tgbot/tests`.
2. **`test-backend`** — runs `ruff check app tests migrations`, `ruff format --check app tests migrations`, `mypy app --ignore-missing-imports`, and `pytest -v tests`.
3. **`build-frontend`** — runs `npm ci`, `npx vue-tsc --noEmit`, and `npm run build` in `frontend/`, uploading `frontend/dist` as an artifact.
4. **`deploy`** — connects over SSH (`SERVER_IP`, `SERVER_USER`, `SSH_PRIVATE_KEY`, `SERVER_PORT` variable defaulting to `22`), resets `~/StudyManager` to `origin/main`, runs `docker compose up -d --build`, `alembic upgrade head`, `docker image prune -f`, and uploads the built `frontend/dist` via SCP.
5. **`notify`** — sends a pipeline status summary and execution duration to Telegram (`BOT_TOKEN`, `TG_NOTIFY_CHAT_ID`).

---

## License

This project is licensed under the **[MIT](LICENSE)** License.
