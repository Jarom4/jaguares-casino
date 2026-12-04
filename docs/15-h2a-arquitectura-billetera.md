# 15 · H2-A · Arquitectura de la billetera y del ledger (diseño)

> **Actualización H2-B (2026-11-24):** este documento es el diseño de H2-A. Lo implementado y los cambios respecto al diseño están en `17-h2b-resultados.md` (§4 diferencias, §9 hallazgos). La decisión C-3 (B′) quedó aprobada e implementada.

Versión 1 · 2026-11-24 · **Solo diseño.** No existe código, migración, trigger, endpoint ni saldo de esta fase. Todo el SQL de este documento es **ilustrativo y no se ejecutó** contra ninguna base de datos: puede necesitar ajustes al implementarse y se validará con pruebas en H2-B. Las pruebas descritas aquí y en `16` **todavía no existen ni se han ejecutado**.

Proyecto exclusivamente local y privado. D-01 a D-20 no se modifican. La propuesta C-3 se decide en `adr/ADR-0001-c3-wallets-derivadas.md` (estado: **propuesta, pendiente de tu aprobación**).

## 1. Estado inicial comprobado (antes de escribir nada)

| Comprobación | Resultado |
|---|---|
| Commit actual | `c6e83ab` «H1 cierre…», coincide con el informe de H1 |
| Árbol de trabajo | Limpio (0 archivos modificados o sin seguimiento) |
| Remoto Git | Ninguno (`git remote -v` vacío); historial local de 5 commits |
| Migraciones en la base de desarrollo | `0002_webauthn_mant` (cabeza); tablas de H1 y ninguna de billetera/ledger |
| PostgreSQL real | 18.7 (musl/Alpine); `uuidv7()` disponible (consulta de solo lectura) |
| Datos en desarrollo | 0 usuarios y 304 eventos de auditoría (se conservan; no se tocó nada) |
| Pruebas | **No se reejecutaron en H2-A** (fase de solo documentación). Las cifras (173 backend, 15 E2E, 105 comprobaciones de infraestructura) son las del informe de H1 |
| Documentos D-01 a D-20, C-3, informes H0/H1, mapeo ASVS | Leídos completos: `04`, `05`, `06`, `07`, `08`, `01`, `03`, `02` (§5), `09`, `13`, `14` |
| Modelos y convenciones reales | Leídos: `app/db/base.py` (convención de nombres), `app/db/session.py`, `audit/{models,service}.py`, `users/models.py`, `auth/models.py`, migraciones `0001` y `0002`, `ops/postgres/init/10-roles.sh` |

## 2. Discrepancias encontradas (ninguna bloquea el diseño)

| # | Hallazgo | Dónde | Tratamiento |
|---|---|---|---|
| X-1 | `01` §5 y D-20 (cond. 5) dicen que `audit_log` tiene una columna `ledger_tx_id`. **La tabla real de H1 no la tiene** (usa `entity_type`/`entity_id` y `data`) | `01`, `04`, `07` vs `audit/models.py` | Se diseña **sin cambiar el esquema de H1**: el vínculo es `entity_type='ledger_tx'` + `entity_id=<id>` + `data.ledger_tx_id` (entra en el hash). Un índice parcial sobre `audit_log` es opcional y requiere tu autorización (pregunta P-2) |
| X-2 | `01` §5 propone `balance_after` en cada entrada y una caché `wallets` genérica | `01` | El diseño lo sustituye por saldos **declarados** en la cabecera de la transacción y **verificados** por la base (ver §6 y ADR). No es una decisión D-xx |
| X-3 | «3 recargas por semana» (`06`, `07`) frente a «periodo móvil de siete días» (tu mensaje de H2-A) | `06` §1.3.9 | Se adopta la ventana **móvil de 7×24 h**, contada con la hora del servidor dentro de la transacción. Se pide confirmar (P-7) |
| X-4 | El `README` seguía diciendo «9 aprobados y 3 parciales» y no listaba `14` | `README.md` | Corregido en esta fase (solo documentación) |
| X-5 | `06` regla 16: «los bots no reciben bonos reales» frente a «saldo inicial para toda cuenta» | `06` | Pregunta P-5; no afecta H2-B |
| X-6 | La limpieza de E2E hace `DELETE FROM users WHERE email LIKE 'e2e.%'`. Con ledger, **un usuario con billetera no podrá borrarse** (clave foránea restrictiva: los registros financieros sobreviven) | `ops/scripts/e2e.ps1` | Consecuencia asumida (§11.4): las cuentas se cierran, no se borran; el script de E2E deberá adaptarse en H2-B/C |
| X-7 | Las claves de datos de auditoría no pueden contener `password`, `token`, `secret`, `code`, `hash` ni `cookie` (`audit/service.py`) | `audit/service.py` | Los nombres de campos de billetera se eligen evitando esas palabras (p. ej. `request_fingerprint`, no `request_hash`) |

No hay ninguna contradicción de fondo con las reglas aprobadas.

## 3. Reglas económicas (inmutables) y cómo las respeta el diseño

| Regla aprobada | Dónde se hace cumplir |
|---|---|
| Saldo inicial 10,000 (una sola vez por cuenta) | `credit_grants` único `(user_id, 'signup_grant', 1)` + clave de idempotencia derivada |
| Bono diario 1,000 cada 24 h desde el último cobro | Aplicación (bajo bloqueo del monedero, hora de BD) + `claim_seq` único |
| Recarga 5,000; máx. 1 cada 12 h; máx. 3 en 7 días móviles | Aplicación bajo bloqueo + `claim_seq` único; conciliación diaria revisa los límites |
| Tope `A + R ≤ 1,000,000` | `CHECK` en `wallets` (última barrera) + cálculo de holgura en la aplicación |
| `S` sin límite y no apostable | No existe ninguna ruta que debite `S` salvo la liberación; verificado por la «gramática de asientos» (§4.3) |
| Premios íntegros entre `A` y `S` | Un solo asiento `bet_settle`; la base verifica `a_A + a_S = premio` por suma cero |
| Liberación manual, `min(S, holgura)`, atómica e idempotente | §7.5 |
| Recarga solo con `A+R+S = 0` y sin apuestas abiertas | §7.3; «sin apuestas abiertas» = sin reservas abiertas (§5) |
| Bono sin holgura: no se concede ni consume enfriamiento | No se crea fila en `credit_grants` ni transacción; el rechazo no deja rastro de cobro |
| Clasificaciones por `A + R + S` | Columna generada `net_worth` (§6.3) y exclusión de bots/suspendidos |

Los importes son **enteros (`bigint`) en créditos**. No hay decimales, `float` ni `numeric` de saldos. El redondeo del pago de cada juego lo define el juego (hacia abajo, `06` §2) antes de llegar al ledger.

## 4. Modelo contable

### 4.1 Cuentas
| Cuenta | Tipo (`kind`) | Dueño | Fila de saldo | Saldo normal |
|---|---|---|---|---|
| Disponible `A` | `player_available` | jugador | en `wallets` (derivada) | ≥ 0 |
| Reservado `R` | `player_reserved` | jugador | en `wallets` (derivada) | ≥ 0 |
| Excedente `S` | `player_surplus` | jugador | en `wallets` (derivada) | ≥ 0 |
| Casa | `house` | sistema | **ninguna** (se agrega) | puede ser negativo |
| Emisión | `issuance` | sistema | **ninguna** (se agrega) | negativo (créditos emitidos) |

Convención de signo: **`amount > 0` aumenta el saldo de la cuenta; `amount < 0` lo disminuye.** El saldo de una cuenta es la suma de sus entradas. Toda transacción suma 0, por tanto:

`Σ(A+R+S de todos los jugadores) + saldo(house) + saldo(issuance) = 0` en todo momento.

`issuance` es la **única** fuente de créditos nuevos (saldo inicial, bono, recarga, ajuste aprobado) y es negativa por construcción. `house` es la contrapartida de apuestas y premios; puede ser negativa y no representa dinero real.

### 4.2 Tipos de transacción
| Tipo | Quién lo origina | Efecto |
|---|---|---|
| `signup_grant` | sistema (al activar la cuenta) | `issuance → A` |
| `daily_bonus` | jugador | `issuance → A` |
| `recovery_topup` | jugador | `issuance → A` |
| `bet_place` | juego (vía `game_engine`) | `A → R` y abre una **reserva** |
| `bet_settle` | juego | cierra la reserva: `R → house`; premio `house → A` y/o `S` |
| `refund` | juego / vencimiento | cierra la reserva: `R → A` |
| `surplus_release` | jugador | `S → A` por `min(S, holgura)` |
| `admin_adjust` | administrador con doble aprobación | `issuance ⇄ A` (nunca `S` ni `R`) |
| `reversal` | administrador con doble aprobación | asiento inverso de una transacción **no ligada a reservas** |

### 4.3 «Gramática de asientos» (qué patrón de entradas es válido por tipo)
La base de datos validará, al confirmar, que cada transacción solo mueve las cuentas permitidas para su tipo. Esto limita lo que puede hacer una aplicación defectuosa o comprometida: por ejemplo, ningún tipo permite mover créditos de un jugador a otro, ni de `S` a una apuesta.

| Tipo | Entradas permitidas (todas del mismo jugador salvo `house`/`issuance`) |
|---|---|
| `signup_grant`, `daily_bonus`, `recovery_topup` | exactamente 2: `issuance −x`, `A +x`, con `x` = 10,000 / 1,000 / 5,000 |
| `bet_place` | exactamente 2: `A −x`, `R +x`, `x > 0` y reserva nueva |
| `bet_settle` | `R −x` (igual a la reserva abierta), `house +x`, y si hay premio `house −p`, `A +a_A`, `S +a_S` con `a_A + a_S = p` |
| `refund` | exactamente 2: `R −x`, `A +x` (igual a la reserva abierta) |
| `surplus_release` | exactamente 2: `S −x`, `A +x`, con `x > 0` |
| `admin_adjust` | `issuance ∓x`, `A ±x` |
| `reversal` | el opuesto exacto de las entradas del original |

(Los importes fijos de los tres primeros son parte de las reglas inmutables; cambiarlos exige una migración y tu autorización.)

## 5. Reservas y «apuestas futuras»
Una **reserva** es un compromiso de `R`. No necesita tabla mutable:
- Se **abre** con una transacción `bet_place` cuyo `reservation_id` (un `uuid` aportado por el motor de juego; en H3 será el `bet_id`) es único.
- Se **cierra** con una transacción `bet_settle` o `refund` con el mismo `reservation_id`; un índice único parcial impide cerrarla dos veces.
- Está **abierta** si existe su `bet_place` y no existe cierre.
- Invariante comprobable: `wallets.reserved = Σ importes de reservas abiertas` del jugador.
- «Apuestas abiertas» (condición de la recarga) = reservas abiertas. Cuando exista la tabla `bets` (H3) se referenciará con `reservation_id`.

Un proceso de H3 cancelará y reembolsará las reservas vencidas (`refund` con actor `system`).

## 6. Modelo de datos propuesto

### 6.1 Diagrama entidad-relación (ASCII)
```
users (H1) 1───1 wallets                       wallets.user_id = users.id
   │                                           (A, R, S derivados; version; net_worth)
   │ 1───3 ledger_accounts (player_*)          ledger_accounts.user_id
   │        └── ledger_accounts (house, issuance)  user_id NULL, una sola de cada tipo
   │
   └ 1───* ledger_transactions                 stream_id = users.id (monedero afectado)
            │  UNIQUE(stream_id, stream_seq)       cadena de hashes POR MONEDERO
            │  UNIQUE(stream_id, idempotency_key)
            │  UNIQUE(reservation_id) parcial (apertura) / parcial (cierre)
            │  UNIQUE(reverses_tx_id) parcial
            └ 1───N ledger_entries ──N───1 ledger_accounts   (suma de amount = 0)

users 1───* credit_grants (kind, claim_seq)  ── 1───1 ledger_transactions
audit_log (H1, sin cambios) ◄── 1 evento por transacción: entity_type='ledger_tx', entity_id=<tx>
approval_requests (H2-C) ── admin_adjust / reversal con doble aprobación
```

### 6.2 Tablas, restricciones e índices
Convenciones de H1: nombres de restricción con `pk_/uq_/ck_/fk_/ix_`, `timestamptz` UTC, `uuid`, migraciones con SQL en bloques. Los identificadores nuevos usan `uuidv7()` (PostgreSQL 18, ordenable por tiempo).

```sql
-- ILUSTRATIVO (no ejecutado). Migración propuesta 0003 (H2-B).

CREATE TABLE ledger_accounts (
    id          uuid        NOT NULL DEFAULT uuidv7(),
    kind        text        NOT NULL,
    user_id     uuid,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ledger_accounts PRIMARY KEY (id),
    CONSTRAINT fk_ledger_accounts_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT ck_ledger_accounts_kind_valido CHECK
        (kind IN ('player_available','player_reserved','player_surplus','house','issuance')),
    CONSTRAINT ck_ledger_accounts_dueno CHECK ((kind LIKE 'player\_%') = (user_id IS NOT NULL))
);
CREATE UNIQUE INDEX uq_ledger_accounts_jugador ON ledger_accounts (user_id, kind) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX uq_ledger_accounts_sistema ON ledger_accounts (kind) WHERE user_id IS NULL;
-- La migración siembra las dos cuentas de sistema (house, issuance).

CREATE TABLE wallets (
    user_id    uuid        NOT NULL,
    available  bigint      NOT NULL DEFAULT 0,
    reserved   bigint      NOT NULL DEFAULT 0,
    surplus    bigint      NOT NULL DEFAULT 0,
    version    bigint      NOT NULL DEFAULT 0,
    net_worth  bigint      GENERATED ALWAYS AS (available + reserved + surplus) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_wallets PRIMARY KEY (user_id),
    CONSTRAINT fk_wallets_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT ck_wallets_disponible_no_negativo CHECK (available >= 0),
    CONSTRAINT ck_wallets_reservado_no_negativo  CHECK (reserved  >= 0),
    CONSTRAINT ck_wallets_excedente_no_negativo  CHECK (surplus   >= 0),
    CONSTRAINT ck_wallets_tope_fondos_jugables   CHECK (available + reserved <= 1000000)
) WITH (fillfactor = 70);   -- deja sitio para actualizaciones en la misma página

CREATE TABLE ledger_transactions (
    id                  uuid        NOT NULL,                -- uuidv7 generado por la aplicación (entra en el hash)
    stream_id           uuid        NOT NULL,                -- jugador/monedero afectado
    stream_seq          bigint      NOT NULL,                -- = wallets.version tras la transacción
    type                text        NOT NULL,
    idempotency_key     text        NOT NULL,
    request_fingerprint bytea       NOT NULL,                -- SHA-256 de la operación solicitada
    reservation_id      uuid,
    reverses_tx_id      uuid,
    actor_type          text        NOT NULL,
    actor_id            text,
    after_available     bigint      NOT NULL,                -- saldos DECLARADOS por la aplicación y VERIFICADOS por la base
    after_reserved      bigint      NOT NULL,
    after_surplus       bigint      NOT NULL,
    result              jsonb       NOT NULL DEFAULT '{}',   -- resumen para devolver en un reintento
    created_at          timestamptz NOT NULL,                -- clock_timestamp() leído con el monedero bloqueado
    prev_hash           bytea       NOT NULL,
    hash                bytea       NOT NULL,
    CONSTRAINT pk_ledger_transactions PRIMARY KEY (id),
    CONSTRAINT fk_ledger_transactions_stream_id_users FOREIGN KEY (stream_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_ledger_transactions_reverses_tx_id_ledger_transactions
        FOREIGN KEY (reverses_tx_id) REFERENCES ledger_transactions (id),
    CONSTRAINT uq_ledger_transactions_secuencia   UNIQUE (stream_id, stream_seq),
    CONSTRAINT uq_ledger_transactions_idempotencia UNIQUE (stream_id, idempotency_key),
    CONSTRAINT ck_ledger_transactions_tipo CHECK (type IN
        ('signup_grant','daily_bonus','recovery_topup','bet_place','bet_settle','refund',
         'surplus_release','admin_adjust','reversal')),
    CONSTRAINT ck_ledger_transactions_actor CHECK (actor_type IN ('player','system','admin')),
    CONSTRAINT ck_ledger_transactions_seq_positiva CHECK (stream_seq >= 1),
    CONSTRAINT ck_ledger_transactions_clave_longitud CHECK (char_length(idempotency_key) BETWEEN 8 AND 80),
    CONSTRAINT ck_ledger_transactions_huella CHECK (octet_length(request_fingerprint) = 32),
    CONSTRAINT ck_ledger_transactions_reserva CHECK ((type IN ('bet_place','bet_settle','refund')) = (reservation_id IS NOT NULL)),
    CONSTRAINT ck_ledger_transactions_reversion CHECK ((type = 'reversal') = (reverses_tx_id IS NOT NULL)),
    CONSTRAINT ck_ledger_transactions_saldos_declarados CHECK
        (after_available >= 0 AND after_reserved >= 0 AND after_surplus >= 0 AND after_available + after_reserved <= 1000000)
);
CREATE UNIQUE INDEX uq_ledger_transactions_reserva_abre  ON ledger_transactions (reservation_id) WHERE type = 'bet_place';
CREATE UNIQUE INDEX uq_ledger_transactions_reserva_cierra ON ledger_transactions (reservation_id) WHERE type IN ('bet_settle','refund');
CREATE UNIQUE INDEX uq_ledger_transactions_reversion      ON ledger_transactions (reverses_tx_id) WHERE reverses_tx_id IS NOT NULL;
CREATE INDEX ix_ledger_transactions_tipo_fecha ON ledger_transactions (stream_id, type, created_at DESC);

CREATE TABLE ledger_entries (
    id          bigint   GENERATED ALWAYS AS IDENTITY,
    tx_id       uuid     NOT NULL,
    seq         smallint NOT NULL,
    account_id  uuid     NOT NULL,
    amount      bigint   NOT NULL,
    CONSTRAINT pk_ledger_entries PRIMARY KEY (id),
    CONSTRAINT fk_ledger_entries_tx_id_ledger_transactions FOREIGN KEY (tx_id) REFERENCES ledger_transactions (id),
    CONSTRAINT fk_ledger_entries_account_id_ledger_accounts FOREIGN KEY (account_id) REFERENCES ledger_accounts (id),
    CONSTRAINT uq_ledger_entries_orden UNIQUE (tx_id, seq),
    CONSTRAINT ck_ledger_entries_importe_no_cero CHECK (amount <> 0)
);
CREATE INDEX ix_ledger_entries_cuenta ON ledger_entries (account_id, id);

CREATE TABLE credit_grants (               -- migración 0004 (H2-C)
    user_id    uuid        NOT NULL,
    kind       text        NOT NULL,
    claim_seq  integer     NOT NULL,
    claimed_at timestamptz NOT NULL,
    ledger_tx_id uuid      NOT NULL,
    CONSTRAINT pk_credit_grants PRIMARY KEY (user_id, kind, claim_seq),
    CONSTRAINT fk_credit_grants_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_credit_grants_ledger_tx_id_ledger_transactions FOREIGN KEY (ledger_tx_id) REFERENCES ledger_transactions (id),
    CONSTRAINT uq_credit_grants_transaccion UNIQUE (ledger_tx_id),
    CONSTRAINT ck_credit_grants_tipo CHECK (kind IN ('signup_grant','daily_bonus','recovery_topup')),
    CONSTRAINT ck_credit_grants_seq CHECK (claim_seq >= 1)
);
CREATE INDEX ix_credit_grants_reciente ON credit_grants (user_id, kind, claimed_at DESC);
```

### 6.3 Notas sobre el modelo
- **`wallets` es una caché derivada**, no la fuente de verdad: se puede reconstruir íntegra desde `ledger_entries`.
- **`net_worth`** (columna generada almacenada) sirve a las clasificaciones. **No se indexa en H2**: indexarla impediría actualizaciones «HOT» y encarecería cada movimiento; las clasificaciones se calcularán por consulta o por instantánea periódica (H9).
- **`stream_seq = wallets.version`**: cada transacción sube la versión del monedero en 1 y toma ese número. Una secuencia sin huecos garantizada por un índice único y verificada en la conciliación.
- **Una transacción de ledger por transacción de PostgreSQL** (regla de diseño; la base la verifica con los saldos declarados).
- **Sin borrado de usuarios con billetera:** claves foráneas `RESTRICT`. Las cuentas se cierran (`status='closed'`).
- **Cuentas de sistema sin fila de saldo:** solo reciben inserciones, así no hay una «fila caliente» (`08` §6). Su saldo se obtiene por agregación (§12).
- Valores de las constantes (1,000,000; 10,000; 1,000; 5,000; 12 h; 3 en 7 días) viven en un único módulo de Python y en la migración; una prueba compara ambos para evitar derivas.

## 7. Operaciones (algoritmos con el orden de bloqueo)

### 7.1 Preludio común (toda operación que mueve créditos)
```
BEGIN (READ COMMITTED; lock_timeout 5 s, statement_timeout 15 s: ya definidos para vc_app)
 1. SELECT … FROM wallets WHERE user_id = :u FOR NO KEY UPDATE      -- único bloqueo de saldo
 2. Verificar estado de la cuenta (activa) y permisos (el user_id sale de la sesión, nunca del cuerpo)
 3. now := clock_timestamp()                                        -- hora de la base de datos, con el bloqueo ya tomado
 4. Buscar (stream_id, idempotency_key):
      existe y huella igual   → devolver el resultado original (replayed=true); FIN sin efectos
      existe y huella distinta → error idempotency_conflict; FIN
 5. Evaluar reglas con los valores bloqueados (nunca con caché ni datos del cliente)
 6. Construir asiento y saldos declarados; calcular hash (SHA-256 sobre prev_hash + contenido canónico)
 7. INSERT cabecera (ledger_transactions)
 8. INSERT de TODAS las entradas en UNA sola sentencia (el disparador deriva los saldos una vez)
 9. audit.append(stream "wallet:<user>", evento de la operación)    -- misma transacción
10. COMMIT → comprueban las restricciones diferidas: suma cero, saldos declarados = saldos reales,
             gramática del tipo, mismo jugador. Si algo falla, todo se revierte.
```
`FOR NO KEY UPDATE` (y no `FOR UPDATE`) evita bloquear las comprobaciones de claves foráneas de otras tablas que apunten al monedero.

### 7.2 Saldo inicial (`signup_grant`)
Precondición: correo verificado (D-07) y cuenta activa. `wallet_open(user)` crea las tres cuentas y el monedero (idempotente). Asiento: `issuance −10,000`, `A +10,000`. Clave derivada `signup:<user_id>`; `credit_grants(…, 'signup_grant', 1)` único. Una cuenta nunca recibe dos saldos iniciales.

### 7.3 Bono diario y recarga
**Bono (`daily_bonus`):** `holgura = 1,000,000 − (A+R) ≥ 1,000` y `now − último claimed_at ≥ 24 h` (o primer cobro). Si no hay holgura: **respuesta de rechazo, sin transacción, sin fila en `credit_grants`, sin gastar enfriamiento** (D-20c). Un bono parcial no existe: es 1,000 o nada. Asiento `issuance −1,000`, `A +1,000`; `claim_seq = máx + 1`.

**Recarga (`recovery_topup`):** `A = 0`, `R = 0`, `S = 0`, **sin reservas abiertas**, `now − última recarga ≥ 12 h` y menos de 3 recargas con `claimed_at > now − 7 días`. Asiento `issuance −5,000`, `A +5,000`. Con cualquier excedente o reserva no hay recarga (D-20d).

### 7.4 Apuesta, liquidación y reembolso
- **`bet_place(x)`:** requiere `A ≥ x` (solo `A`; `S` jamás). `A −x`, `R +x`. `W = A+R` no cambia. Reserva nueva `reservation_id`.
- **`bet_settle(reserva, premio p)`:** `p` lo calcula el servidor (nunca el cliente). Con la reserva abierta de importe `x`:
  `holgura = 1,000,000 − (A + R − x)` (se calcula **después** de liberar la reserva);
  `a_A = min(p, holgura)`, `a_S = p − a_A`.
  Entradas: `R −x`, `house +x` y, si `p > 0`: `house −p`, `A +a_A`, y `S +a_S` si `a_S > 0`.
  Si `p = 0` (pérdida) solo `R −x`, `house +x`.
- **`refund(reserva)`:** `R −x`, `A +x`; `W` no cambia, no puede desbordar.

### 7.5 Liberación de excedente (`surplus_release`)
`x = min(S, 1,000,000 − (A+R))`. Si `x = 0` → rechazo sin transacción. Si `x > 0` → `S −x`, `A +x`. Sin parámetro de importe. `Idempotency-Key` obligatoria. Una sola transacción de base de datos (bloqueo, cálculo, asiento, saldo derivado, evento de auditoría). Dos solicitudes con claves distintas son dos liberaciones, cada una acotada por lo que hay en ese momento; ninguna supera `S` ni el tope.

### 7.6 Ajuste administrativo y reversión
- **`admin_adjust(±x)`:** solo con solicitud aprobada por **otro** administrador con MFA reciente (H2-10). `+x`: `issuance −x`, `A +x` (exige holgura ≥ x). `−x`: `issuance +x`, `A −x` (exige `A ≥ x`). Nunca toca `R` ni `S`.
- **`reversal(tx)`:** asiento inverso exacto de una transacción **no ligada a reservas**. Está sujeto a las mismas restricciones (si el jugador ya gastó el dinero, se rechaza y se corrige con un `admin_adjust` aprobado). Cada transacción se revierte a lo sumo una vez. Un error en una apuesta liquidada se corrige con `admin_adjust` (nunca reabriendo reservas): pregunta P-6.

## 8. Ejemplos numéricos concretos (coherentes con las reglas aprobadas)
Juego de ejemplo: Dados, apuesta 10–1,000, RTP 99 %. Con `p = 50 %` el premio total de una apuesta de 100 es `floor(100 × 0.99 / 0.5) = 198` (ganancia neta 98).

**Jugador P** (estado tras cada paso: `A`, `R`, `S`; patrimonio `A+R+S`):

| # | Operación | Entradas (suman 0) | A | R | S | Patrimonio |
|---|---|---|---|---|---|---|
| 1 | **Saldo inicial** (`signup_grant`) | `issuance −10,000`, `A +10,000` | 10,000 | 0 | 0 | 10,000 |
| 2 | **Apuesta + reserva** 100 (`bet_place`) | `A −100`, `R +100` | 9,900 | 100 | 0 | 10,000 |
| 3 | **Liquidación con premio** 198 (`bet_settle`) · holgura = 1,000,000 − 9,900 = 990,100 → `a_A=198`, `a_S=0` | `R −100`, `house +100`, `house −198`, `A +198` | 10,098 | 0 | 0 | 10,098 (= 10,000 + 98 ✔) |
| 4 | **Apuesta** 100 | `A −100`, `R +100` | 9,998 | 100 | 0 | 10,098 |
| 5 | **Pérdida** (`bet_settle`, premio 0) | `R −100`, `house +100` | 9,998 | 0 | 0 | 9,998 (= 10,098 − 100 ✔) |
| 6 | **Bono diario** (holgura 990,002 ≥ 1,000) | `issuance −1,000`, `A +1,000` | 10,998 | 0 | 0 | 10,998 |

**Jugador Q** (sin créditos, sin reservas abiertas, sin excedente):

| # | Operación | Resultado |
|---|---|---|
| 7 | **Recarga** (`recovery_topup`) | `issuance −5,000`, `A +5,000` → `A=5,000` |
| 8 | Segunda recarga a las 5 h | Rechazada (enfriamiento de 12 h); sin transacción |
| 9 | Cuarta recarga dentro de 7 días móviles (con tres previas) | Rechazada; sin transacción |
| 10 | Recarga con `S > 0` o con una reserva abierta | Rechazada |

**Jugador T** (caso de desbordamiento de `08` §4, con un juego hipotético que admite apuestas de 100,000): `A = 900,000`, `R = 100,000`, `S = 0`; premio 300,000:

| # | Operación | Entradas | A | R | S |
|---|---|---|---|---|---|
| 11 | **Premio con desbordamiento** (`bet_settle`, `x=100,000`, `p=300,000`): holgura = 1,000,000 − 900,000 = 100,000 → `a_A=100,000`, `a_S=200,000` | `R −100,000`, `house +100,000`, `house −300,000`, `A +100,000`, `S +200,000` | 1,000,000 | 0 | 200,000 |
| 12 | Apuesta de 1,000 (máximo de Dados) | `A −1,000`, `R +1,000` | 999,000 | 1,000 | 200,000 |
| 13 | Pérdida | `R −1,000`, `house +1,000` | 999,000 | 0 | 200,000 |
| 14 | **Liberación**: `min(200,000, 1,000,000 − 999,000 = 1,000) = 1,000` (`surplus_release`) | `S −1,000`, `A +1,000` | 1,000,000 | 0 | 199,000 |
| 15 | Otra liberación inmediata: holgura 0 | Rechazada sin transacción | 1,000,000 | 0 | 199,000 |
| 16 | **Reversión** de una operación incorrecta: se detectó que un bono de 1,000 se acreditó por error de operador (tx `X`) → `reversal` de `X` con aprobación doble | `issuance +1,000`, `A −1,000` (si `A ≥ 1,000`; si no, se rechaza y se corrige con `admin_adjust` aprobado) | — | — | — |

Todas las transacciones suman cero y nunca se edita una fila previa: la corrección (paso 16) es un movimiento nuevo que referencia al original.

## 9. Idempotencia
- **Clave:** `Idempotency-Key` (8–80 caracteres, alfanuméricos y `-_:.`) para toda operación iniciada por el jugador o el administrador; para operaciones del sistema la clave se **deriva** (`signup:<user>`, `settle:<reservation>`, `refund:<reservation>`, `bonus:<user>:<claim_seq>`). Alcance: por monedero (`UNIQUE (stream_id, idempotency_key)`).
- **Huella (`request_fingerprint`):** SHA-256 de la operación canónica (tipo, importes solicitados, referencias). Misma clave + misma huella → **se devuelve el resultado original** (reconstruido desde la transacción guardada, marcado `replayed`); misma clave + distinta huella → `idempotency_conflict` sin efectos.
- **Retención:** permanente (viven con el ledger inmutable).
- **Rechazos** (p. ej. liberación con `x = 0`) no crean transacción y por tanto no ocupan la clave: un reintento vuelve a evaluarse con el estado actual (resultado correcto, sin efectos duplicados).
- La búsqueda de la clave ocurre **después** de tomar el bloqueo del monedero (§7.1): dos solicitudes simultáneas con la misma clave se serializan y la segunda encuentra la transacción de la primera. El índice único es la barrera final.

## 10. Concurrencia: mecanismos de PostgreSQL
| Amenaza | Mecanismo |
|---|---|
| Dos operaciones leen el mismo saldo | `SELECT … FOR NO KEY UPDATE` sobre la fila del monedero: una sola operación a la vez **por jugador**; en `READ COMMITTED` la segunda relee la versión confirmada y calcula con valores actuales. No se necesita `SERIALIZABLE` |
| Operaciones de jugadores distintos | No se bloquean entre sí (cada una toca un solo monedero) |
| Doble ejecución de la misma solicitud | `UNIQUE (stream_id, idempotency_key)` + búsqueda tras el bloqueo |
| Doble cierre/apertura de una reserva | Índices únicos parciales sobre `reservation_id` |
| Doble reversión | Índice único parcial sobre `reverses_tx_id` |
| Doble cobro de bono/recarga | `credit_grants` con `claim_seq` único + comprobación de hora bajo bloqueo |
| Superar el tope o saldo negativo por un error | `CHECK` en `wallets` (la transacción aborta) |
| Saldo y ledger divergentes | Disparador de derivación + restricción diferida «saldos declarados = saldos reales» (ADR-0001) |
| Transacción colgada | `lock_timeout 5 s`, `statement_timeout 15 s`, `idle_in_transaction_session_timeout 30 s` (ya configurados para `vc_app`) |
| Interbloqueo | Cada transacción bloquea **un solo** monedero y luego el flujo de auditoría **de ese mismo monedero**; nadie toma esos dos recursos en orden inverso. Las operaciones multi-jugador se dividen en una transacción por jugador (`08` §6). El único otro espera posible (índice único de `reservation_id` repetido entre jugadores) no forma ciclo |
| Reserva abierta «fantasma» al evaluar la recarga | Imposible: abrir o cerrar reservas exige el bloqueo del mismo monedero |
| Fallo recuperable (`40P01` interbloqueo, `55P03` espera de bloqueo) | La aplicación reintenta **con la misma clave** un número acotado de veces (seguro por idempotencia) y, si no, responde 503 reintentable |

Los monederos del mismo jugador se serializan: sus solicitudes paralelas se ejecutan de una en una. Es aceptable (los saldos son por jugador) y es la propiedad que da seguridad al cálculo de la holgura.

## 11. Seguridad y permisos de base de datos

### 11.1 Roles (extiende los de H1; el principio es el mismo)
| Rol | Ledger y monedero |
|---|---|
| `vc_app` (aplicación) | `SELECT`+`INSERT` en `ledger_transactions` y `ledger_entries`; `SELECT` en `wallets` y `ledger_accounts`; `SELECT`+`INSERT` en `credit_grants`. **Sin `UPDATE`/`DELETE`/`TRUNCATE`** en nada del ledger. **Sin `INSERT`/`UPDATE` en `wallets`** (el monedero lo cambia solo el disparador y `wallet_open`) |
| `vc_ledger_definer` (nuevo, sin inicio de sesión) | Dueño de las funciones `SECURITY DEFINER`; único con `UPDATE` sobre las columnas de saldo de `wallets` y `INSERT` en `wallets`/`ledger_accounts` (solo vía esas funciones) |
| `vc_readonly` | `SELECT` en las tablas del ledger y `wallets` (no contienen secretos) |
| `vc_maintenance` (purga de H1) | **Sin acceso** al ledger ni al monedero (se prueba) |
| `vc_migrator` | Dueño del esquema; los disparadores de inmutabilidad también le impiden `UPDATE/DELETE/TRUNCATE` sobre el ledger |
| superusuario de PostgreSQL | No se puede impedir manipular el ledger: se **detecta** (cadena de hashes, puntos de control, conciliación, respaldos) y no entra por red (`pg_hba`, H0) |

Detalle importante de H1: los privilegios por defecto del migrador conceden `SELECT, INSERT` a `vc_app` sobre **toda tabla nueva**; las migraciones de H2 deben `REVOKE` explícito donde no corresponda (`INSERT` en `wallets` y `ledger_accounts`) y una prueba compara las ACL reales con las esperadas.

### 11.2 Funciones `SECURITY DEFINER`
Solo las estrictamente necesarias (`wallet_open`, derivación de saldos), con `SET search_path = ''`, nombres calificados, `REVOKE EXECUTE … FROM PUBLIC` y `GRANT` solo a quien corresponde. Ninguna acepta importes arbitrarios del cliente.

### 11.3 Qué NO se puede garantizar (honestidad)
Una aplicación comprometida con las credenciales de `vc_app` **podría insertar asientos balanceados y válidos** dentro de la gramática de §4.3 (p. ej. una recarga). La gramática, los límites en la base (`claim_seq`, `CHECK`), la cadena de hashes, la conciliación y la auditoría reducen el daño y lo hacen detectable, pero no sustituyen la seguridad de la aplicación ni de sus credenciales. Los límites de tiempo de bonos y recargas son hoy de aplicación (con conciliación); moverlos a la base es una mejora posible (pregunta P-9).

### 11.4 Consecuencias operativas
- Usuarios con billetera **no se borran**; se cierran. La limpieza de E2E (`DELETE FROM users WHERE email LIKE 'e2e.%'`) deberá cambiarse en H2.
- La limpieza entre pruebas (`TRUNCATE`) **no puede incluir** el ledger (inmutable, igual que `audit_log`): las pruebas usan usuarios nuevos y la identidad global se comprueba sobre todo el conjunto. Las pruebas de manipulación usan al dueño del esquema para desactivar y reactivar el disparador dentro de la prueba.
- Alembic no gestiona disparadores: se escriben en SQL dentro de la migración (patrón ya usado en `0001`/`0002`).

## 12. Auditoría
### 12.1 Integración
Cada transacción del ledger tiene **exactamente un** evento de auditoría, escrito en la **misma transacción de PostgreSQL** (`audit.append` ya se llama dentro de la transacción de la acción). Si falla cualquiera de los dos, se revierte todo.

| Aspecto | Diseño |
|---|---|
| Flujo | `wallet:<user_id>` (cadena propia por monedero, separada de `user:<id>` que usa autenticación). Evita competir por el bloqueo de auditoría con el inicio de sesión (pregunta P-8) |
| Vínculo | `entity_type='ledger_tx'`, `entity_id=<tx id>`, `data.ledger_tx_id`, `data.type` (en el hash). Sin cambiar `audit_log` |
| Comprobación de «uno a uno» | Prueba de integración y conciliación: `count(ledger_transactions) = count(audit_log WHERE entity_type='ledger_tx')`, por monedero y global; una restricción diferida es posible con un índice parcial (P-2) |
| Eventos de dinero (uno por transacción) | `wallet.signup_grant`, `wallet.daily_bonus`, `wallet.recovery_topup`, `wallet.bet_place`, `wallet.bet_settle`, `wallet.refund`, `wallet.surplus_release`, `wallet.admin_adjust`, `wallet.reversal` |
| Eventos sin dinero (transacción propia, tras el rechazo) | `wallet.opened`, `wallet.idempotency_conflict`, `wallet.release_rejected`, `wallet.bonus_rejected`, `wallet.recharge_rejected` (con el motivo), `wallet.adjust_requested/approved/denied`, acceso administrativo a una billetera ajena |
| Datos conservados | `ledger_tx_id`, tipo, importes por cuenta (no el contenido de la sesión), saldos antes/después (`A`,`R`,`S`), `reservation_id`, `idempotency_key`, actor y, en administración, solicitante y aprobador. Nunca contraseñas, tokens ni cookies |
| Inmutabilidad | `audit_log` ya rechaza `UPDATE/DELETE/TRUNCATE` (disparadores de H1); el ledger recibe los mismos. Los registros históricos no se tocan |
| Puntos de control | Las cabezas de las cadenas del ledger se incluirán en los puntos de control periódicos (cambio mínimo en `audit/service.py`, a autorizar en H2-D; P-10) |

### 12.2 Cómo se investiga una discrepancia
1. `verify-ledger` (H2-D): recorre la cadena de hashes de cada monedero y la compara con los puntos de control. Distingue «hueco», «enlace roto» y «contenido alterado».
2. Reconstrucción: recalcula `A`, `R`, `S` desde `ledger_entries` y compara con `wallets` (`SQL` de §12.3).
3. Cruce con la auditoría: transacciones sin evento y eventos sin transacción.
4. Reservas: `wallets.reserved` = suma de reservas abiertas.
5. Identidad global y límites de grants.
6. Si el ledger es correcto y `wallets` no: se reconstruye `wallets` **desde el ledger** (operación administrativa con auditoría). Si el ledger es incorrecto: se restaura del respaldo verificado y se corrigen los hechos con movimientos compensatorios; nunca se edita un movimiento.

### 12.3 SQL ilustrativo (no ejecutado)
```sql
-- Saldos de un jugador reconstruidos desde el ledger
SELECT a.kind, COALESCE(sum(e.amount), 0) AS saldo
  FROM ledger_accounts a LEFT JOIN ledger_entries e ON e.account_id = a.id
 WHERE a.user_id = :u GROUP BY a.kind;

-- Monederos que no concilian
SELECT w.user_id FROM wallets w
  JOIN LATERAL (SELECT sum(e.amount) FILTER (WHERE a.kind='player_available') AS a,
                       sum(e.amount) FILTER (WHERE a.kind='player_reserved')  AS r,
                       sum(e.amount) FILTER (WHERE a.kind='player_surplus')   AS s
                  FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.account_id
                 WHERE a.user_id = w.user_id) l ON true
 WHERE (w.available, w.reserved, w.surplus) IS DISTINCT FROM (COALESCE(l.a,0), COALESCE(l.r,0), COALESCE(l.s,0));

-- Identidad global: debe devolver 0 (se ejecuta en una instantánea REPEATABLE READ de solo lectura)
SELECT COALESCE(sum(amount), 0) FROM ledger_entries;

-- Transacciones sin evento de auditoría
SELECT t.id FROM ledger_transactions t
 WHERE NOT EXISTS (SELECT 1 FROM audit_log l WHERE l.entity_type = 'ledger_tx' AND l.entity_id = t.id::text);
```
Escala: la agregación completa es suficiente en local; H10 la optimizará (sumas por día cerrado, sin depender del orden de `id`, que no es el orden de confirmación).

### 12.4 Respaldo y restauración (H2-9)
Respaldo lógico con `pg_dump` del esquema y los datos; restauración en una base temporal y **verificación obligatoria** (cadenas, conciliación, identidad global) antes de darla por buena. Procedimiento en `ops/scripts` (H2-D). Redis no contiene saldos.

## 13. Migraciones propuestas (no ejecutadas)
| Migración | Sub-hito | Contenido |
|---|---|---|
| `0003_ledger_base` | H2-B | Comprobación del rol `vc_ledger_definer` (creado por un script de aprovisionamiento como `provision-maintenance-role.ps1`); tablas `ledger_accounts`, `wallets`, `ledger_transactions`, `ledger_entries`; cuentas de sistema; funciones y disparadores (inmutabilidad, derivación, restricción diferida de cuadre); permisos; `wallet_open`. `downgrade` **se niega** a borrar un ledger con datos |
| `0004_operaciones_billetera` | H2-C | `credit_grants`, `approval_requests`, gramática por tipo, índices adicionales y permisos RBAC nuevos (`wallet.read_any`, `wallet.adjust_request`, `wallet.adjust_approve`) |
| `0005_conciliacion` | H2-D | Vistas/funciones de conciliación de solo lectura; (opcional, con tu OK) índice parcial en `audit_log` |

## 14. API propuesta (no implementada)
Todas bajo `/api/v1`, con sesión, CSRF, límite de intentos por usuario y operación, `user_id` siempre de la sesión.

| Método y ruta | Descripción |
|---|---|
| `GET /wallet` | `A`, `R`, `S`, patrimonio, holgura, `puede_liberar`, estado de bono y recarga (elegibilidad, próxima fecha, restantes de la semana) |
| `GET /wallet/transactions?cursor=` | Historial paginado por `stream_seq` (solo el propio) |
| `POST /wallet/bonus`, `POST /wallet/recharge`, `POST /wallet/release` | Requieren `Idempotency-Key`; sin importes en el cuerpo |
| `POST /admin/wallet/adjustments` y `…/{id}/approve` | Doble aprobación, MFA reciente (H2-C; interfaz en H8) |
| Interno (no HTTP) `reserve / settle / refund` | Solo desde `game_engine` (H3); `import-linter` impedirá que un juego importe `wallet` |

Errores previstos: `400 idempotency_key_required`, `409 bonus_cooldown`, `409 bonus_no_headroom`, `409 recharge_not_eligible`, `409 nothing_to_release`, `422 idempotency_conflict`, `503 wallet_busy` (reintentable).

## 15. Plan por sub-hitos (resumen; criterios en `16`)
| Sub-hito | Contenido |
|---|---|
| **H2-B · Fundamentos del ledger** | Migración 0003, roles, inmutabilidad, derivación de saldos, cuadre diferido, `wallet_open`, saldo inicial, cadena de hashes, vínculo de auditoría, pruebas de base de datos y de permisos |
| **H2-C · Operaciones económicas** | Bono, recarga, reserva/liquidación/reembolso con desbordamiento, liberación, ajuste y reversión con doble aprobación, endpoints, idempotencia extremo a extremo, pruebas de reglas |
| **H2-D · Verificación y cierre** | Campaña de concurrencia y propiedades, conciliación y `verify-ledger`, respaldo y restauración, clasificaciones, ASVS, informe H2 |

## 16. Riesgos pendientes
| ID | Riesgo | Respuesta |
|---|---|---|
| W-1 | Lógica en PL/pgSQL (disparadores) más difícil de depurar | Funciones cortas, pruebas contra PostgreSQL real, comparación declarado/derivado |
| W-2 | `SECURITY DEFINER` mal configurado (búsqueda de rutas, permisos) | `search_path=''`, `REVOKE … FROM PUBLIC`, prueba de ACL |
| W-3 | Una aplicación comprometida postea asientos válidos | §11.3; gramática, límites y conciliación; seguridad de credenciales |
| W-4 | Orden de confirmación ≠ orden de `id`: sumas incrementales ingenuas fallarían | Agregación completa o por día cerrado; nunca por marca de agua de `id` |
| W-5 | Reloj del servidor con saltos | Se usa la hora de PostgreSQL; un salto hacia atrás solo puede **rechazar** (nunca conceder) un bono; conciliación detecta no monotonía |
| W-6 | Reversión imposible si el jugador ya gastó | Rechazo y `admin_adjust` aprobado; política explícita (P-6) |
| W-7 | Crecimiento del número de flujos de auditoría (uno por monedero) | `verify_all` actual recorre todos; se paginará en H10 |
| W-8 | Estado obsoleto del ORM tras el disparador | El monedero se lee con Core/`populate_existing` y el modelo es de solo lectura (sin `UPDATE`: fallaría de forma visible) |
| W-9 | Cambiar el tope exige migración | Es lo deseado (regla inmutable); prueba de coincidencia constante↔`CHECK` |
| W-10 | Pruebas de concurrencia que pasan por casualidad | Coreografías deterministas, repeticiones y «pruebas de las pruebas» (ver `16` §3) |

## 17. Preguntas pendientes para ti
| ID | Pregunta | Recomendación |
|---|---|---|
| P-1 | ¿Aprobar la alternativa B′ (disparador por sentencia + saldos declarados) para C-3? | Sí (ADR-0001). Alternativas: A (más simple, menos protección) o C |
| P-2 | ¿Autorizas un índice parcial sobre `audit_log` para la restricción «uno a uno»? | Sí, en `0005`; si no, solo conciliación |
| P-3 | ¿El saldo inicial se concede al **verificar el correo** o al registrarse? | Al verificar (evita créditos a cuentas sin dueño; D-07) |
| P-4 | ¿El primer bono se puede cobrar **de inmediato** tras el alta? | Sí (no hay cobro previo; «24 h desde el último cobro») |
| P-5 | ¿Tienen billetera los administradores y las cuentas de bots? | Administradores que juegan: sí, con las mismas reglas. Bots (H7): billetera sin bonos reales ni clasificación |
| P-6 | ¿Las apuestas ya liquidadas se corrigen solo con `admin_adjust` aprobado? | Sí |
| P-7 | ¿Semana móvil de 7×24 h (no calendario) para las 3 recargas? | Sí, según tu mensaje |
| P-8 | ¿Flujo de auditoría propio `wallet:<id>`? | Sí |
| P-9 | ¿Mover los límites de tiempo de bonos/recargas también a la base (defensa en profundidad)? | Posterior a H2-C, si lo quieres |
| P-10 | ¿Autorizas incluir las cabezas del ledger en los puntos de control de auditoría (cambio mínimo en H1)? | Sí, en H2-D |
| P-11 | ¿Retención permanente de claves de idempotencia? | Sí |
| P-12 | ¿Plazo de vencimiento de reservas abiertas (para H3)? | Definirlo en H3 con el juego |
