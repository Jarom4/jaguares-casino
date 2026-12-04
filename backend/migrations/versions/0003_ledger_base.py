"""H2-B: ledger de doble entrada, monederos derivados (C-3, alternativa B') y sus defensas en PostgreSQL.

Revision ID: 0003_ledger_base
Revises: 0002_webauthn_mant

Resumen del diseno (docs/15 y docs/adr/ADR-0001):
- Las tablas del ledger son inmutables (disparadores) y la aplicacion solo puede SELECT/INSERT.
- `wallets` NO se actualiza desde la aplicacion: un disparador POR SENTENCIA sobre `ledger_entries` (funcion
  SECURITY DEFINER del rol sin login `vc_ledger_definer`) deriva los saldos una vez por transaccion.
- La cabecera declara los saldos resultantes y una restriccion DIFERIDA comprueba, al confirmar: suma cero, saldos
  declarados = derivados, cuentas del mismo jugador, evento de auditoria 1:1 y la "gramatica" del tipo.
"""

from alembic import op
from sqlalchemy import text

revision = "0003_ledger_base"
down_revision = "0002_webauthn_mant"
branch_labels = None
depends_on = None

# --- 0. Requisitos previos -------------------------------------------------------------------------------------
PRECHECK = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_ledger_definer') THEN
        RAISE EXCEPTION 'Falta el rol vc_ledger_definer: ejecuta ops/scripts/provision-ledger-role.ps1 antes de migrar';
    END IF;
    IF NOT pg_has_role(current_user, 'vc_ledger_definer', 'SET') THEN
        RAISE EXCEPTION 'El migrador no puede asumir vc_ledger_definer: ejecuta ops/scripts/provision-ledger-role.ps1';
    END IF;
END
$$;
"""

# --- 1. Tablas -------------------------------------------------------------------------------------------------
TABLES = """
CREATE TABLE ledger_accounts (
    id uuid NOT NULL DEFAULT uuidv7(),
    kind text NOT NULL,
    user_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ledger_accounts PRIMARY KEY (id),
    CONSTRAINT fk_ledger_accounts_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT ck_ledger_accounts_kind_valido CHECK (kind IN
        ('player_available','player_reserved','player_surplus','house','issuance','bot_house','bot_issuance')),
    CONSTRAINT ck_ledger_accounts_dueno CHECK ((kind LIKE 'player\\_%') = (user_id IS NOT NULL))
);
CREATE UNIQUE INDEX uq_ledger_accounts_jugador ON ledger_accounts (user_id, kind) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX uq_ledger_accounts_sistema ON ledger_accounts (kind) WHERE user_id IS NULL;
INSERT INTO ledger_accounts (kind) VALUES ('house'), ('issuance'), ('bot_house'), ('bot_issuance');

CREATE TABLE wallets (
    user_id uuid NOT NULL,
    kind text NOT NULL DEFAULT 'player',
    available bigint NOT NULL DEFAULT 0,
    reserved bigint NOT NULL DEFAULT 0,
    surplus bigint NOT NULL DEFAULT 0,
    version bigint NOT NULL DEFAULT 0,
    net_worth bigint GENERATED ALWAYS AS (available + reserved + surplus) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_wallets PRIMARY KEY (user_id),
    CONSTRAINT fk_wallets_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT ck_wallets_tipo_valido CHECK (kind IN ('player','sim_bot')),
    CONSTRAINT ck_wallets_disponible_no_negativo CHECK (available >= 0),
    CONSTRAINT ck_wallets_reservado_no_negativo CHECK (reserved >= 0),
    CONSTRAINT ck_wallets_excedente_no_negativo CHECK (surplus >= 0),
    CONSTRAINT ck_wallets_version_no_negativa CHECK (version >= 0),
    CONSTRAINT ck_wallets_tope_fondos_jugables CHECK (available + reserved <= 1000000)
) WITH (fillfactor = 70);

CREATE TABLE ledger_transactions (
    id uuid NOT NULL,
    txid xid8 NOT NULL DEFAULT pg_current_xact_id(),
    stream_id uuid NOT NULL,
    stream_seq bigint NOT NULL,
    type text NOT NULL,
    idempotency_key text NOT NULL,
    request_fingerprint bytea NOT NULL,
    reservation_id uuid,
    reverses_tx_id uuid,
    actor_type text NOT NULL,
    actor_id text,
    after_available bigint NOT NULL,
    after_reserved bigint NOT NULL,
    after_surplus bigint NOT NULL,
    result jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL,
    prev_hash bytea NOT NULL,
    hash bytea NOT NULL,
    CONSTRAINT pk_ledger_transactions PRIMARY KEY (id),
    CONSTRAINT fk_ledger_transactions_stream_id_users FOREIGN KEY (stream_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_ledger_transactions_reverses_tx_id_ledger_transactions
        FOREIGN KEY (reverses_tx_id) REFERENCES ledger_transactions (id),
    CONSTRAINT uq_ledger_transactions_txid UNIQUE (txid),
    CONSTRAINT uq_ledger_transactions_secuencia UNIQUE (stream_id, stream_seq),
    CONSTRAINT uq_ledger_transactions_idempotencia UNIQUE (stream_id, idempotency_key),
    CONSTRAINT ck_ledger_transactions_tipo CHECK (type IN
        ('signup_grant','daily_bonus','recovery_topup','bet_place','bet_settle','refund',
         'surplus_release','admin_adjust','reversal')),
    CONSTRAINT ck_ledger_transactions_actor CHECK (actor_type IN ('player','system','admin')),
    CONSTRAINT ck_ledger_transactions_seq_positiva CHECK (stream_seq >= 1),
    CONSTRAINT ck_ledger_transactions_clave_longitud CHECK (char_length(idempotency_key) BETWEEN 8 AND 80),
    CONSTRAINT ck_ledger_transactions_huella CHECK (octet_length(request_fingerprint) = 32),
    CONSTRAINT ck_ledger_transactions_hashes CHECK (octet_length(prev_hash) = 32 AND octet_length(hash) = 32),
    CONSTRAINT ck_ledger_transactions_reserva CHECK
        ((type IN ('bet_place','bet_settle','refund')) = (reservation_id IS NOT NULL)),
    CONSTRAINT ck_ledger_transactions_reversion CHECK ((type = 'reversal') = (reverses_tx_id IS NOT NULL)),
    CONSTRAINT ck_ledger_transactions_saldos_declarados CHECK
        (after_available >= 0 AND after_reserved >= 0 AND after_surplus >= 0
         AND after_available + after_reserved <= 1000000)
);
CREATE UNIQUE INDEX uq_ledger_transactions_saldo_inicial ON ledger_transactions (stream_id) WHERE type = 'signup_grant';
CREATE UNIQUE INDEX uq_ledger_transactions_reserva_abre ON ledger_transactions (reservation_id) WHERE type = 'bet_place';
CREATE UNIQUE INDEX uq_ledger_transactions_reserva_cierra
    ON ledger_transactions (reservation_id) WHERE type IN ('bet_settle','refund');
CREATE UNIQUE INDEX uq_ledger_transactions_reversion ON ledger_transactions (reverses_tx_id) WHERE reverses_tx_id IS NOT NULL;
CREATE INDEX ix_ledger_transactions_tipo_fecha ON ledger_transactions (stream_id, type, created_at DESC);

CREATE TABLE ledger_entries (
    id bigint GENERATED ALWAYS AS IDENTITY,
    tx_id uuid NOT NULL,
    seq smallint NOT NULL,
    account_id uuid NOT NULL,
    amount bigint NOT NULL,
    CONSTRAINT pk_ledger_entries PRIMARY KEY (id),
    CONSTRAINT fk_ledger_entries_tx_id_ledger_transactions FOREIGN KEY (tx_id) REFERENCES ledger_transactions (id),
    CONSTRAINT fk_ledger_entries_account_id_ledger_accounts FOREIGN KEY (account_id) REFERENCES ledger_accounts (id),
    CONSTRAINT uq_ledger_entries_orden UNIQUE (tx_id, seq),
    CONSTRAINT ck_ledger_entries_importe_no_cero CHECK (amount <> 0),
    CONSTRAINT ck_ledger_entries_seq_positiva CHECK (seq >= 1)
);
CREATE INDEX ix_ledger_entries_cuenta ON ledger_entries (account_id, id);

-- Mejora demostrable (evaluada en H2-B): unicidad y busqueda 1:1 del evento de auditoria de cada transaccion.
-- Solo crea un indice; no modifica ninguna fila existente de audit_log.
CREATE UNIQUE INDEX uq_audit_log_ledger_tx ON audit_log (entity_id) WHERE entity_type = 'ledger_tx';
"""

# --- 2. Permisos de tablas -------------------------------------------------------------------------------------
GRANTS = """
-- Los privilegios por defecto del migrador dan SELECT/INSERT a vc_app sobre toda tabla nueva: se retiran y se
-- conceden solo los necesarios.
REVOKE ALL ON ledger_accounts, ledger_transactions, ledger_entries, wallets FROM PUBLIC, vc_app, vc_readonly;
GRANT SELECT, INSERT ON ledger_transactions, ledger_entries TO vc_app;
GRANT SELECT ON ledger_accounts, wallets TO vc_app;
-- SELECT ... FOR NO KEY UPDATE exige privilegio UPDATE sobre al menos una columna. Se concede UNA columna inocua
-- (updated_at) solo para poder bloquear el monedero; cualquier UPDATE real lo rechaza el disparador wallets_guard.
GRANT UPDATE (updated_at) ON wallets TO vc_app;
GRANT SELECT ON ledger_accounts, ledger_transactions, ledger_entries, wallets TO vc_readonly;
-- vc_maintenance (purga de H1) no tiene ningun acceso al ledger (ya no hereda nada: no se concede).

GRANT USAGE ON SCHEMA public TO vc_ledger_definer;
GRANT SELECT, INSERT ON ledger_accounts TO vc_ledger_definer;
GRANT SELECT, INSERT ON wallets TO vc_ledger_definer;
GRANT UPDATE (available, reserved, surplus, version, updated_at) ON wallets TO vc_ledger_definer;
GRANT SELECT (id, is_bot, bot_kind) ON users TO vc_ledger_definer;
"""

# --- 3. Funciones y disparadores ------------------------------------------------------------------------------
# 3a. Funciones SECURITY DEFINER (dueno: vc_ledger_definer). search_path vacio: todo va calificado.
DEFINER_FUNCTIONS = """
GRANT CREATE ON SCHEMA public TO vc_ledger_definer;
SET LOCAL ROLE vc_ledger_definer;

CREATE FUNCTION public.ledger_entries_apply() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
    n_tx integer;
    n_wallets integer;
    n_upd integer;
BEGIN
    SELECT count(DISTINCT tx_id) INTO n_tx FROM new_entries;
    IF n_tx <> 1 THEN
        RAISE EXCEPTION 'ledger: una sentencia debe insertar las entradas de una sola transaccion' USING ERRCODE = '23514';
    END IF;
    SELECT count(DISTINCT a.user_id) INTO n_wallets
      FROM new_entries e JOIN public.ledger_accounts a ON a.id = e.account_id WHERE a.user_id IS NOT NULL;
    IF n_wallets <> 1 THEN
        RAISE EXCEPTION 'ledger: la transaccion debe afectar exactamente a un monedero (%)', n_wallets USING ERRCODE = '23514';
    END IF;
    WITH d AS (
        SELECT a.user_id,
               COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_available'), 0) AS da,
               COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_reserved'), 0) AS dr,
               COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_surplus'), 0) AS ds
          FROM new_entries e JOIN public.ledger_accounts a ON a.id = e.account_id
         WHERE a.user_id IS NOT NULL
         GROUP BY a.user_id
    )
    UPDATE public.wallets w
       SET available = w.available + d.da,
           reserved = w.reserved + d.dr,
           surplus = w.surplus + d.ds,
           version = w.version + 1,
           updated_at = clock_timestamp()
      FROM d WHERE w.user_id = d.user_id;
    GET DIAGNOSTICS n_upd = ROW_COUNT;
    IF n_upd <> 1 THEN
        RAISE EXCEPTION 'ledger: el monedero no existe (abrelo con wallet_open)' USING ERRCODE = '23503';
    END IF;
    RETURN NULL;
END
$$;

CREATE FUNCTION public.wallet_open(p_user uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
    u record;
    k text;
BEGIN
    SELECT id, is_bot, bot_kind INTO u FROM public.users WHERE id = p_user;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'wallet_open: el usuario no existe' USING ERRCODE = '23503';
    END IF;
    IF u.is_bot THEN
        IF u.bot_kind IS DISTINCT FROM 'sim' THEN
            RAISE EXCEPTION 'wallet_open: solo los bots de simulacion pueden tener billetera' USING ERRCODE = '42501';
        END IF;
        k := 'sim_bot';
    ELSE
        k := 'player';
    END IF;
    INSERT INTO public.ledger_accounts (kind, user_id)
    VALUES ('player_available', p_user), ('player_reserved', p_user), ('player_surplus', p_user)
    ON CONFLICT DO NOTHING;
    INSERT INTO public.wallets (user_id, kind) VALUES (p_user, k) ON CONFLICT (user_id) DO NOTHING;
    RETURN k;
END
$$;

REVOKE EXECUTE ON FUNCTION public.ledger_entries_apply() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ledger_entries_apply() TO vc_migrator;
REVOKE EXECUTE ON FUNCTION public.wallet_open(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.wallet_open(uuid) TO vc_app;
RESET ROLE;
REVOKE CREATE ON SCHEMA public FROM vc_ledger_definer;
"""

# 3b. Funciones normales (se ejecutan con los privilegios de quien inserta; solo necesitan SELECT)
INVOKER_FUNCTIONS = """
CREATE FUNCTION public.ledger_inmutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'ledger: los movimientos son inmutables (%)', TG_OP USING ERRCODE = '42501';
END
$$;

CREATE FUNCTION public.wallets_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.available <> 0 OR NEW.reserved <> 0 OR NEW.surplus <> 0 OR NEW.version <> 0 THEN
            RAISE EXCEPTION 'wallets: un monedero nuevo debe estar vacio' USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        -- Solo la derivacion (UPDATE lanzado desde dentro del disparador de ledger_entries) tiene profundidad 2.
        IF pg_trigger_depth() < 2 THEN
            RAISE EXCEPTION 'wallets: solo cambia mediante asientos del ledger' USING ERRCODE = '42501';
        END IF;
        IF NEW.user_id <> OLD.user_id OR NEW.kind <> OLD.kind OR NEW.created_at <> OLD.created_at
           OR NEW.version <> OLD.version + 1 THEN
            RAISE EXCEPTION 'wallets: cambio no permitido' USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'wallets: no admite % ', TG_OP USING ERRCODE = '42501';
END
$$;

CREATE FUNCTION public.ledger_tx_before_insert() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.txid := pg_current_xact_id();
    RETURN NEW;
END
$$;

CREATE FUNCTION public.ledger_entry_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.ledger_transactions t WHERE t.id = NEW.tx_id AND t.txid = pg_current_xact_id()) THEN
        RAISE EXCEPTION 'ledger: las entradas solo se insertan con su cabecera en la misma transaccion' USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION public.ledger_grammar(p_tx uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    h record;
    da bigint; dr bigint; ds bigint; dh bigint; di bigint; n integer; neg_as integer;
    x bigint; p bigint; hol bigint; s_before bigint; h_before bigint;
    ot text; os uuid;
BEGIN
    SELECT * INTO h FROM public.ledger_transactions WHERE id = p_tx;
    SELECT COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_available'), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_reserved'), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_surplus'), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind IN ('house','bot_house')), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind IN ('issuance','bot_issuance')), 0),
           count(*),
           count(*) FILTER (WHERE a.kind IN ('player_available','player_surplus') AND e.amount < 0)
      INTO da, dr, ds, dh, di, n, neg_as
      FROM public.ledger_entries e JOIN public.ledger_accounts a ON a.id = e.account_id
     WHERE e.tx_id = p_tx;

    IF h.type IN ('signup_grant','daily_bonus','recovery_topup') THEN
        x := CASE h.type WHEN 'signup_grant' THEN 10000 WHEN 'daily_bonus' THEN 1000 ELSE 5000 END;
        IF NOT (n = 2 AND da = x AND di = -x AND dr = 0 AND ds = 0 AND dh = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para % (debe ser issuance -% / disponible +%)', h.type, x, x USING ERRCODE = '23514';
        END IF;

    ELSIF h.type = 'bet_place' THEN
        IF NOT (n = 2 AND dr > 0 AND da = -dr AND ds = 0 AND dh = 0 AND di = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para bet_place (solo disponible -> reservado)' USING ERRCODE = '23514';
        END IF;

    ELSIF h.type IN ('refund','bet_settle') THEN
        SELECT COALESCE(sum(e.amount), 0) INTO x
          FROM public.ledger_transactions t
          JOIN public.ledger_entries e ON e.tx_id = t.id
          JOIN public.ledger_accounts a ON a.id = e.account_id AND a.kind = 'player_reserved'
         WHERE t.type = 'bet_place' AND t.reservation_id = h.reservation_id AND t.stream_id = h.stream_id;
        IF x <= 0 THEN
            RAISE EXCEPTION 'ledger: la reserva % no existe en este monedero', h.reservation_id USING ERRCODE = '23514';
        END IF;
        IF h.type = 'refund' THEN
            IF NOT (n = 2 AND dr = -x AND da = x AND ds = 0 AND dh = 0 AND di = 0) THEN
                RAISE EXCEPTION 'ledger: asiento invalido para refund (reservado -> disponible por el importe reservado)' USING ERRCODE = '23514';
            END IF;
        ELSE
            IF NOT (dr = -x AND da >= 0 AND ds >= 0 AND di = 0 AND neg_as = 0) THEN
                RAISE EXCEPTION 'ledger: asiento invalido para bet_settle' USING ERRCODE = '23514';
            END IF;
            p := da + ds;                                   -- premio acreditado integro entre disponible y excedente
            hol := 1000000 - (h.after_available - da + h.after_reserved);  -- holgura tras liberar la reserva
            IF da <> LEAST(p, hol) THEN
                RAISE EXCEPTION 'ledger: el premio debe llenar primero el disponible hasta la holgura (%/%)', da, LEAST(p, hol) USING ERRCODE = '23514';
            END IF;
        END IF;

    ELSIF h.type = 'surplus_release' THEN
        x := da;
        IF NOT (n = 2 AND x > 0 AND ds = -x AND dr = 0 AND dh = 0 AND di = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para surplus_release (excedente -> disponible)' USING ERRCODE = '23514';
        END IF;
        s_before := h.after_surplus + x;
        h_before := 1000000 - (h.after_available - x + h.after_reserved);
        IF x <> LEAST(s_before, h_before) THEN
            RAISE EXCEPTION 'ledger: la liberacion debe ser min(excedente, holgura) = %, no %', LEAST(s_before, h_before), x USING ERRCODE = '23514';
        END IF;

    ELSIF h.type = 'admin_adjust' THEN
        IF NOT (n = 2 AND da <> 0 AND di = -da AND dr = 0 AND ds = 0 AND dh = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para admin_adjust (solo disponible contra issuance)' USING ERRCODE = '23514';
        END IF;

    ELSIF h.type = 'reversal' THEN
        SELECT t.type, t.stream_id INTO ot, os FROM public.ledger_transactions t WHERE t.id = h.reverses_tx_id;
        IF os IS DISTINCT FROM h.stream_id
           OR ot NOT IN ('signup_grant','daily_bonus','recovery_topup','surplus_release','admin_adjust') THEN
            RAISE EXCEPTION 'ledger: la transaccion % no se puede revertir (tipo % o monedero distinto)', h.reverses_tx_id, ot USING ERRCODE = '23514';
        END IF;
        IF EXISTS (SELECT e.account_id, -e.amount FROM public.ledger_entries e WHERE e.tx_id = h.reverses_tx_id
                   EXCEPT ALL SELECT e2.account_id, e2.amount FROM public.ledger_entries e2 WHERE e2.tx_id = p_tx)
           OR EXISTS (SELECT e2.account_id, e2.amount FROM public.ledger_entries e2 WHERE e2.tx_id = p_tx
                   EXCEPT ALL SELECT e.account_id, -e.amount FROM public.ledger_entries e WHERE e.tx_id = h.reverses_tx_id) THEN
            RAISE EXCEPTION 'ledger: la reversion debe ser el asiento exactamente inverso' USING ERRCODE = '23514';
        END IF;
    END IF;
END
$$;

CREATE FUNCTION public.ledger_check_tx() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    w record;
    n integer;
    total bigint;
    foreign_n integer;
    player_n integer;
    wrong_sys integer;
    ev integer;
BEGIN
    SELECT count(*), COALESCE(sum(e.amount), 0) INTO n, total FROM public.ledger_entries e WHERE e.tx_id = NEW.id;
    IF n < 2 THEN
        RAISE EXCEPTION 'ledger: una transaccion necesita al menos dos entradas (%)', NEW.id USING ERRCODE = '23514';
    END IF;
    IF total <> 0 THEN
        RAISE EXCEPTION 'ledger: asiento descuadrado (suma %) en %', total, NEW.id USING ERRCODE = '23514';
    END IF;
    SELECT * INTO w FROM public.wallets WHERE user_id = NEW.stream_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'ledger: el monedero % no existe', NEW.stream_id USING ERRCODE = '23503';
    END IF;
    IF w.version <> NEW.stream_seq OR w.available <> NEW.after_available
       OR w.reserved <> NEW.after_reserved OR w.surplus <> NEW.after_surplus THEN
        RAISE EXCEPTION 'ledger: saldos declarados distintos de los derivados en % (declarados %/%/% v%, derivados %/%/% v%)',
            NEW.id, NEW.after_available, NEW.after_reserved, NEW.after_surplus, NEW.stream_seq,
            w.available, w.reserved, w.surplus, w.version USING ERRCODE = '23514';
    END IF;
    SELECT count(*) FILTER (WHERE a.user_id IS NOT NULL AND a.user_id <> NEW.stream_id),
           count(*) FILTER (WHERE a.user_id IS NOT NULL),
           count(*) FILTER (WHERE a.user_id IS NULL AND NOT (a.kind = ANY (
               CASE w.kind WHEN 'player' THEN ARRAY['house','issuance'] ELSE ARRAY['bot_house','bot_issuance'] END)))
      INTO foreign_n, player_n, wrong_sys
      FROM public.ledger_entries e JOIN public.ledger_accounts a ON a.id = e.account_id WHERE e.tx_id = NEW.id;
    IF foreign_n <> 0 OR player_n = 0 THEN
        RAISE EXCEPTION 'ledger: la transaccion solo puede mover cuentas del monedero afectado' USING ERRCODE = '23514';
    END IF;
    IF wrong_sys <> 0 THEN
        RAISE EXCEPTION 'ledger: las cuentas de sistema no corresponden al tipo de monedero (%)', w.kind USING ERRCODE = '23514';
    END IF;
    SELECT count(*) INTO ev FROM public.audit_log WHERE entity_type = 'ledger_tx' AND entity_id = NEW.id::text;
    IF ev <> 1 THEN
        RAISE EXCEPTION 'ledger: la transaccion % debe tener exactamente un evento de auditoria (tiene %)', NEW.id, ev USING ERRCODE = '23514';
    END IF;
    PERFORM public.ledger_grammar(NEW.id);
    RETURN NULL;
END
$$;
"""

# 3c. Disparadores
TRIGGERS = """
CREATE TRIGGER ledger_accounts_inmutable BEFORE UPDATE OR DELETE ON ledger_accounts
    FOR EACH ROW EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER ledger_accounts_sin_truncate BEFORE TRUNCATE ON ledger_accounts
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER ledger_transactions_inmutable BEFORE UPDATE OR DELETE ON ledger_transactions
    FOR EACH ROW EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER ledger_transactions_sin_truncate BEFORE TRUNCATE ON ledger_transactions
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER ledger_entries_inmutable BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER ledger_entries_sin_truncate BEFORE TRUNCATE ON ledger_entries
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_inmutable();

CREATE TRIGGER wallets_guard BEFORE INSERT OR UPDATE OR DELETE ON wallets
    FOR EACH ROW EXECUTE FUNCTION public.wallets_guard();
CREATE TRIGGER wallets_sin_truncate BEFORE TRUNCATE ON wallets
    FOR EACH STATEMENT EXECUTE FUNCTION public.wallets_guard();

CREATE TRIGGER ledger_transactions_txid BEFORE INSERT ON ledger_transactions
    FOR EACH ROW EXECUTE FUNCTION public.ledger_tx_before_insert();
CREATE TRIGGER ledger_entries_guard BEFORE INSERT ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION public.ledger_entry_guard();
CREATE TRIGGER ledger_entries_apply AFTER INSERT ON ledger_entries
    REFERENCING NEW TABLE AS new_entries
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_entries_apply();
CREATE CONSTRAINT TRIGGER ledger_transactions_check AFTER INSERT ON ledger_transactions
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION public.ledger_check_tx();

-- Las funciones de los disparadores no se ejecutan a mano: nadie fuera del dueno/migrador las necesita.
REVOKE EXECUTE ON FUNCTION public.ledger_inmutable(), public.wallets_guard(), public.ledger_tx_before_insert(),
    public.ledger_entry_guard(), public.ledger_grammar(uuid), public.ledger_check_tx() FROM PUBLIC;
-- ledger_check_tx (restriccion diferida, se ejecuta como quien confirma) llama a ledger_grammar: solo lectura.
GRANT EXECUTE ON FUNCTION public.ledger_grammar(uuid) TO vc_app;
"""


def _statements(sql: str) -> list[str]:
    """Divide el script en sentencias (asyncpg no admite varias por llamada). Respeta los bloques $$ ... $$."""
    out: list[str] = []
    buf: list[str] = []
    in_dollar = False
    for line in sql.splitlines():
        stripped = line.strip()
        if not in_dollar and stripped.startswith("--"):
            continue
        buf.append(line)
        if line.count("$$") % 2 == 1:
            in_dollar = not in_dollar
        if not in_dollar and stripped.endswith(";"):
            out.append("\n".join(buf))
            buf = []
    return [s for s in out if s.strip()]


def upgrade() -> None:
    for block in (PRECHECK, TABLES, GRANTS, DEFINER_FUNCTIONS, INVOKER_FUNCTIONS, TRIGGERS):
        for statement in _statements(block):
            op.execute(statement)


def downgrade() -> None:
    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM ledger_transactions")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(
            f"El ledger contiene {used} transacciones: no se puede revertir la migracion 0003 (los movimientos son "
            "inmutables). Restaura desde un respaldo si de verdad lo necesitas."
        )
    op.execute("DROP INDEX IF EXISTS uq_audit_log_ledger_tx")
    op.execute("DROP TABLE IF EXISTS ledger_entries CASCADE")
    op.execute("DROP TABLE IF EXISTS ledger_transactions CASCADE")
    op.execute("DROP TABLE IF EXISTS wallets CASCADE")
    op.execute("DROP TABLE IF EXISTS ledger_accounts CASCADE")
    op.execute("SET LOCAL ROLE vc_ledger_definer")
    op.execute("DROP FUNCTION IF EXISTS public.ledger_entries_apply()")
    op.execute("DROP FUNCTION IF EXISTS public.wallet_open(uuid)")
    op.execute("RESET ROLE")
    for fn in (
        "ledger_check_tx()",
        "ledger_grammar(uuid)",
        "ledger_entry_guard()",
        "ledger_tx_before_insert()",
        "wallets_guard()",
        "ledger_inmutable()",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS public.{fn}")
    op.execute("REVOKE ALL ON SCHEMA public FROM vc_ledger_definer")
    op.execute("REVOKE ALL ON users FROM vc_ledger_definer")
