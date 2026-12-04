# 01 · Arquitectura técnica, carpetas, datos, dependencias y costos

## 1. Principios

1. **El servidor es la única autoridad.** El cliente nunca decide resultados, saldos ni turnos.
2. **Monolito modular**: un solo proceso FastAPI, módulos con fronteras estrictas, una sola base de datos.
3. **El dinero (créditos) vive solo en PostgreSQL.** Redis es efímero: si se pierde, no se pierde ningún saldo.
4. **Todo juego usa los mismos servicios** de usuarios, billetera, RNG, seguridad y auditoría. Ningún juego tiene su propia autenticación ni su propio saldo.
5. **Un solo origen web** (Caddy delante de Next.js y FastAPI) para poder usar cookies seguras sin CORS abierto.

## 2. Vista general

```
Navegador / PWA (Next.js, React, TS, Tailwind)
        │ HTTPS
   Caddy (reverse proxy, TLS, cabeceras, límites)
    ├── /            → Next.js (SSR / estáticos)
    ├── /api/*       → FastAPI (REST)
    └── /ws          → FastAPI (WebSocket gateway)
                         │
        ┌────────────────┴─────────────────────────────┐
        │ Monolito modular (Python)                     │
        │ auth · security · wallet · game_engine ·      │
        │ games/* · multiplayer · bots · admin · audit  │
        └───────┬───────────────────────┬───────────────┘
           PostgreSQL               Redis
   (usuarios, ledger, rondas,   (sesiones en caché, rate limit,
    auditoría; fuente de verdad) tickets WS, presencia, pub/sub)
```

Perfil aparte (`security-lab`): contenedores de bots simuladores y adversarios, en red Docker aislada, apuntando solo al stack local.

## 3. Módulos y reglas de dependencia

| Módulo | Responsabilidad | Puede depender de |
|---|---|---|
| `core` | Config, logging, errores, reloj, IDs | nada |
| `users` | Cuentas, perfil, estado | core |
| `auth` | Registro, login, sesiones, MFA, recuperación | users, security, audit |
| `security` | Rate limit, anti-abuso, RBAC, ticket WS, detección | core |
| `audit` | Registro append-only con cadena de hashes | core |
| `wallet` | Saldos y ledger de doble entrada | core, audit |
| `game_engine` | Ciclo de ronda, RNG, provably fair, reglas comunes | wallet, security, audit |
| `games/<juego>` | Reglas y pagos de cada juego | **solo** game_engine |
| `multiplayer` | Mesas, asientos, matchmaking, WS | game_engine, security |
| `bots` | Simuladores y laboratorio adversario | solo vía API/WS públicos |
| `admin` | Panel y acciones administrativas | todos vía servicios, nunca vía tablas |

Las reglas se hacen cumplir en CI con **import-linter** (gratis). Un juego que importe `wallet` directamente o que toque tablas de otro módulo rompe el build.

## 4. Estructura definitiva de carpetas

```
vogel-casino/
├── README.md
├── SECURITY.md                 # política de reporte y alcance
├── docs/
│   ├── 00-diagnostico-entorno.md … 05-plan-implementacion.md
│   └── adr/                    # una decisión por archivo (ADR-0001…)
├── .env.example                # sin secretos reales
├── .gitignore  .gitattributes  .editorconfig  .pre-commit-config.yaml
├── docker-compose.yml          # postgres, redis, backend, frontend, caddy
├── docker-compose.lab.yml      # perfil security-lab (bots), red aislada
├── .github/
│   ├── workflows/              # ci.yml, security.yml, e2e.yml
│   └── dependabot.yml
├── ops/
│   ├── caddy/Caddyfile
│   ├── postgres/               # init roles/permisos, postgresql.conf de dev
│   └── scripts/                # backup, restore, rotar secretos, verificar ledger
├── backend/
│   ├── pyproject.toml  Dockerfile  alembic.ini  importlinter.ini
│   ├── migrations/             # Alembic
│   ├── app/
│   │   ├── main.py
│   │   ├── core/               # config, logging, errors, clock, ids
│   │   ├── db/                 # engine, sesión, base, helpers de transacción
│   │   ├── modules/
│   │   │   ├── users/  auth/  security/  audit/  wallet/
│   │   │   ├── game_engine/    # rng/, fairness/, rounds/, registry/
│   │   │   ├── games/          # roulette/ blackjack/ poker/ baccarat/
│   │   │   │                   # dice/ slots/ plinko/ crash/ mines/
│   │   │   ├── multiplayer/    # tables/, matchmaking/, ws_gateway/
│   │   │   ├── bots/           # sim/, adversary/ (solo con ENV != production)
│   │   │   └── admin/
│   │   └── api/                # routers v1: agregan módulos, sin lógica
│   └── tests/
│       ├── unit/  integration/  concurrency/  security/  property/
├── frontend/
│   ├── package.json  Dockerfile  next.config.ts  tailwind  tsconfig.json
│   ├── src/
│   │   ├── app/                # rutas (App Router): (public) (player) (admin)
│   │   ├── features/           # auth, wallet, lobby, games/<juego>
│   │   ├── components/         # UI compartida
│   │   └── lib/                # api client, ws client, validación (zod)
│   └── e2e/                    # Playwright
└── lab/
    ├── player-bots/            # escenarios de carga y juego normal
    └── adversary/              # catálogo de ataques simulados (ver 03)
```

Nada de esto existe todavía salvo `docs/` y `README.md`.

## 5. Modelo inicial de base de datos (PostgreSQL)

Convenciones: claves `uuid` (v7 si la versión de Postgres/librería lo permite), importes en **`bigint` de unidad mínima** (nunca `float`/`numeric` para saldos), `timestamptz` en UTC, todo con `created_at`.

### Identidad y acceso
| Tabla | Columnas clave |
|---|---|
| `users` | id, email (citext único), username (citext único), password_hash (Argon2id), status (`active/locked/suspended/closed`), age_confirmed_at, failed_login_count, locked_until, is_bot, bot_kind (`null/sim/adversary`) |
| `roles`, `permissions`, `user_roles` | RBAC; roles: `player`, `support`, `admin`, `superadmin` |
| `sessions` | id, user_id, token_hash (nunca el token), expires_at, idle_expires_at, ip, user_agent, revoked_at, mfa_verified_at |
| `mfa_credentials` | id, user_id, type (`totp/webauthn`), secret cifrado, sign_count, last_used_at |
| `recovery_codes` | user_id, code_hash, used_at |
| `email_tokens` | id, user_id, purpose, token_hash, expires_at, used_at |

### Billetera y ledger (inmutable)
| Tabla | Columnas clave |
|---|---|
| `ledger_accounts` | id, kind (`player/house/bonus_pool/adjustment`), user_id nullable |
| `ledger_transactions` | id, type (`signup_grant/bet/win/refund/bonus/admin_adjust`), idempotency_key **único**, round_id nullable, actor_id, created_at, prev_hash, hash |
| `ledger_entries` | id, transaction_id, account_id, amount (con signo), balance_after |
| `wallets` | user_id único, balance `CHECK >= 0`, version — **caché derivada** del ledger |

Invariantes que la base debe hacer cumplir, no solo el código:
- La suma de `ledger_entries.amount` por transacción es 0 (trigger diferido).
- El rol de la aplicación **no tiene** `UPDATE` ni `DELETE` sobre `ledger_*` (permisos + trigger que rechaza).
- `wallets.balance` solo cambia dentro de la misma transacción que inserta las entradas.
- Cada transacción referencia el hash de la anterior (cadena); un script de `ops/scripts` la verifica.
- Una corrección se hace con una transacción nueva compensatoria, nunca editando.

### Juegos y rondas
| Tabla | Columnas clave |
|---|---|
| `games` | id, code único, status, min_bet, max_bet, theoretical_rtp, config (jsonb), config_version |
| `game_rounds` | id, game_id, table_id nullable, status (`open/locked/settled/voided`), seed_commit, server_seed (se guarda cifrada y se revela después), client_seed, nonce, result (jsonb), result_hash, settled_at |
| `bets` | id, round_id, user_id, ledger_tx_id, amount, payout, status, idempotency_key; único (round_id, user_id, bet_seq) |
| `game_tables`, `table_seats` | mesas multijugador y asientos (user_id único por mesa) |
| `seed_chains` | user_id, server_seed_hash, client_seed, nonce_counter, revealed_at |

### Auditoría y operación
| Tabla | Columnas clave |
|---|---|
| `audit_log` | id, ts, actor_type, actor_id, action, entity_type, entity_id, ip, request_id, data (jsonb sin secretos), prev_hash, hash — append-only |
| `security_events` | ts, severity, type, user_id, ip, detalles (alimenta alertas) |
| `approval_requests` | requested_by, approved_by, action, payload, status — doble control para ajustes de créditos |
| `bot_runs` | kind, scenario, env, started_at, ended_at, summary |

### Redis (solo datos desechables)
Caché de sesión, contadores de rate limit, tickets WS de un solo uso (TTL ~30 s), presencia, estado vivo de mesa (reconstruible desde PostgreSQL), canales pub/sub.

## 6. Dependencias necesarias

**Backend (Python):** fastapi, uvicorn[standard], pydantic v2, pydantic-settings, sqlalchemy 2 (async), asyncpg o psycopg 3, alembic, redis-py, argon2-cffi, pyotp, py_webauthn, structlog, orjson, prometheus-client.
**Pruebas y calidad:** pytest, pytest-asyncio, pytest-cov, httpx, hypothesis (propiedades del ledger y del RNG), schemathesis (fuzzing de la API), ruff, mypy, import-linter.
**Seguridad (gratis):** bandit, pip-audit, semgrep (reglas comunitarias), gitleaks, trivy, OWASP ZAP (contenedor), pre-commit.
**Frontend:** next, react, typescript, tailwindcss, zod, @tanstack/react-query, eslint, vitest, @playwright/test.
**Infraestructura (imágenes Docker):** postgres, redis, caddy; Python 3.13-slim y Node LTS como base. Versiones exactas: Fase 0.

## 7. Costos y alternativas gratuitas

| Necesidad | Gratis (propuesto) | De pago / más cómodo | Nota |
|---|---|---|---|
| Desarrollo y pruebas | Todo local con Docker | — | $0 |
| Repositorio y CI | GitHub + Actions (cuota gratuita mensual en repos privados) | Más minutos | Repo público da más herramientas gratis |
| Escaneo de código | Semgrep, Bandit, pip-audit, gitleaks, Trivy | GitHub Advanced Security, Snyk | CodeQL gratis solo en repos públicos |
| Métricas y alertas | Prometheus + Grafana local | Datadog, Grafana Cloud | |
| Errores | Logs estructurados + Sentry plan gratis | Sentry de pago | Sentry autohospedado es pesado para 13 GB de RAM |
| Hosting (más adelante) | Oracle Always Free, Fly.io/Render planes gratis (con límites) | VPS ~5–10 USD/mes | Decidir al final; WebSockets y Redis limitan las opciones gratis |
| Dominio y DNS | Cloudflare DNS gratis | Dominio ~10–15 USD/año | |
| Correo (verificación, recuperación) | Mailpit local; Resend plan gratis en producción | SMTP de pago | Mismo patrón que Real Colima |
| Secretos | `.env` local + GitHub Secrets | Vault, Doppler | |

Los precios son orientativos y no los verifiqué en línea; confirmar al llegar a la Fase de despliegue.
