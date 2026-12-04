"""Fase 1: seis juegos definitivos. Póker contra la casa y retirada de Slots, Plinko, Mines, bots y multijugador.

Revision ID: 0013_seis_juegos
Revises: 0012_integridad

* Casino Hold'em: sus decisiones (CALL, FOLD), su apuesta adicional ('call') y sus topes (derivados de su tabla de pagos).
* Juegos retirados: la BASE rechaza rondas nuevas y la aplicación pierde la escritura en las tablas de mesas. Su
  historial, el ledger y la auditoría NO se tocan.
* Lo único que cambia en filas existentes: el catálogo (juegos retirados -> deshabilitados) y el cierre de mesas
  compartidas VACÍAS que quedaron abiertas. Si hubiera una partida retirada abierta o alguien sentado, no se aplica.
"""

from alembic import op
from sqlalchemy import text

revision = "0013_seis_juegos"
down_revision = "0012_integridad"
branch_labels = None
depends_on = None

_OLD_ACTIONS = (
    "action IN ('HIT','STAND','DOUBLE','SPLIT','CASHOUT','ABANDON','MAX','CRASH') "
    "OR action ~ '^PICK:([0-9]|1[0-9]|2[0-4])$' "
    "OR action ~ '^(CASHOUT|AUTO):[1-9][0-9]{2,5}$'"
)
_NEW_ACTIONS = f"action IN ('CALL','FOLD') OR {_OLD_ACTIONS}"
_MESAS = "poker_sessions, poker_hands, poker_actions, mp_tables, mp_seats, mp_hands, mp_actions"

UPGRADE = (
    """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM game_rounds WHERE game_id IN ('slots','plinko','mines','poker','poker_mesas')
               AND state NOT IN ('SETTLED','REFUNDED','FAILED')) THEN
        RAISE EXCEPTION 'Hay partidas abiertas de juegos que se retiran: termínalas antes de migrar';
    END IF;
    IF EXISTS (SELECT 1 FROM mp_seats WHERE left_at IS NULL) THEN
        RAISE EXCEPTION 'Hay jugadores sentados en mesas compartidas: deben levantarse antes de migrar';
    END IF;
END $$
""",
    "UPDATE mp_tables SET state = 'closed', closed_at = clock_timestamp() WHERE state <> 'closed'",
    "UPDATE game_catalog SET enabled = false, updated_at = now() "
    "WHERE game_id IN ('slots','plinko','mines','poker','poker_mesas')",
    """
CREATE FUNCTION game_rounds_retired() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.game_id IN ('slots','plinko','mines','poker','poker_mesas') THEN
        RAISE EXCEPTION 'integridad: el juego % fue retirado; no admite rondas nuevas', NEW.game_id USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$
""",
    "CREATE TRIGGER game_rounds_retired BEFORE INSERT ON game_rounds FOR EACH ROW EXECUTE FUNCTION game_rounds_retired()",
    "REVOKE EXECUTE ON FUNCTION game_rounds_retired() FROM PUBLIC",
    f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {_MESAS} FROM vc_app",
    "INSERT INTO game_payout_limits (game_id, max_bet, max_wagered_factor, max_return_x100) "
    "VALUES ('casino_holdem', 5000, 3, 3500)",
    "ALTER TABLE game_round_actions DROP CONSTRAINT ck_game_round_actions_accion",
    f"ALTER TABLE game_round_actions ADD CONSTRAINT ck_game_round_actions_accion CHECK ({_NEW_ACTIONS})",
    "ALTER TABLE game_round_wagers DROP CONSTRAINT ck_game_round_wagers_tipo",
    "ALTER TABLE game_round_wagers ADD CONSTRAINT ck_game_round_wagers_tipo CHECK (kind IN ('double','split','call'))",
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM game_rounds WHERE game_id = 'casino_holdem'")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError("Hay partidas de Poker contra la casa: no se puede revertir la 0013. Restaura un respaldo.")
    for statement in (
        "DROP TRIGGER IF EXISTS game_rounds_retired ON game_rounds",
        "DROP FUNCTION IF EXISTS game_rounds_retired()",
        "GRANT INSERT ON poker_sessions, poker_hands, poker_actions, mp_tables, mp_seats, mp_hands, mp_actions TO vc_app",
        "GRANT UPDATE (result, rng_trace, completed_at, last_action_at) ON poker_hands TO vc_app",
        "GRANT UPDATE (state, button, hand_no, version, ready_at, activity_at, closed_at) ON mp_tables TO vc_app",
        "GRANT UPDATE (stack, leaving, left_at, connected, last_seen_at, timeouts) ON mp_seats TO vc_app",
        "GRANT UPDATE (result, rng_trace, completed_at, deadline_at) ON mp_hands TO vc_app",
        "DELETE FROM game_payout_limits WHERE game_id = 'casino_holdem'",
        "ALTER TABLE game_round_actions DROP CONSTRAINT ck_game_round_actions_accion",
        f"ALTER TABLE game_round_actions ADD CONSTRAINT ck_game_round_actions_accion CHECK ({_OLD_ACTIONS}) NOT VALID",
        "ALTER TABLE game_round_wagers DROP CONSTRAINT ck_game_round_wagers_tipo",
        "ALTER TABLE game_round_wagers ADD CONSTRAINT ck_game_round_wagers_tipo "
        "CHECK (kind IN ('double','split')) NOT VALID",
    ):
        op.execute(statement)
