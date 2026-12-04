"""H10: decisiones de Mines y Crash en `game_round_actions`.

Revision ID: 0010_mines_y_crash
Revises: 0009_doble_aprobacion

Solo se amplía la lista cerrada de acciones admitidas; todo lo demás (append-only, contiguas, solo con la ronda en
curso, liquidación por la billetera) es lo que ya imponían las migraciones 0005-0007:
  Mines: PICK:<0..24>, CASHOUT, ABANDON
  Crash: CASHOUT:<101..100000>, AUTO:<101..100000>, MAX, CRASH
"""

from alembic import op
from sqlalchemy import text

revision = "0010_mines_y_crash"
down_revision = "0009_doble_aprobacion"
branch_labels = None
depends_on = None

_OLD = "action IN ('HIT','STAND','DOUBLE','SPLIT')"
_NEW = (
    "action IN ('HIT','STAND','DOUBLE','SPLIT','CASHOUT','ABANDON','MAX','CRASH') "
    "OR action ~ '^PICK:([0-9]|1[0-9]|2[0-4])$' "
    "OR action ~ '^(CASHOUT|AUTO):[1-9][0-9]{2,5}$'"
)


def upgrade() -> None:
    op.execute("ALTER TABLE game_round_actions DROP CONSTRAINT ck_game_round_actions_accion")
    op.execute(f"ALTER TABLE game_round_actions ADD CONSTRAINT ck_game_round_actions_accion CHECK ({_NEW})")


def downgrade() -> None:
    conn = op.get_bind()
    used = (
        conn.execute(
            text("SELECT count(*) FROM game_round_actions WHERE action NOT IN ('HIT','STAND','DOUBLE','SPLIT')")
        ).scalar()
        or 0
    )
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(f"Hay {used} decisiones de Mines o Crash: no se puede revertir la migracion 0010.")
    op.execute("ALTER TABLE game_round_actions DROP CONSTRAINT ck_game_round_actions_accion")
    op.execute(f"ALTER TABLE game_round_actions ADD CONSTRAINT ck_game_round_actions_accion CHECK ({_OLD}) NOT VALID")
