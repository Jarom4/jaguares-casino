"""Permisos de PostgreSQL por rol y protección de las funciones SECURITY DEFINER (comparación con la lista esperada)."""

import re

import pytest
from sqlalchemy import text

from app.modules.wallet.constants import DAILY_BONUS, FUNDS_CAP, RECOVERY_TOPUP, SIGNUP_GRANT
from tests.conftest import role_engine
from tests.wallet_helpers import production_guards

LEDGER = ("ledger_accounts", "ledger_transactions", "ledger_entries", "wallets")
ALL_PRIVS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

# tabla -> privilegios de TABLA que cada rol DEBE tener (todo lo demás debe faltar)
EXPECTED: dict[str, dict[str, set[str]]] = {
    "vc_app": {
        "ledger_accounts": {"SELECT"},
        "ledger_transactions": {"SELECT", "INSERT"},
        "ledger_entries": {"SELECT", "INSERT"},
        "wallets": {"SELECT"},
    },
    "vc_readonly": {t: {"SELECT"} for t in LEDGER},
    "vc_maintenance": {t: set() for t in LEDGER},
    "vc_ledger_definer": {
        "ledger_accounts": {"SELECT", "INSERT"},
        "ledger_transactions": set(),
        "ledger_entries": set(),
        "wallets": {"SELECT", "INSERT"},
    },
}


async def _q(sql: str, **params):  # type: ignore[no-untyped-def]
    eng = role_engine("vc_migrator", "/run/secrets/vc_migrator_password")
    try:
        async with eng.connect() as conn:
            return (await conn.execute(text(sql), params)).all()
    finally:
        await eng.dispose()


@pytest.mark.parametrize("role", list(EXPECTED))
async def test_acl_real_igual_a_la_esperada(role: str) -> None:
    for table, allowed in EXPECTED[role].items():
        for priv in ALL_PRIVS:
            has = (await _q("SELECT has_table_privilege(:r, :t, :p)", r=role, t=f"public.{table}", p=priv))[0][0]
            assert has == (priv in allowed), f"{role} {priv} ON {table}: esperado {priv in allowed}, real {has}"


async def test_privilegios_por_columna_de_wallets() -> None:
    cols = ("available", "reserved", "surplus", "version", "updated_at", "kind", "user_id")
    for col in cols:
        app = (await _q("SELECT has_column_privilege('vc_app', 'public.wallets', :c, 'UPDATE')", c=col))[0][0]
        assert app == (col == "updated_at"), f"vc_app UPDATE({col})"  # solo para poder bloquear la fila
        definer = (await _q("SELECT has_column_privilege('vc_ledger_definer', 'public.wallets', :c, 'UPDATE')", c=col))[
            0
        ][0]
        assert definer == (col in ("available", "reserved", "surplus", "version", "updated_at")), (
            f"definer UPDATE({col})"
        )
    for role in ("vc_readonly", "vc_maintenance"):
        for col in cols:
            assert (await _q("SELECT has_column_privilege(:r, 'public.wallets', :c, 'UPDATE')", r=role, c=col))[0][
                0
            ] is False


async def test_el_rol_definer_es_minimo_y_no_puede_iniciar_sesion() -> None:
    row = (
        await _q(
            "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
            "FROM pg_roles WHERE rolname = 'vc_ledger_definer'"
        )
    )[0]
    assert tuple(row) == (False, False, False, False, False, False)
    # el migrador puede asumirlo (SET ROLE) pero NO hereda sus privilegios
    assert (await _q("SELECT pg_has_role('vc_migrator', 'vc_ledger_definer', 'SET')"))[0][0] is True
    assert (await _q("SELECT pg_has_role('vc_migrator', 'vc_ledger_definer', 'USAGE')"))[0][0] is False
    # la aplicación y los demás roles no pueden asumirlo
    for role in ("vc_app", "vc_readonly", "vc_maintenance"):
        assert (await _q("SELECT pg_has_role(:r, 'vc_ledger_definer', 'MEMBER')", r=role))[0][0] is False
    # no es dueño de ninguna tabla ni puede crear objetos
    assert (
        await _q(
            "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner WHERE r.rolname = 'vc_ledger_definer'"
        )
    )[0][0] == 0
    assert (await _q("SELECT has_schema_privilege('vc_ledger_definer', 'public', 'CREATE')"))[0][0] is False


async def test_funciones_security_definer_protegidas() -> None:
    funcs = await _q(
        "SELECT p.proname, p.prosecdef, r.rolname, p.proconfig, p.proacl::text FROM pg_proc p "
        "JOIN pg_roles r ON r.oid = p.proowner JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'public' AND p.proname IN ('ledger_entries_apply', 'wallet_open')"
    )
    assert {f[0] for f in funcs} == {"ledger_entries_apply", "wallet_open"}
    for name, secdef, owner, config, acl in funcs:
        assert secdef is True and owner == "vc_ledger_definer", name
        assert config and any(c.replace(" ", "") in ("search_path=", 'search_path=""') for c in config), (name, config)
        assert not re.search(r"(^|[{,])=X/", acl or ""), (
            f"{name} conserva EXECUTE para PUBLIC: {acl}"
        )  # '=X/dueno' = PUBLIC
    # solo wallet_open lo ejecuta la aplicación; los demás roles no
    assert (await _q("SELECT has_function_privilege('vc_app', 'public.wallet_open(uuid)', 'EXECUTE')"))[0][0] is True
    for role in ("vc_readonly", "vc_maintenance"):
        assert (await _q("SELECT has_function_privilege(:r, 'public.wallet_open(uuid)', 'EXECUTE')", r=role))[0][
            0
        ] is False
    for role in ("vc_app", "vc_readonly", "vc_maintenance"):
        assert (await _q("SELECT has_function_privilege(:r, 'public.ledger_entries_apply()', 'EXECUTE')", r=role))[0][
            0
        ] is False


async def test_las_funciones_invoker_no_son_security_definer() -> None:
    rows = await _q(
        "SELECT p.proname, p.prosecdef FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'public' AND p.proname IN ('ledger_inmutable','wallets_guard','ledger_tx_before_insert',"
        "'ledger_entry_guard','ledger_grammar','ledger_check_tx')"
    )
    assert len(rows) == 6 and not any(r[1] for r in rows)


async def test_triggers_esperados_y_activos() -> None:
    async with production_guards():  # como en producción: las protecciones de R1 encendidas y sin atajos
        rows = await _q(
            "SELECT c.relname, t.tgname, t.tgenabled FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "WHERE NOT t.tgisinternal AND c.relname IN ('ledger_accounts','ledger_transactions','ledger_entries','wallets')"
        )
    names = {(r[0], r[1]): (r[2].decode() if isinstance(r[2], bytes) else r[2]) for r in rows}
    # El autoaprobador lo instala SOLO conftest.py en la base de pruebas (ADR-0007); ninguna migración lo crea.
    for shortcut in ("aaa_test_autoapprove", "aaa_test_unlinked"):  # atajos de PRUEBAS: apagados en este momento
        assert names.pop(("ledger_transactions", shortcut)) == "D"
    expected = {
        ("ledger_accounts", "ledger_accounts_inmutable"), ("ledger_accounts", "ledger_accounts_sin_truncate"),
        ("ledger_transactions", "ledger_transactions_inmutable"), ("ledger_transactions", "ledger_transactions_sin_truncate"),
        ("ledger_transactions", "ledger_transactions_txid"), ("ledger_transactions", "ledger_transactions_check"),
        ("ledger_transactions", "ledger_game_link"),  # H3: enlace diferido con las rondas de juego
        ("ledger_transactions", "zz_ledger_admin_requires_approval"),  # H8: doble aprobación
        ("ledger_transactions", "ledger_settlement_requires_game"),  # R1: un premio exige una partida
        ("ledger_transactions", "ledger_admin_requires_treasurer"),  # R1: solo la tesorería asienta ajustes
        ("ledger_entries", "ledger_entries_inmutable"), ("ledger_entries", "ledger_entries_sin_truncate"),
        ("ledger_entries", "ledger_entries_guard"), ("ledger_entries", "ledger_entries_apply"),
        ("wallets", "wallets_guard"), ("wallets", "wallets_sin_truncate"),
    }  # fmt: skip
    assert set(names) == expected
    assert all(v == "O" for v in names.values())  # 'O' = habilitado siempre
    # la restriccion de cuadre es DIFERIDA y la de derivacion es por SENTENCIA con tabla de transicion
    check = (
        await _q("SELECT tgdeferrable, tginitdeferred FROM pg_trigger WHERE tgname = 'ledger_transactions_check'")
    )[0]
    assert tuple(check) == (True, True)
    apply = (await _q("SELECT tgtype, tgnewtable FROM pg_trigger WHERE tgname = 'ledger_entries_apply'"))[0]
    assert apply[1] == "new_entries" and not (apply[0] & 1)  # bit 1 = ROW; apagado = por sentencia


async def test_las_constantes_de_python_coinciden_con_la_base_de_datos() -> None:
    wallets_def = (
        await _q(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'ck_wallets_tope_fondos_jugables'"
        )
    )[0][0]
    header_def = (
        await _q(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'ck_ledger_transactions_saldos_declarados'"
        )
    )[0][0]
    assert str(FUNDS_CAP) in wallets_def and str(FUNDS_CAP) in header_def
    src = (await _q("SELECT prosrc FROM pg_proc WHERE proname = 'ledger_grammar'"))[0][0]
    assert re.search(
        rf"'signup_grant' THEN {SIGNUP_GRANT} WHEN 'daily_bonus' THEN {DAILY_BONUS} ELSE {RECOVERY_TOPUP}", src
    )
    assert str(FUNDS_CAP) in src


async def test_cuentas_de_sistema_sembradas_una_sola_vez() -> None:
    rows = await _q("SELECT kind FROM ledger_accounts WHERE user_id IS NULL ORDER BY kind")
    assert [r[0] for r in rows] == ["bot_house", "bot_issuance", "house", "issuance"]


async def test_la_migracion_se_niega_a_revertir_un_ledger_con_datos_fuera_de_la_base_de_pruebas() -> None:
    """El downgrade protege el ledger inmutable: con transacciones y una base que no es `*_test` debe negarse."""
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace

    path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0003_ledger_base.py"  # noqa: ASYNC240
    spec = importlib.util.spec_from_file_location("mig0003", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    executed: list[str] = []

    def fake_bind(db_name: str, used: int):  # type: ignore[no-untyped-def]
        def execute(stmt):  # type: ignore[no-untyped-def]
            sql = str(stmt)
            value = used if "count(*)" in sql else db_name
            return SimpleNamespace(scalar=lambda: value)

        return SimpleNamespace(execute=execute)

    mod.op = SimpleNamespace(get_bind=lambda: fake_bind("vogel_casino", 5), execute=executed.append)
    with pytest.raises(RuntimeError, match="no se puede revertir"):
        mod.downgrade()
    assert executed == []  # no se ejecutó ninguna sentencia destructiva
    mod.op = SimpleNamespace(get_bind=lambda: fake_bind("vogel_casino_test", 5), execute=executed.append)
    mod.downgrade()  # en la base de pruebas sí se permite
    assert any("DROP TABLE IF EXISTS ledger_entries" in s for s in executed)
