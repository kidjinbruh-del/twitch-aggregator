# 🌐 Публикация сайта — чтобы любой человек мог зайти

Сайт полностью самодостаточен: FastAPI раздаёт собранный фронтенд, API и
WebSocket на одном порту **8000**. Ниже два способа открыть его миру.

---

## Вариант А. Домашний ПК + Cloudflare Tunnel (быстро, бесплатно)

Плюсы: не нужен домен, не нужно пробрасывать порты роутера, HTTPS из коробки.
Минусы: компьютер должен быть включён.

### Разовая ссылка (2 минуты)

```powershell
winget install --id Cloudflare.cloudflared     # один раз
powershell -ExecutionPolicy Bypass -File deploy\start-public.ps1 -Tunnel
```

В окне cloudflared появится адрес вида `https://random-words.trycloudflare.com` —
его можно отправить кому угодно. Ссылка живёт, пока запущен туннель.

### Постоянная ссылка на своём домене

1. Домен делегирован в Cloudflare (бесплатный тариф).
2. `cloudflared tunnel login`
3. `cloudflared tunnel create twitchagg`
4. `cloudflared tunnel route dns twitchagg bots.example.com`
5. В конфиге туннеля (`%USERPROFILE%\.cloudflared\config.yml`):

```yaml
tunnel: twitchagg
credentials-file: C:\Users\<вы>\.cloudflared\<id>.json
ingress:
  - hostname: bots.example.com
    service: http://localhost:8080
  - service: http_status:404
```

6. `cloudflared tunnel run twitchagg` — сайт доступен по HTTPS навсегда,
   пока работает скрипт и ПК включён.

> Для доступа с телефона в той же Wi-Fi сети туннель не нужен:
> `deploy\start-public.ps1` покажет адрес вида `http://192.168.x.x:8000`.

---

## Вариант Б. VPS-сервер (24/7, правильный путь)

Подойдёт любой VPS с 1 ГБ RAM (Timeweb/Beget/Hetzner, ~200–400 ₽/мес).

### 1. Перенос проекта

```bash
# на локальной машине: заархивировать без мусора
tar --exclude=backend/venv --exclude=frontend/node_modules --exclude=backend/data/*.log* -czf site.tgz .
scp site.tgz user@VPS_IP:~
```

### 2. На сервере

```bash
tar -xzf site.tgz && cd parser
# домен A-запись уже указывает на IP сервера; впишите его в deploy/Caddyfile
nano deploy/Caddyfile          # your-domain.com -> ваш домен

docker compose up -d --build   # соберёт фронт+бэк и поднимет Caddy
```

Caddy сам получит и продлит HTTPS-сертификат Let's Encrypt.
База лежит в `./backend/data` (volume) — переживает пересборки.

### 3. Проверка

```bash
curl -s https://ваш-домен/api/analytics/overview
```

---

## Что уже сделано для публичного доступа

| Мера | Зачем |
|---|---|
| Rate-limit по IP на все `/api/*` | Чтобы один посетитель не положил сервер |
| Жёсткий лимит POST/DELETE каналов (8/час) | Каждый канал = IRC-сокет + опросы |
| Глобальный лимит отслеживаемых каналов (80) | Защита ресурсов SQLite/CPU |
| Динамический `parent` у Twitch-плеера | Плеер работает на любом домене |
| WebSocket через прокси | Caddy пробрасывает `/ws` автоматически |
| Mobile-first адаптив | Телефоны поддерживаются (брейкпоинты в CSS) |

## Ограничения, о которых стоит знать

- **SQLite** спокойно держит десятки одновременных читателей, но при сотнях
  активных посетителей стоит переехать на PostgreSQL (структура кода это позволяет).
- Фоновые задачи парсинга живут в процессе бэкенда: рестарт контейнера =
  переподключение к чатам (происходит автоматически).
- Если планируете большой трафик — поставьте Cloudflare перед VPS (режим
  Proxied): бесплатный CDN + дополнительная защита.
