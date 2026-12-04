import "server-only";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { Me } from "./types";

const BACKEND = process.env.BACKEND_URL ?? "http://backend:8000";
const SESSION_COOKIE = "__Host-vc_session";

/** Identidad de la sesión actual (consultada al backend con la cookie del navegador). null si no hay sesión. */
export async function getMe(): Promise<Me | null> {
  const store = await cookies();
  if (!store.get(SESSION_COOKIE)) return null;
  try {
    const res = await fetch(`${BACKEND}/api/v1/me`, {
      headers: { cookie: store.toString(), Accept: "application/json" },
      cache: "no-store",
    });
    if (!res.ok) return null;
    return (await res.json()) as Me;
  } catch {
    return null;
  }
}

/** Para páginas que exigen sesión completa (con segundo factor si corresponde). */
export async function requireFullSession(): Promise<Me> {
  const me = await getMe();
  if (!me) redirect("/entrar");
  if (me.auth_level !== "full") redirect("/mfa");
  return me;
}
