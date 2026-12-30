# Changelog

All notable changes to Endlessh Fisher are documented here.

## [2.0.0] - 2026-12-30

Major release: existing installations must add new required values to `.env`
before updating (see "Upgrade notes" below), otherwise the stack does not start.

### Breaking Changes

- **New required `.env` values**: `SECRET_KEY`, `ADMIN_URL`, `POSTGRES_PASSWORD`
  and `REDIS_PASSWORD` have no defaults any more. Without them neither the
  production configs nor the local `docker-compose.yml` start.
- **Quick Start ports bound to `127.0.0.1`** (`docker-compose.yml`), and
  `docker-compose.prod.yml` listens on `127.0.0.1:8100` by default
  (`BACKEND_BIND=0.0.0.0` restores network access for a remote proxy).
- **API**: HTTP Basic authentication removed (session login only),
  `POST /api/v1/achievements/ack/` requires an admin session, and the fields
  `ip_hash` and `host_identifier` are no longer returned.
- **Behind a reverse proxy** set `TRUSTED_PROXIES`, otherwise all visitors
  share one rate-limit bucket.
- **Python 3.15** and `uv.lock` instead of `requirements/*.txt` (only relevant
  if you run the app without Docker).

### Security

- **Quick Start stack no longer reachable from the network**: `docker-compose.yml`
  binds Postgres, Redis and the app to `127.0.0.1`, Redis requires a password,
  and no password has a built-in default any more.
- **Signed cache values**: the Redis cache only unpickles values carrying an HMAC
  made with your `SECRET_KEY` (a value planted in Redis is ignored).
- **IP hashes are keyed** (HMAC-SHA256 instead of plain SHA-256, which could be
  reversed for every IPv4 address) and no longer part of the API.
- **Rate limits** per client IP, 256 KB request body limit, Content Security
  Policy, admin login lockout (5 failures / 15 min) and JSON login log.
- Notifications can only be deleted by a logged-in admin; secret achievements
  stay hidden until unlocked; IP lookups only for trapped bot IPs.
- **API accepts session login only**: HTTP Basic authentication is no longer
  accepted (it allowed guessing admin passwords past the login lockout). The
  achievement acknowledge endpoint (`POST /api/v1/achievements/ack/`) needs a
  logged-in admin session.
- `X-Forwarded-For` is only trusted from the addresses in `TRUSTED_PROXIES`.
- Live pond script escapes all dynamic values and only follows http(s) links.

### Changed

- **API responses**: `/api/v1/catches/` no longer contains `ip_hash`, server
  responses no longer contain `host_identifier`, inactive servers are not
  returned in the server detail, dashboard stats are cached for 60 s, and
  invalid integer parameters no longer cause a server error (500).
- **Python 3.15** runtime (Docker base image `python:3.15-slim`).
- **All Python dependencies are locked** in `uv.lock` (with hashes) and
  installed with `uv`; the `requirements/` directory was removed.
- Updated base images: PostgreSQL 18.7, Redis 8.12; Django 6.1.
- Vendored frontend libraries: htmx 2.0.11, Alpine.js 3.17.6.
- The Docker build accepts a `CACHEBUST` build argument to force a fresh
  `apt-get upgrade` layer.

### Fixed

- **Fish no longer shrink after an endlessh restart**: endlessh-go resets its
  per-IP counters on restart; the stored trap time and connection count of a
  bot are now never lowered by the sync.
- **Pond activity sampling**: at most one sample per 15 s and capped at one
  week, instead of one sample per page request (which also skewed the treasure
  spawn thresholds).
- **Dashboard modals** no longer leak a keyboard listener on every open.
- **Background polls pause on hidden tabs** (dashboard and global layout
  polls) and refresh immediately when the tab becomes visible again.

### Upgrade notes

- Required in `.env`: `SECRET_KEY` (random, 32+ characters), `ADMIN_URL` (not
  `admin/`, ending in `/`), `POSTGRES_PASSWORD`, `REDIS_PASSWORD`. The stack
  refuses to start without them, also the local `docker-compose.yml`.
- Migration `aquarium.0009` recomputes all IP hashes automatically. After a later
  `SECRET_KEY` change run `python manage.py rehash_ips`.
- `docker-compose.prod.yml` now listens on `127.0.0.1:8100`; set
  `BACKEND_BIND=0.0.0.0` if your proxy runs on another machine.
- Behind a reverse proxy, set `TRUSTED_PROXIES` to its address/CIDR; otherwise
  all clients share the proxy's rate-limit bucket. `X-Forwarded-For` from any
  other source is ignored.
- Cached values from older versions are discarded once (the pond activity
  statistics start fresh).
- **Quick Start (`docker-compose.yml`) installations with existing data**:
  v1.x had a built-in default for `POSTGRES_PASSWORD`. PostgreSQL only applies
  a password when it creates an empty database, so your existing database still
  expects the old default. Either put the old value into `.env` (look it up with
  `git show v1.6.0:docker-compose.yml | grep POSTGRES_PASSWORD`), or change it
  in the database after the update:
  `docker compose exec postgres psql -U endlessh_fisher -d endlessh_fisher -c "ALTER USER endlessh_fisher PASSWORD 'your-new-password';"`
  and then restart the stack. The production compose files never had a
  default, so they are not affected.

## [1.4.5] - 2026-03-28

### Fixed

- **PostgreSQL data loss on container recreate** — Postgres 18 Alpine sets
  `PGDATA` to `/var/lib/postgresql/18/docker`, causing the bind mount on
  `/var/lib/postgresql/data` to be silently ignored. Data was written to an
  anonymous Docker volume instead, leading to data loss on `docker compose down`.
  Fixed by explicitly setting `PGDATA=/var/lib/postgresql/data` in all compose
  files so the bind mount is always used regardless of upstream image changes.

### Migration Notes

> **⚠️ Action required before updating!** All previous versions stored PostgreSQL
> data in an anonymous Docker volume instead of the bind mount. You must migrate
> your data before pulling this update, or you will lose all game progress.

```bash
# 1. Dump your database BEFORE updating
docker compose exec postgres pg_dump -U endlessh_fisher endlessh_fisher > backup.sql

# 2. Pull the new code
git pull origin main

# 3. Recreate containers (this starts a fresh database in the bind mount)
docker compose -f <your-compose-file> down
docker compose -f <your-compose-file> up -d

# 4. Wait for postgres to be healthy, then restore
docker compose exec -T postgres psql -U endlessh_fisher endlessh_fisher < backup.sql
```

## [1.4.4] - 2026-03-28

### Changed

- **Docker container hardening** — Added `security_opt: no-new-privileges`,
  `cap_drop: ALL` with minimal `cap_add` on all production services. Database
  and Redis containers are now isolated in an internal network that blocks
  outbound internet access. Development compose only adds `no-new-privileges`
  to keep the setup simple for contributors.

## [1.4.3] - 2026-03-27

### Fixed

- **Bot sync completely broken** — Geohash field (`max_length=12`) was too short
  for variable-length geohashes produced by `EncodeAuto()` after a GeoIP database
  update in endlessh-go. The entire `sync_bot_data` transaction rolled back on
  every cycle, preventing any new CaughtBot records — which caused daily challenges
  to show zero progress. Extended field to 24 characters with truncation safety net.

## [1.4.2] - 2026-02-16

### Fixed

- **AbuseIPDB error messages** — IP analysis panel now shows specific error
  messages (rate limit, timeout, API error) instead of silently hiding the
  AbuseIPDB section when a request fails.
- **Error cache TTL** — Failed API results are now cached for 60s instead of
  6h, allowing quick retries after transient errors.
- **Request timeout** — Increased IP lookup timeout from 5s to 10s to
  accommodate slower response times from AbuseIPDB on low-power hosts.

## [1.4.1] - 2026-02-15

### Added

- **Docker Entrypoint** — `entrypoint.sh` automatically runs `migrate`,
  `seed_game_data`, and `setup_servers --skip-initial-sync` on every web
  container start. Celery workers skip initialization. No more forgotten
  setup steps after fresh deploys.
- **`--skip-initial-sync` flag** for `setup_servers` command — creates/updates
  server records without triggering a full InfluxDB sync. Celery handles
  syncing on its regular schedule.

### Changed

- Quick Start and Updating sections in README simplified — manual
  `migrate`/`seed_game_data`/`setup_servers` calls are no longer required.
- Dockerfile now uses `ENTRYPOINT` + `CMD` pattern instead of `CMD` only.

## [1.4.0] - 2026-02-15

### Added

- **5 Tip Categories** — SecurityTip model now supports `tip_type` field with
  five categories: Security, Fun Facts, Humor, Article Links, and Project Promos.
  Total tips expanded from 27 to 73.
- **Flaschenpost Mechanic** — Message in a Bottle treasure now delivers article
  links and project promos via `preferred_tip_types` on TreasureType. Rebalanced
  to common rarity with higher spawn weight for regular discoveries.
- **Discovery Progress** — Schatzkammer shows per-category progress bars
  (e.g. "Security Tips: 12/35") tracking unique tip collection.
- **"NEU!" Badge** — newly discovered tips display a pulsing badge in the
  Schatzkammer for 24 hours after first collection.
- **New-Tip Notifications** — discovering a tip for the first time creates a
  persistent notification with a link to the Schatzkammer.
- **Dynamic Achievement Thresholds** — `security-scholar` and `tip-completionist`
  achievements automatically adjust their thresholds to match the total tip count
  when running `seed_game_data`.
- **2 New Achievements** — "Security Scholar" (gold, collect all security tips)
  and "Tip Completionist" (diamond, collect all tips across all categories).
- **16 Article Tips** — links to top-traffic DarkWolfCave.de tutorials
  (Raspberry Pi, Docker, InfluxDB, Monitoring, etc.) with bilingual teasers.
- **7 Fun Fact Tips** — verified IT trivia (HTTP 418, Grace Hopper's bug,
  fork bomb, RFC 1149, etc.).
- **11 Humor Tips** — IT stories and jokes (Bobby Tables, 500-Mile Email,
  Toy Story 2 deletion, etc.).
- **4 Project Promo Tips** — Wolf Digital Empire projects (CronWolf, WolfCoder,
  Favoritenportal, MeinWolfshund).

### Changed

- Treasure notification toasts and inbox entries now display "Schatzkammer"
  as category label and link to `/schatzkammer/` when clicked.
- SecurityTip admin shows `tip_type` column and filter.
- TreasureType admin shows `preferred_tip_types` column.

### Migration Notes

Two new model fields are added via migration: `SecurityTip.tip_type` (default
"security") and `TreasureType.preferred_tip_types` (default ""). Both are
backwards-compatible and require no data migration. As of v1.4.1, migrations
and seeding run automatically via the Docker entrypoint.

## [1.3.1] - 2026-02-14

### Fixed

- **first_seen accuracy** — CaughtBot `first_seen` is now estimated as
  `last_seen - trapped_seconds` instead of using the InfluxDB last scrape
  timestamp, which incorrectly showed today's date for bots trapped days ago.
- **Ghost notifications after deploy** — rare catch notifications now only
  fire for bots that are currently active (trapped_time still increasing).
  Previously, a fresh deployment could trigger notifications for historical
  catches from stale InfluxDB data.
- **Notification deduplication** — switched from Redis-based (lost on
  container rebuild) to database-based dedup using existing Notification
  records, preventing duplicate alerts after restarts.

## [1.3.0] - 2026-02-14

### Added

- **Notification Inbox** — persistent notification system at `/nachrichten/`
  with mark-as-read and delete functionality. All notifications are stored in
  the database and survive browser/container restarts.
- **Toast Popups** — new notifications appear as auto-dismissing popups
  (polled every 30s), complementing the existing rare fish alerts.
- **Notification Bell** — header icon with unread count badge (polled every 30s).
- **Rare Catch Notifications** — Celery task creates persistent notifications
  for epic, legendary, and mythic fish catches (every 10 minutes).
- **Achievement Notifications** — achievement unlocks now create persistent
  inbox entries with links to the achievement detail page.
- **Challenge Notifications** — completed daily challenges create notifications
  with links to the dashboard.
- **Bulk Actions** — "Mark All Read" and "Delete All" buttons in the inbox.
- **Deep Links** — notification titles link to their targets (achievement detail,
  fish detail, or dashboard).

### Migration Notes

After updating, run:

```bash
docker compose exec backend python manage.py migrate
```

The migration backfills existing unlocked achievements as read notifications.

## [1.2.0] - 2026-02-14

### Added

- **Cache Warming** — Celery Beat pre-warms the live pond cache every 10
  seconds, eliminating the ~1.4s InfluxDB cold-cache hit on page loads.
  If InfluxDB is unreachable, stale cache is preserved as fallback.

### Changed

- **Bind mounts** instead of named Docker volumes — persistent data now lives
  under `./data/` (postgres, redis), making backups and inspection easier.
- **View performance** optimized: parallel API calls, N+1 query fix, added
  caching to context processors and template tags.
- CSRF and session cookie settings are now automatically TLS-aware based on
  the `TRAEFIK_TLS` environment variable.

### Fixed

- Celery workers could not reach InfluxDB when using the Traefik compose setup
  (network isolation issue).
- DNS resolution failures inside Docker containers (added explicit DNS servers).

### Breaking Changes

- **Named volumes replaced by bind mounts.** If upgrading from 1.1.0, you must
  migrate your data from Docker named volumes to `./data/postgres` and
  `./data/redis` before starting. See README for migration steps.

## [1.1.0] - 2026-02-14

### Added

- **Adaptive Treasure Thresholds** — treasure spawn requirements now use
  percentile-based pond activity instead of fixed fish counts. A 7-day rolling
  histogram tracks your pond's activity and adjusts thresholds automatically.
  Small setups (2-3 concurrent bots) and large setups (200+ concurrent bots)
  now have equally fair access to rare treasures like the Wolf Head.
- During warmup (first ~50 minutes), all treasures are available to give new
  users a welcome experience. Spawn weights still limit rare drops.
- **Traefik Configuration via `.env`** — TLS, network name, entrypoint, and
  certificate resolver are now fully configurable without editing compose files.
- **`servers.toml` mounted as volume** in production — add or remove endlessh
  servers without rebuilding the Docker image.
- Wolf Digital Empire cross-promotion content on the dashboard.
- Disclaimer noting this is a fun project, not a security tool.

### Changed

- **Project renamed** from endlessh-game to **Endlessh Fisher** (containers,
  User-Agent header, internal references).
- Renamed `min_active_fish` to `min_pond_percentile` on TreasureType model.
- **Default port** changed from 8000 to **8100** (development compose).
- **Fish species duration ranges** rebalanced — fixed a bug where Plankton
  was assigned incorrectly at certain thresholds.

### Fixed

- `first_seen` timestamp was overwritten on every sync cycle instead of being
  preserved from the bot's first appearance.
- Timezone mismatch in daily challenge generation caused challenges to reset
  at the wrong time.
- `null` ip_address crash on fresh installations with no data yet.

### Migration Notes

After updating, run:

```bash
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py seed_game_data
```

## [1.0.0] - 2025-02-13

Initial public release.

### Core Features

- **Live Aquarium Dashboard** with real-time HTMX updates (15-60s polling)
- **Live Pond** — animated fish swimming based on currently trapped bots
- **Catch Ticker** — scrolling banner of recent catches
- **Rare Fish Alerts** — toast notifications for epic+ catches
- **Activity Feed** — clickable recent catches with fish detail links

### Game Systems

- **12 Fish Species** from Plankton (0-30s) to Leviathan (14d+) across
  6 rarity tiers (common, uncommon, rare, epic, legendary, mythic)
- **Achievement System** — 50+ achievements across 8 categories
  (bronze to diamond), including secret achievements
- **Daily Challenges** — 3 auto-generated challenges per day
  (easy, medium, hard) with 6 different metrics
- **Treasure Collection** — spawning treasures with real-world security tips
- **Score System** — species points + logarithmic trap time bonus

### Pages

- **Dashboard** — server ponds, live pond, stats bar, activity feed,
  challenges, treasures
- **Fish Encyclopedia** — Pokédex-style species collection tracker
- **Leaderboards** — longest traps, highest scores, records per species
- **Server Detail** — per-server catches, daily stats, species distribution
- **Fish Detail** — individual catch info with other catches from same IP
- **Treasure Vault** — collected treasures with security tips
- **World Map** — country-level catch statistics
- **Achievement Gallery** — all achievements with unlock status and progress

### IP Intelligence

- **Shodan InternetDB** integration (no API key required) — open ports,
  CPEs, tags, vulnerabilities, hostnames
- **AbuseIPDB** integration (optional, free tier) — abuse score, ISP,
  usage type, Tor detection, report history
- On-click lookup from fish detail page and live pond
- 6-hour Redis cache, rate limiting (10 lookups/min)
- Dedicated achievement category (Cyber Investigator, 10 achievements)

### Multi-Server & Data Pipeline

- Multiple endlessh-go instances as separate "fishing ponds"
- InfluxDB 2.x → PostgreSQL sync via Celery (every 5 minutes)
- Automatic species classification and score calculation
- Daily stats aggregation, country stats, server totals
- Full data recalculation job (daily consistency check)

### Internationalization

- Full German and English UI support via `GAME_LANGUAGE` setting
- Bilingual model fields (name, description) for all game content
- 100+ translated UI strings, 148 country names
- Language-aware template filters (`|t`, `|lang`)

### Privacy & Security

- SHA256 IP hashing by default (optional real IP display)
- All frontend assets self-hosted (no CDNs, GDPR-friendly)
- Rate limiting on IP lookups
- Non-root Docker user, health checks on all services
- Secret admin URL path via environment variable

### API

- REST API with Django REST Framework
- Endpoints: health, dashboard, catches, servers, species, daily stats,
  country stats, achievements, achievement toasts

### Deployment

- Docker Compose for development and production
- Simple production setup (port 8000, any reverse proxy)
- Advanced Traefik setup with Blue-Green deployment
- Multi-stage Dockerfile (Python 3.14, Gunicorn)
- Celery worker + beat for background tasks
