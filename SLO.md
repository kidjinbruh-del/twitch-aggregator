# 📊 SLO / SLA / SLI — Twitch Aggregator

## Уровни зрелости (честно)

| Конфигурация | Доступность (месяц) | Простой | Комментарий |
|---|---|---|---|
| **Сейчас: 1 VPS + compose** | **99.5%** SLO | ~3.6 ч | Один узел — аптайм ограничен физикой |
| 2 VPS + Postgres + K8s | 99.9% SLO | ~43 мин | Текущие манифесты deploy/k8s |
| Multi-AZ + PG HA | 99.99% SLA | ~4.3 мин | Нужна репликация БД и ≥3 нод |

Обещание клиентам формулируем по текущему уровню: **99.5%**.
Цифры выше — не слова, а бюджет ошибок, который мы измеряем.

## SLI (что измеряем)

| SLI | Формула (PromQL) | Источник |
|---|---|---|
| Availability | `1 - sum(rate(http_requests_total{code=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))` | `/metrics` |
| Latency p95 | `histogram_quantile(0.95, sum by(le) (rate(http_request_duration_seconds_bucket[10m])))` | `/metrics` |
| Freshness | Возраст последнего снапшота онлайна < 15 мин | `parser.log` / алерт ParserSilent |

## SLO и бюджет ошибок (текущий уровень)

- **Availability ≥ 99.5%** → бюджет 3.6 ч/мес 5xx+недоступности
- **Latency p95 ≤ 300 мс** для GET `/api/*` (кроме тяжёлой аналитики: audience-overlap — отдельный SLO ≤ 15 с)
- **Error budget policy**: израсходовано >50% бюджета за неделю — фриз фич,
  только надёжность; >90% — инцидент-ревью

## Алерты (deploy/alert.rules.yml)

- `AppDown` (critical): up==0 дольше 1 мин
- `HighErrorRate` (critical): 5xx > 2% за 5 мин
- `SlowEndpointP95` (warning): p95 маршрута > 1с за 10 мин

## Аудит действий

Все мутирующие вызовы API пишутся в `backend/data/audit.log`
(JSON-lines: время, IP, метод, путь, статус, длительность).

## Резервные копии

- Почасовой online-backup SQLite (`deploy/backup.py`, сервис `backup`),
  gzip, ретенция 14 дней, папка `backend/data/backups/`
- K8s: CronJob ежедневно 03:17 UTC (`deploy/k8s/02-security-backup.yaml`)
- Восстановление: RUNBOOK.md «Восстановление БД из бэкапа»

## Дорожная карта к 99.9%+

1. PostgreSQL вместо SQLite (SQLAlchemy-модели совместимы; миграция Alembic)
2. Вторая реплика приложения за балансировщиком (K8s уже готов: replicas=2 + PDB)
3. WAL-архивация/внешние бэкапы в объектное хранилище → Point-in-Time Recovery
