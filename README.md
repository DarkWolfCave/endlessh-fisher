# Endlessh Fisher

Turn your SSH tarpit into a fishing game. Endlessh Fisher connects to your
[endlessh-go](https://github.com/shizunge/endlessh-go) honeypot via InfluxDB
and transforms trapped SSH bots into collectible fish — complete with species,
rarities, achievements, and a live aquarium dashboard.

![Dashboard Screenshot](docs/screenshots/dashboard.png)

> **Note:** Endlessh Fisher is a gamification and visualization layer — it does
> not provide any security functionality on its own. All the actual trapping is
> done by [endlessh-go](https://github.com/shizunge/endlessh-go). This project
> simply reads that data and turns it into a fishing game for your entertainment.

## Features

- **Live Aquarium Dashboard** — Watch trapped bots swim as fish in real-time,
  with species determined by how long they stay trapped (30 seconds = Sardine,
  14 days = Leviathan)
- **12 Fish Species** — From common Plankton to mythic Leviathan, each with
  unique rarity tiers and point values
- **Multi-Server Support** — Monitor multiple endlessh instances as separate
  "fishing ponds" with individual themes (ocean, lake, reef)
- **Achievement System** — 50+ achievements across 9 categories with bronze
  to diamond rarities and secret unlockables
- **Daily Challenges** — Three new challenges every day (easy, medium, hard)
  to keep the game engaging
- **Treasure Collection** — Collectible treasures spawn in your pond, each
  containing real-world security tips
- **IP Intelligence** — On-click IP analysis via Shodan InternetDB and
  AbuseIPDB (optional) showing open ports, abuse scores, and vulnerabilities
- **World Map** — See which countries your trapped bots come from
- **Leaderboards** — Track longest traps, highest scores, and records per species
- **Fish Encyclopedia** — Pokédex-style collection tracker for all species
- **Bilingual** — Full German and English support via `GAME_LANGUAGE` setting
- **Privacy-First** — IPs are shown only as keyed hashes (HMAC-SHA256 with a
  key derived from your `SECRET_KEY`) by default, no external resources loaded
  (GDPR-friendly), optional real IP display. The database keeps the raw IPs
  (needed for IP lookups and to recompute hashes), so protect it accordingly.
- **REST API** — Read-only API for all game data

## Prerequisites

- **[endlessh-go](https://github.com/shizunge/endlessh-go)** running on one
  or more servers
- **[InfluxDB 2.x](https://docs.influxdata.com/influxdb/v2/)** receiving
  metrics from endlessh-go
- **Docker** and **Docker Compose**

## Quick Start

```bash
# Clone the repository
git clone https://github.com/DarkWolfCave/endlessh-fisher.git
cd endlessh-fisher

# Configure environment
cp .env.example .env
# Edit .env: InfluxDB connection details, and random values for
# POSTGRES_PASSWORD and REDIS_PASSWORD (required), e.g. generated with:
#   python3 -c "import secrets;print(secrets.token_urlsafe(48))"
# (URL-safe: the Redis password is part of a redis:// URL)

# Configure your endlessh servers
cp servers.toml.example servers.toml
# Edit servers.toml — set host_identifier to match your InfluxDB host tags

# Start the local stack — migrations, seeding, and server setup run automatically
docker compose up -d

# Open http://localhost:8100
```

> **The Quick Start stack is for your own machine only.** `docker-compose.yml`
> runs Django with `DEBUG=True` and binds every port to `127.0.0.1`. To run
> Endlessh Fisher on a server, use one of the production setups below.

The Docker entrypoint automatically handles `migrate`, `seed_game_data`, and
`setup_servers` on every container start. These commands are idempotent and
only add a few seconds to startup. No manual initialization needed.

## Configuration

### Environment Variables (`.env`)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `SECRET_KEY` | Yes | — | Django secret key, random, 32+ characters (also keys the IP hashes; after a change run `manage.py rehash_ips`) |
| `ALLOWED_HOSTS` | Yes | — | Comma-separated hostnames |
| `ADMIN_URL` | Yes | — | Secret path for Django admin, ending in `/` (not `admin/`) |
| `POSTGRES_PASSWORD` | Yes | — | PostgreSQL password |
| `REDIS_PASSWORD` | Yes | — | Redis password (also for the local stack) |
| `INFLUXDB_URL` | Yes | — | InfluxDB URL (e.g. `http://influxdb:8086`) |
| `INFLUXDB_TOKEN` | Yes | — | InfluxDB API token |
| `INFLUXDB_ORG` | Yes | — | InfluxDB organization |
| `INFLUXDB_BUCKET` | Yes | — | InfluxDB bucket with endlessh metrics |
| `SHOW_REAL_IP` | No | `false` | Show real IPs instead of hashes |
| `TRUSTED_PROXIES` | No | empty | Comma-separated IPs/CIDRs of your reverse proxy (e.g. the Traefik container IP). `X-Forwarded-For` is only used for requests from these; empty = never, so behind a proxy all clients share one rate-limit bucket |
| `BACKEND_BIND` | No | `127.0.0.1` | Host address for port 8100 in `docker-compose.prod.yml` |
| `GAME_LANGUAGE` | No | `de` | UI language: `de` or `en` |
| `ABUSEIPDB_API_KEY` | No | — | AbuseIPDB API key for IP lookups |

### Server Configuration (`servers.toml`)

Each endlessh instance is a "fishing pond":

```toml
[[servers]]
slug = "my-server"
name = "My Main Server"
host_identifier = "my-hostname"  # Must match InfluxDB host tag
description = "Deep waters, heavy traffic."
pond_theme = "ocean"  # ocean, lake, or reef
```

Find your `host_identifier` with:
```
influx query 'from(bucket:"YOUR_BUCKET")
  |> range(start:-1h)
  |> filter(fn:(r) => r._measurement == "endlessh_client_open_count")
  |> keep(columns:["host"])
  |> distinct(column:"host")'
```

**Adding servers later:** Edit `servers.toml` and re-run `setup_servers` — existing data is preserved.

## Production Deployment

Two Docker Compose configs are provided:

### Simple (any reverse proxy)

```bash
docker compose -f docker-compose.prod.yml up -d
```

Listens on `127.0.0.1:8100`. Put Nginx, Caddy, or any reverse proxy on the
same host in front. If your proxy runs elsewhere, set `BACKEND_BIND=0.0.0.0`
and firewall the port (Docker port publishing bypasses ufw).

### Traefik with Blue-Green Deployment

```bash
# Uncomment GAME_DOMAIN and CERT_RESOLVER in .env
docker compose -f docker-compose.prod.traefik.yml up -d
```

Requires an external Traefik instance with a `proxy` Docker network.

### Container Security

Both production configs include hardening out of the box:

- **`no-new-privileges`** on all services
- **`cap_drop: ALL`** with minimal capabilities re-added per service
- **Internal network** for database and Redis (no outbound internet access)
- **Required secrets**: compose refuses to start without `SECRET_KEY`,
  `ADMIN_URL`, `POSTGRES_PASSWORD` and `REDIS_PASSWORD`; Redis always runs
  with a password, and cached values are HMAC-signed
- **Rate limits** per client IP for anonymous visitors and a lockout after
  5 failed admin logins (15 minutes); admin logins are logged as JSON lines
  (`"type":"security"`) on stdout, IPs only as HMAC

### Updating

> **⚠️ Upgrading from v1.x to v2.0?** v2.0 contains breaking changes. Add
> `SECRET_KEY`, `ADMIN_URL`, `POSTGRES_PASSWORD` and `REDIS_PASSWORD` to your
> `.env` first (see the table above), otherwise the stack does not start.
> Behind a reverse proxy also set `TRUSTED_PROXIES`. Quick Start users with
> existing data: your database still uses the old built-in Postgres password,
> so keep that value or change it in the database (see the upgrade notes).
> All details are in the
> [CHANGELOG](CHANGELOG.md) under "Breaking Changes" and "Upgrade notes".

After pulling new code, just rebuild — migrations and seeding run automatically:

```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

> **⚠️ Upgrading from v1.4.4 or earlier?** Previous versions had a silent data
> loss bug: PostgreSQL 18 Alpine stores data in `/var/lib/postgresql/18/docker`
> instead of the expected `/var/lib/postgresql/data`, causing the bind mount to
> be ignored. Your game data lives in an anonymous Docker volume and **will be
> lost** on `docker compose down`. Back up first:
>
> ```bash
> docker compose exec postgres pg_dump -U endlessh_fisher endlessh_fisher > backup.sql
> git pull
> docker compose -f <your-compose-file> down
> docker compose -f <your-compose-file> up -d
> docker compose exec -T postgres psql -U endlessh_fisher endlessh_fisher < backup.sql
> ```

## How It Works

```
endlessh-go → InfluxDB → [Celery Sync every 5min] → PostgreSQL → Django/HTMX
```

1. **endlessh-go** traps SSH bots and writes metrics to InfluxDB
2. **Celery** syncs bot data from InfluxDB to PostgreSQL every 5 minutes
3. **Django** classifies bots into fish species based on trap duration
4. **HTMX** provides real-time dashboard updates (polling every 15-30s)
5. **Achievements & Challenges** are evaluated automatically every 10 minutes

### Fish Species

| Species | Trap Duration | Rarity |
|---------|--------------|--------|
| Plankton | 0 – 30s | Common |
| Sardine | 30s – 2min | Common |
| Anchovy | 2 – 10min | Common |
| Trout | 10 – 30min | Uncommon |
| Pike | 30min – 1h | Uncommon |
| Salmon | 1 – 4h | Rare |
| Tuna | 4 – 12h | Rare |
| Swordfish | 12h – 1d | Epic |
| Marlin | 1 – 3d | Epic |
| Whale Shark | 3 – 7d | Legendary |
| Kraken | 7 – 14d | Legendary |
| Leviathan | 14d+ | Mythic |

## Tech Stack

- **Backend:** Django 6.1, Django REST Framework, Celery, Redis
- **Frontend:** HTMX, Alpine.js, Tailwind CSS (all self-hosted)
- **Database:** PostgreSQL 18, Redis 8.12
- **Data Source:** InfluxDB 2.x (via influxdb-client)
- **Runtime:** Python 3.15, Gunicorn, Docker; dependencies locked with
  [uv](https://docs.astral.sh/uv/) (`uv.lock`)

## Management Commands

These run automatically via the Docker entrypoint on every container start.
You only need to run them manually for debugging or one-off tasks:

```bash
# Seed fish species, achievements, treasures, challenges, security tips
docker compose exec backend python manage.py seed_game_data

# Import server config and run initial sync
docker compose exec backend python manage.py setup_servers

# Import servers WITHOUT triggering a full InfluxDB sync
docker compose exec backend python manage.py setup_servers --skip-initial-sync

# Re-run with custom config path
docker compose exec backend python manage.py setup_servers --config /path/to/servers.toml

# Preview what would change without modifying the database
docker compose exec backend python manage.py setup_servers --dry-run
```

## API Endpoints

All endpoints are read-only (GET), except `POST /api/v1/achievements/ack/`,
which needs a logged-in admin session. The API accepts session login only
(no HTTP Basic authentication).

| Endpoint | Description |
|----------|-------------|
| `/api/v1/health/` | Health check |
| `/api/v1/dashboard/` | Dashboard stats |
| `/api/v1/catches/` | Caught bots (filterable) |
| `/api/v1/catches/latest/` | Latest catches |
| `/api/v1/catches/<id>/` | Catch detail |
| `/api/v1/servers/` | Server list |
| `/api/v1/servers/<slug>/` | Server detail |
| `/api/v1/species/` | Fish species |
| `/api/v1/stats/daily/` | Daily statistics |
| `/api/v1/stats/countries/` | Country statistics |
| `/api/v1/achievements/` | Achievements with unlock status |
| `/api/v1/achievements/pending/` | Unacknowledged achievement toasts |
| `/api/v1/achievements/ack/` | Acknowledge achievement toast |

## License

[MIT](LICENSE)

## Author

Created by [DarkWolfCave](https://darkwolfcave.de)
