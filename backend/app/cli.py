"""Herramientas de línea de comandos (solo locales). Uso: `python -m app.cli <comando>`.

  create-admin    Crea un administrador (verificado, MFA obligatorio en su primer inicio de sesión). Rol migrador.
  enroll-key      Registra la clave pública de firma de un administrador. Rol migrador (servicio `admin-cli`).
  revoke-key      Revoca una clave de firma. Rol migrador.
  verify-guards   Comprueba que las protecciones de la base sigan puestas y la aplicación no ganó privilegios.
  verify-audit    Verifica las cadenas de auditoría y los puntos de control.
  audit-checkpoint  Crea un punto de control global de la auditoría.
  verify-ledger   Verifica el ledger: cadena de hashes, saldos reconstruidos, identidad global y auditoría 1:1.
  verify-rounds   Verifica las rondas de juego: estados, huellas, recálculo, ledger y auditoría.
  recover-rounds  Reembolsa las rondas con créditos reservados que superaron el plazo.
  purge-expired   Borra sesiones y tokens de correo caducados (rol de BD de mantenimiento, privilegios mínimos).

La contraseña del administrador se pide por teclado (sin eco) y nunca se imprime ni se guarda en registros.
"""

import argparse
import asyncio
import getpass
import sys
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.auth import passwords
from app.modules.auth.models import AuthSession, EmailToken
from app.modules.auth.service import normalize_email, validate_alias
from app.modules.security.models import UserRole
from app.modules.security.rbac import ROLE_ADMIN
from app.modules.users.models import Profile, User


async def create_admin(
    email_raw: str, alias_raw: str, password: str, maker: async_sessionmaker[AsyncSession] | None = None
) -> uuid.UUID:
    """R1: la base solo deja asignar el rol de administrador fuera de la aplicación (rol migrador, `admin-cli`)."""
    email = normalize_email(email_raw)
    alias = validate_alias(alias_raw)
    passwords.enforce_policy(password, email=email, alias=alias)
    pw_hash = await passwords.hash_password(password)
    async with (maker or get_sessionmaker())() as db:
        if (await db.execute(select(User.id).where(User.email == email))).first():
            raise AppError(409, "exists", "Ya existe una cuenta con ese correo.")
        now = datetime.now(UTC)
        user = User(email=email, password_hash=pw_hash, status="active", email_verified_at=now, age_confirmed_at=now)
        db.add(user)
        await db.flush()
        db.add(Profile(user_id=user.id, alias=alias))
        db.add(UserRole(user_id=user.id, role=ROLE_ADMIN))
        for stream in (f"user:{user.id}", "admin"):
            await audit.append(
                db,
                stream_id=stream,
                actor_type="cli",
                action="admin.created_cli",
                entity_type="user",
                entity_id=str(user.id),
                data={"role": ROLE_ADMIN},
            )
        await db.commit()
        return user.id


async def enroll_key(
    email_raw: str, public_hex: str, label: str, maker: async_sessionmaker[AsyncSession] | None = None
) -> uuid.UUID:
    """Registra la clave PÚBLICA de firma de un administrador (rol migrador). La privada nunca pasa por aquí."""
    public = bytes.fromhex(public_hex.strip())
    if len(public) != 32:
        raise AppError(422, "invalid_key", "La clave pública debe tener 32 bytes en hexadecimal.")
    async with (maker or get_sessionmaker())() as db:
        user = (await db.execute(select(User.id).where(User.email == normalize_email(email_raw)))).scalar_one_or_none()
        if user is None:
            raise AppError(404, "not_found", "No existe ninguna cuenta con ese correo.")
        key_id = uuid.uuid4()
        await db.execute(
            text("INSERT INTO admin_signing_keys (id, user_id, public_key, label) VALUES (:i, :u, :k, :l)"),
            {"i": key_id, "u": user, "k": public, "l": label[:60]},
        )
        await audit.append(
            db, stream_id="admin", actor_type="cli", action="admin.signing_key_enrolled", entity_type="user",
            entity_id=str(user), data={"signing_key_id": str(key_id), "public": public.hex()},
        )  # fmt: skip
        await db.commit()
        return key_id


async def revoke_key(key_id: uuid.UUID, maker: async_sessionmaker[AsyncSession] | None = None) -> bool:
    async with (maker or get_sessionmaker())() as db:
        done = await db.execute(
            text("UPDATE admin_signing_keys SET revoked_at = clock_timestamp() WHERE id = :i AND revoked_at IS NULL"),
            {"i": key_id},
        )
        if not done.rowcount:  # type: ignore[attr-defined]
            return False
        await audit.append(
            db, stream_id="admin", actor_type="cli", action="admin.signing_key_revoked", entity_type="admin_key",
            entity_id=str(key_id), data={},
        )  # fmt: skip
        await db.commit()
        return True


async def verify_guards_cmd() -> int:
    from app.modules.integrity.checks import check_guards

    findings: list[str] = []
    async with get_sessionmaker()() as db:
        await check_guards(db, lambda check, subject, detail: findings.append(f"MAL [{check}] {subject}: {detail}"))
    for line in findings:
        print(line)
    print("Protecciones: OK" if not findings else f"Protecciones: {len(findings)} hallazgo(s)")
    return 0 if not findings else 1


async def purge_expired(retention_days: int, maker: async_sessionmaker[AsyncSession] | None = None) -> dict[str, int]:
    """Purga sesiones y tokens de correo CADUCADOS. Se ejecuta con el rol `vc_maintenance` (DB_USER), que solo puede
    SELECT/DELETE en `sessions` y `email_tokens` y INSERT en `audit_log`. Nunca toca sesiones vigentes, tokens vigentes,
    usuarios ni la auditoría; deja constancia de la ejecución en la auditoría encadenada."""
    if retention_days < 0:
        raise ValueError("retention_days debe ser >= 0")
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    async with (maker or get_sessionmaker())() as db:
        r_sessions = await db.execute(
            delete(AuthSession).where(
                or_(
                    AuthSession.revoked_at < cutoff,
                    AuthSession.expires_at < cutoff,
                    AuthSession.idle_expires_at < cutoff,
                )
            )
        )
        r_tokens = await db.execute(
            delete(EmailToken).where(or_(EmailToken.expires_at < cutoff, EmailToken.used_at < cutoff))
        )
        counts = {
            "sessions": int(r_sessions.rowcount or 0),  # type: ignore[attr-defined]
            "email_tokens": int(r_tokens.rowcount or 0),  # type: ignore[attr-defined]
        }
        await audit.append(
            db,
            stream_id="system",
            actor_type="cli",
            action="maintenance.purge",
            data={
                "sessions": counts["sessions"],
                "mail_links": counts["email_tokens"],
                "retention_days": retention_days,
                "cutoff": cutoff.isoformat(timespec="seconds"),
            },
        )
        await db.commit()
    return counts


async def verify_audit() -> int:
    async with get_sessionmaker()() as db:
        results = await audit.verify_all(db)
        cp_ok, reason = await audit.verify_checkpoints(db)
        checkpoints = (await db.execute(text("SELECT count(*) FROM audit_checkpoints"))).scalar_one()
    bad = [r for r in results if not r.ok]
    for r in results:
        detail = "" if r.ok else f" -> {r.reason} (seq {r.first_bad_seq})"
        print(f"{'OK ' if r.ok else 'MAL'} {r.stream_id}: {r.events} evento(s){detail}")
    if not checkpoints:  # R1: «OK» sin ningún punto de control no significaba nada
        print("Puntos de control: NINGUNO (las cadenas no están ancladas: ejecuta audit-checkpoint y crea un ancla)")
        return 1
    print(f"Puntos de control: {f'OK ({checkpoints})' if cp_ok else f'MAL ({reason})'}")
    return 0 if not bad and cp_ok else 1


async def verify_ledger_cmd() -> int:
    from app.modules.wallet.verify import verify_ledger

    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
    print(f"Monederos: {report.wallets} · transacciones: {report.transactions} · entradas: {report.entries}")
    for f in report.findings:
        print(f"MAL [{f.check}] {f.subject}: {f.detail}")
    if report.legacy_admin:
        print(
            f"Aviso: {report.legacy_admin} ajuste(s) o reversión(es) anteriores a R1 no tienen firmas (lista cerrada)."
        )
    print("Ledger: OK" if report.ok else f"Ledger: {len(report.findings)} hallazgo(s)")
    return 0 if report.ok else 1


async def verify_rounds_cmd() -> int:
    from app.modules.game_engine.registry import get_registry
    from app.modules.game_engine.verify import verify_rounds

    async with get_sessionmaker()() as db:
        report = await verify_rounds(db, get_registry(), require_fairness=True)
    print(f"Rondas: {report.rounds}")
    for f in report.findings:
        print(f"MAL [{f.check}] {f.subject}: {f.detail}")
    print("Rondas: OK" if report.ok else f"Rondas: {len(report.findings)} hallazgo(s)")
    return 0 if report.ok else 1


async def recover_rounds_cmd() -> int:
    from app.modules.game_engine.engine import get_engine

    done = await get_engine().recover_stuck(get_settings().game_round_timeout_seconds)
    print(
        f"Recuperadas: {done['refunded']} reembolsadas, {done['failed']} fallidas, {done['skipped']} omitidas, "
        f"{done.get('resolved', 0)} partidas por pasos completadas (nunca se reembolsan)."
    )
    return 0


async def checkpoint() -> int:
    async with get_sessionmaker()() as db:
        cp = await audit.create_checkpoint(db)
        await db.commit()
        print(f"Punto de control {cp.id} creado con {len(cp.heads)} flujo(s).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("enroll-key")
    k.add_argument("--email", required=True)
    k.add_argument("--public-key", required=True)
    k.add_argument("--label", default="")
    r = sub.add_parser("revoke-key")
    r.add_argument("--key-id", required=True)
    sub.add_parser("verify-guards")
    p = sub.add_parser("create-admin")
    p.add_argument("--email", required=True)
    p.add_argument("--alias", required=True)
    sub.add_parser("verify-audit")
    sub.add_parser("audit-checkpoint")
    sub.add_parser("verify-ledger")
    sub.add_parser("verify-rounds")
    sub.add_parser("recover-rounds")
    pp = sub.add_parser("purge-expired")
    pp.add_argument("--retention-days", type=int, default=get_settings().purge_retention_days)
    args = parser.parse_args()

    if args.cmd == "enroll-key":
        try:
            key_id = asyncio.run(enroll_key(args.email, args.public_key, args.label))
        except (AppError, ValueError) as exc:
            print(f"Error: {getattr(exc, 'message', exc)}", file=sys.stderr)
            return 1
        print(f"Clave de firma registrada: {key_id}")
        return 0
    if args.cmd == "revoke-key":
        done = asyncio.run(revoke_key(uuid.UUID(args.key_id)))
        print("Clave revocada." if done else "No había ninguna clave activa con ese identificador.")
        return 0 if done else 1
    if args.cmd == "verify-guards":
        return asyncio.run(verify_guards_cmd())
    if args.cmd == "create-admin":
        pw = getpass.getpass("Contraseña (mínimo 15 caracteres): ")
        if pw != getpass.getpass("Repite la contraseña: "):
            print("Las contraseñas no coinciden.", file=sys.stderr)
            return 2
        try:
            uid = asyncio.run(create_admin(args.email, args.alias, pw))
        except AppError as exc:
            print(f"Error: {exc.message}", file=sys.stderr)
            return 1
        print(f"Administrador creado: {uid}. En su primer inicio de sesión deberá configurar el segundo factor.")
        return 0
    if args.cmd == "purge-expired":
        counts = asyncio.run(purge_expired(args.retention_days))
        print(
            f"Purga completada: {counts['sessions']} sesión(es) y {counts['email_tokens']} token(s) de correo caducados."
        )
        return 0
    if args.cmd == "verify-audit":
        return asyncio.run(verify_audit())
    if args.cmd == "verify-ledger":
        return asyncio.run(verify_ledger_cmd())
    if args.cmd == "verify-rounds":
        return asyncio.run(verify_rounds_cmd())
    if args.cmd == "recover-rounds":
        return asyncio.run(recover_rounds_cmd())
    return asyncio.run(checkpoint())


if __name__ == "__main__":
    raise SystemExit(main())
