# 🚑 RUNBOOK — инструкция дежурного инженера

Симптом → Диагностика → Действия. Порядок — сверху вниз, останавливайтесь,
когда проблема решена.

---

## Site down (сайт недоступен)

1. **Проверить контейнеры**: `docker compose ps` — у `app` статус `Up (healthy)`?
2. **Логи приложения**: `docker compose logs app --tail 100`
3. **Readiness изнутри**: `curl -fsS http://127.0.0.1:8080/readyz`
   - `503 database not ready` → диск/SQLite: см. раздел «Диск полон».
4. **Контейнер рестартуется по кругу** → `docker compose logs app | grep -i error`,
   откат: `docker compose up -d --no-deps --pull never app` (старый образ)
   или `git checkout <предыдущий тег> && docker compose up -d --build`.

## Errors (рост 5xx)

1. Grafana → алерт `HighErrorRate` → какой `route`?
2. `500` на одном маршруте → хвост лога: `docker compose logs app --tail 300 | grep ERROR`.
3. `429` массово → кто-то долбит API; это норма, лимит работает.
   Если легитимный пользователь — поднять лимиты в `app/main.py::_RATE_RULES`.

## Slow (p95 > 1s)

1. Grafana → dashboard → самый медленный `route`.
2. Известные тяжёлые запросы: `/api/analytics/audience-overlap` (self-join).
   Если деградация растёт — проверить размер БД:
   `ls -lh backend/data/twitch_aggregator.db`.
3. CPU 100%? `docker stats` → если да, масштабировать: VPS больше или K8s HPA.

## Диск полон

```bash
df -h
# Основные пожиратели:
du -sh backend/data/*.log*      # ротируются автоматически, но проверьте
ls -lah backend/data/backups/   # бэкапы: 14 дней, чистятся сами
# Аварийная чистка старых снапшотов онлайна (без потери чатов):
sqlite3 backend/data/twitch_aggregator.db \
  "DELETE FROM online_snapshots WHERE timestamp < datetime('now','-90 days');"
```

## Парсер молчит (чаты не собираются)

1. Лог: `grep LIVE backend/data/parser.log | tail` — были ли JOIN?
2. Twitch мог сменить GQL/IRC — проверить `Poll failed` / `Chat parser disconnected`.
3. Рестарт: `docker compose restart app` (чаты переподключатся сами).

## Восстановление БД из бэкапа

```bash
docker compose stop app
ls backend/data/backups/                      # выбираем свежий db-*.sqlite.gz
cp backend/data/twitch_aggregator.db{,.broken}
gunzip -c backend/data/backups/db-LATEST.sqlite.gz > backend/data/twitch_aggregator.db
rm -f backend/data/twitch_aggregator.db-wal backend/data/twitch_aggregator.db-shm
docker compose start app && curl -fsS http://127.0.0.1:8080/readyz
```

Point-in-Time до произвольной минуты требует включённого WAL-архива —
см. SLO.md «Дорожная карта».

## Откат деплоя

```bash
docker compose pull app@sha256:<prev>   # или git checkout <prev-tag>
docker compose up -d --no-deps app
curl -fsS http://127.0.0.1:8080/readyz
```

CI делает это автоматически при провале readiness (см. .github/workflows/deploy.yml).
