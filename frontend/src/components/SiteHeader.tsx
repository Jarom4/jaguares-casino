"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { Wordmark } from "./Logo";
import { useMe } from "./SessionContext";
import { Badge, Button, cx } from "./ui";

function NavLink({ href, children }: { href: string; children: React.ReactNode }) {
  const path = usePathname();
  const active = path === href;
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cx(
        "relative rounded-lg px-3 py-2 text-sm font-medium transition xl:px-1.5 xl:text-[13px] 2xl:px-2.5 2xl:text-sm",
        "after:absolute after:inset-x-2 after:bottom-0.5 after:h-px after:origin-center after:scale-x-0 after:bg-gradient-to-r after:from-transparent after:via-cyan-300 after:to-transparent after:transition-transform",
        active ? "text-cyan-300 after:scale-x-100" : "text-frost-300 hover:text-frost-50 hover:after:scale-x-75",
      )}
    >
      {children}
    </Link>
  );
}

export function SiteHeader() {
  const me = useMe();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const full = me?.auth_level === "full";
  const isAdmin = !!me?.permissions.includes("admin.users.read");

  async function logout() {
    setBusy(true);
    try {
      await api("/api/v1/auth/logout", { method: "POST", csrf: me?.csrf_token });
    } catch {
      /* si la sesión ya no existe, igualmente se vuelve al inicio */
    }
    router.push("/");
    router.refresh();
    setBusy(false);
  }

  return (
    <header className="temple-header sticky top-0 z-30 border-b border-cyan-500/30">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 xl:gap-2 xl:px-3 2xl:px-6">
        <Link href="/" aria-label="Jaguares Casino, inicio" className="rounded-lg focus-visible:outline-2 focus-visible:outline-cyan-300">
          <Wordmark />
        </Link>

        <nav aria-label="Principal" className="hidden items-center gap-0 xl:flex 2xl:gap-0.5">
          {!full && <NavLink href="/">Inicio</NavLink>}
          {full && <NavLink href="/juegos/blackjack">Blackjack</NavLink>}
          {full && <NavLink href="/juegos/ruleta">Ruleta</NavLink>}
          {full && <NavLink href="/juegos/baccarat">Baccarat</NavLink>}
          {full && <NavLink href="/juegos/poker">Póker</NavLink>}
          {full && <NavLink href="/juegos/crash">Crash</NavLink>}
          {full && <NavLink href="/deportes">Deportes</NavLink>}
          {full && <NavLink href="/billetera">Billetera</NavLink>}
          {full && <NavLink href="/clasificacion">Clasificación</NavLink>}
          {full && <NavLink href="/perfil">Perfil</NavLink>}
          {isAdmin && <NavLink href="/admin">Administración</NavLink>}
        </nav>

        <div className="hidden items-center gap-2 xl:flex">
          {me ? (
            <>
              <span className="max-w-32 truncate text-sm text-frost-300 xl:hidden 2xl:inline">{me.alias}</span>
              {me.roles.includes("admin") && <Badge tone="cyan">admin</Badge>}
              <Button variant="ghost" onClick={logout} loading={busy} className="min-h-10 px-4">
                Salir
              </Button>
            </>
          ) : (
            <>
              <Link href="/entrar" className="rounded-lg px-3 py-2 text-sm font-medium text-frost-300 hover:text-frost-50">
                Entrar
              </Link>
              <Link
                href="/registro"
                className="inline-flex min-h-10 items-center rounded-xl bg-gradient-to-b from-cyan-300 to-cyan-400 px-4 text-sm font-semibold text-ink-950 shadow-glow-cyan transition hover:to-cyan-300"
              >
                Crear cuenta
              </Link>
            </>
          )}
        </div>

        <button
          type="button"
          aria-label={open ? "Cerrar menú" : "Abrir menú"}
          aria-expanded={open}
          aria-controls="menu-movil"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex size-11 items-center justify-center rounded-xl text-frost-300 ring-1 ring-ink-600 hover:bg-ink-800 xl:hidden"
        >
          <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            {open ? <path d="M6 6l12 12M18 6 6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
          </svg>
        </button>
      </div>

      {open && (
        <div id="menu-movil" className="border-t border-ink-700/70 bg-ink-900 px-4 pb-4 pt-2 xl:hidden">
          <nav aria-label="Principal móvil" className="flex flex-col gap-1" onClick={() => setOpen(false)}>
            <NavLink href="/">Inicio</NavLink>
            {full && <NavLink href="/juegos/blackjack">Blackjack</NavLink>}
            {full && <NavLink href="/juegos/ruleta">Ruleta</NavLink>}
            {full && <NavLink href="/juegos/baccarat">Baccarat</NavLink>}
            {full && <NavLink href="/juegos/poker">Póker</NavLink>}
            {full && <NavLink href="/juegos/crash">Crash</NavLink>}
            {full && <NavLink href="/deportes">Deportes</NavLink>}
            {full && <NavLink href="/billetera">Billetera</NavLink>}
            {full && <NavLink href="/clasificacion">Clasificación</NavLink>}
            {full && <NavLink href="/perfil">Perfil</NavLink>}
            {isAdmin && <NavLink href="/admin">Administración</NavLink>}
            {!me && <NavLink href="/entrar">Entrar</NavLink>}
            {!me && <NavLink href="/registro">Crear cuenta</NavLink>}
          </nav>
          {me && (
            <Button variant="ghost" onClick={logout} loading={busy} className="mt-3 w-full">
              Salir ({me.alias})
            </Button>
          )}
        </div>
      )}
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="temple-footer mt-auto border-t border-cyan-500/25">
      <div className="mx-auto flex max-w-7xl flex-col gap-2 px-4 py-2 text-[11px] text-frost-500 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <p>
          Jaguares usa <strong className="font-medium text-frost-300">créditos exclusivamente virtuales</strong>: las
          fichas se compran con Mercado Pago y no se cambian por dinero (no hay retiros ni premios en efectivo).
        </p>
        <p>
          Proyecto privado · Solo para mayores de 18 años (declaración, no verificación de edad) · Juega con
          moderación.
        </p>
      </div>
    </footer>
  );
}
