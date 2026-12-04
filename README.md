# Twitch Aggregator

![Twitch Aggregator](docs/preview.svg)

**Локальная платформа мониторинга и форензики накрутки зрителей на Twitch**

Система пассивного сбора публичных данных Twitch (GraphQL, IRC-чат, внешние архивы логов) с многоагентным анализом на предмет искусственного завышения viewers (view-botting). Не использует платные API и приватные эндпоинты.

---

## 1. Общие сведения

| Параметр | Значение |
|---|---|
| Ядро бэкенда | Python 3.10–3.12 · FastAPI · uvicorn |
| Хранилище | SQLite (WAL) · SQLAlchemy 2.0 async |
| Фронтенд | React 18 · Vite 6 · Recharts |
| Реальное время | WebSocket (нативный FastAPI) |
| Локальный ИИ | Ollama (qwen2.5:7b и совместимые) |
| Лицензия | MIT |

## 2. Возможности

- **Мониторинг каналов** — статусы, зрители, сессии, снапшоты онлайна, история стримов.
- **Архивация чата** — все сообщения, эмоции, команды `!cmd`, баны/таймауты, подписки, рейды.
- **Детекция накрутки** — пять независимых категорий улик с взвешенным вердиктом (`Organic → Confirmed Botting`).
- **Многоагентный анализ** — 8 агентов: базлайны, хронобиология, каденс печати, кластеризация ферм (union-find), лексические шаблоны, диалоговый граф, реалтайм-дозорный, LLM-досье.
- **Смежность аудиторий** — матрица пересечений зрителей между каналами, одновременное присутствие, мигранты.
- **Внешние архивы** — импорт истории через BestLogs (16+ инстансов), история ников аккаунтов.
- **Реальное время** — живой чат, лента активности, флаги дозорного через WebSocket.
- **Публикация** — rate-limiting, health-probes, Prometheus/Grafana, автоматические бэкапы, CI/CD.

## 3. Архитектура

```
┌──────────────┐   HTTPS    ┌───────────────────────────────────────────┐
│  Пользователь │ ─────────► │ Caddy / Nginx (TLS, gzip)                 │
└──────────────┘            └───────────────────┬───────────────────────┘
                                                ▼
        ┌───────────────────────────────────────────────────────────────┐
        │ FastAPI  :8080                                                │
        │  ├─ REST API + SPA (React build)                              │
        │  ├─ WebSocket hub  ◄── agent_flag / chat_message / presence   │
        │  ├─ Rate limiting · healthz/readyz · Prometheus /metrics      │
        │  └─ Lifespan                                                  │
        │       ├─ ParserService      опрос GraphQL → сессии/снапшоты    │
        │       ├─ ChatParser         IRC WS ×N каналов (PRIVMSG/NAMES)  │
        │       ├─ MaintenanceService обогащение профилей + backfill     │
        │       └─ Sentinel           детекторы на скользящем окне       │
        └──────────────┬──────────────────────┬─────────────────────────┘
                       ▼                      ▼
             ┌──────────────────┐   ┌────────────────────────────────┐
             │ SQLite (WAL)     │   │ Внешние источники               │
             │ 13 таблиц        │   │ Twitch GQL · IRC · BestLogs    │
             └──────────────────┘   │ Ollama (локальная LLM)          │
                                     └────────────────────────────────┘
```

## 4. Схема базы данных

```mermaid
erDiagram
    STREAMERS ||--o{ STREAM_SESSIONS : "стримы"
    STREAMERS ||--o{ CHAT_MESSAGES : "чат"
    STREAMERS ||--o{ CHAT_EVENTS : "события"
    STREAMERS ||--o{ USER_ACTIVITIES : "активность"
    STREAMERS ||--o{ ONLINE_SNAPSHOTS : "онлайн"
    STREAMERS ||--o{ CHAT_PRESENCES : "присутствие"
    STREAMERS ||--o{ CHURN_EVENTS : "churn"
    STREAM_SESSIONS ||--o{ ONLINE_SNAPSHOTS : ""
    STREAM_SESSIONS ||--o{ CHAT_MESSAGES : ""
    STREAM_SESSIONS ||--o{ CHAT_PRESENCES : ""
    CHAT_MESSAGES ||--o{ EMOTE_USAGES : "эмоции"
    CHAT_USERS ||--o{ USER_ACTIVITIES : "по каналам"

    STREAMERS {
        int id PK
        string twitch_id UK
        string login UK
        bool is_live
        int poll_interval
    }
    CHAT_MESSAGES {
        int id PK
        int streamer_id FK
        string user_id
        text text
        datetime timestamp
    }
    CHAT_USERS {
        int id PK
        string twitch_user_id UK
        datetime account_created_at
        int bot_score
    }
    USER_ACTIVITIES {
        int user_id
        int streamer_id
        int message_count
        int bot_score
    }
    CHAT_PRESENCES {
        string login
        int samples
        datetime last_seen
    }
    ONLINE_SNAPSHOTS {
        int streamer_id FK
        datetime timestamp
        int viewers
    }
    CHURN_EVENTS {
        int joins
        int parts
        int snapshot_size
    }
    CHAT_EVENTS {
        string event_type
        text reason
    }
```

Полная схема — `backend/app/models.py`; пустая БД со всеми таблицами поставляется в `deploy/seed/twitch_aggregator_empty.db`, при первом запуске создаётся автоматически.

## 5. Методика детекции накрутки

Вердикт формируется при сходимости независимых категорий:

| Категория | Примеры улик | Агенты |
|---|---|---|
| 1. Динамика зрителей | ступеньки роста, плато ±2% ≥45 мин, «мёртвый чат» | Часовой, investigator |
| 2. Поведение чата | chatter-ratio ниже базлайна ×0.4, нулевые диалоги | Диалогограф, Базлайн |
| 3. Форензика аккаунтов | >30% аккаунтов младше 90 дней, голые профили | Хронобиолог, enrichment |
| 4. Сетевой анализ | фермы (union-find по 2+ сигналам), одновременное присутствие | Кластеризатор ферм |
| 5. Лексические шаблоны | общие n-граммы у разных аккаунтов, TTR < 0.15 | Лексиколог |

Шкала: `2 категории = Suspicious · 3 = Likely · ≥4 = Confirmed`. Все пороги сравниваются с контрольной группой каналов того же размера.

## 6. Быстрый старт

Требования: **Python 3.10–3.12**, Node.js 20+, опционально [Ollama](https://ollama.com).

```bat
:: Бэкенд
cd backend
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python run.py            :: http://localhost:8080

:: Фронтенд (режим разработки)
cd frontend
npm install
npm run dev                           :: http://localhost:5173
```

Production (один процесс раздаёт собранный фронтенд):

```bat
cd frontend && npm ci && npm run build
deploy\start-public.ps1               :: сборка + запуск на 0.0.0.0:8080
```

Конфигурация — только переменные окружения: см. [`.env.example`](.env.example).

## 7. Тесты

```bash
backend\venv\Scripts\python -m pytest tests -v     # юнит-тесты парсеров и агентов
frontend: npm run build                            # проверка сборки
tests\e2e\audit.py                                 # визуальный E2E-аудит (Playwright)
```

## 8. Развёртывание и эксплуатация

| Документ | Содержание |
|---|---|
| [`DEPLOY.md`](DEPLOY.md) | Cloudflare Tunnel, VPS + Docker Compose, Caddy TLS |
| [`RUNBOOK.md`](RUNBOOK.md) | Действия дежурного при инцидентах, восстановление БД из бэкапа |
| [`SLO.md`](SLO.md) | SLI/SLO, бюджеты ошибок, дорожная карта до 99.9% |
| `docker-compose.yml` | app + Prometheus + Grafana + hourly backups |

## 9. Структура репозитория

```
├── backend/
│   ├── app/
│   │   ├── main.py              REST API, WebSocket, статика
│   │   ├── agents/              многоагентный анализ (A1–A5, B1–B2, LLM)
│   │   ├── chat_parser.py       IRC: сообщения, NAMES-присутствие, churn
│   │   ├── parser_service.py    планировщик опросов, сессии, снапшоты
│   │   ├── maintenance.py       фоновое обогащение профилей и бэкфилл
│   │   ├── bot_detector.py      скоринг аккаунтов (5 категорий эвристик)
│   │   ├── zonian_client.py     BestLogs: внешняя история, ник-история
│   │   └── ws_hub.py            широковещательный WebSocket-hub
│   ├── data/                    живая БД и логи (в git не входит)
│   └── requirements.txt
├── frontend/                    React SPA
├── deploy/                      Caddyfile, nginx.conf, Prometheus, бэкап, seed-БД
├── deploy/k8s/                  манифесты Kubernetes (HPA, PDB, NetworkPolicy)
├── tests/                       pytest-юниты + Playwright E2E-аудит
├── DEPLOY.md · RUNBOOK.md · SLO.md · Dockerfile · docker-compose.yml
└── .github/workflows/deploy.yml CI/CD: тесты → образ → rolling-деплой
```

## 10. Ограничения и этика

- Только **публичные** источники: GraphQL web-client-id, анонимный IRC, открытые архивы логов. Никаких приватных API и токенов доступа к чужим данным.
- Юзерлист чата Twitch отдаёт только авторизованным подключениям; для трекинга молчаливых зрителей предусмотрен опциональный собственный аккаунт (см. `.env.example`).
- Собранные данные остаются локально. Проект предназначен для аналитики и доказательной проверки фактов; ответственность за использование выводов лежит на пользователе.

## 11. Лицензия

[MIT](LICENSE)
