import type { Metadata } from "next";
import { FitToScreen } from "@/components/fx/FitToScreen";
import Link from "next/link";
import { PasswordForm } from "@/components/forms/PasswordForm";
import { ProfileForm } from "@/components/forms/ProfileForm";
import { SecurityKeys } from "@/components/forms/SecurityKeys";
import { SessionsList } from "@/components/forms/SessionsList";
import { AccountTabs } from "@/components/profile/AccountTabs";
import { GameHistory, MemberBalance } from "@/components/profile/AccountLive";
import { Badge, Card, LinkButton } from "@/components/ui";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Mi cuenta" };

export default async function ProfilePage() {
  const me = await requireFullSession();
  const fmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium", timeStyle: "short" });
  const admin = me.roles.includes("admin");
  const initial = (me.alias.trim()[0] ?? "J").toUpperCase();

  return (
    <FitToScreen>
    <div className="space-y-10 lg:space-y-5">
      {/* ------------------------------------------------------------------ tarjeta de socio */}
      <section className="member-card animate-rise" aria-label="Tarjeta de socio">
        <div className="member-sheen" aria-hidden="true" />
        <div className="relative grid gap-8 md:grid-cols-[auto_1fr_auto] md:items-center">
          <div className="member-medal" data-avatar={me.avatar_key} aria-hidden="true">
            <span>{initial}</span>
          </div>
          <div className="min-w-0">
            <p className="text-[0.68rem] font-bold uppercase tracking-[0.34em] text-cyan-300">Socio del templo{admin ? " · Administrador" : ""}</p>
            <h1 className="mt-1 truncate font-serif text-4xl font-bold text-frost-50 sm:text-5xl">{me.alias}</h1>
            <p className="mt-2 truncate text-sm text-frost-500">{me.email}</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {me.mfa.enrolled ? <Badge tone="ok">Cuenta protegida</Badge> : <Badge tone="muted">Sin verificación en dos pasos</Badge>}
              <Badge tone="cyan">Créditos virtuales</Badge>
            </div>
          </div>
          <div className="space-y-4 md:text-right">
            <MemberBalance />
            <div className="flex flex-wrap gap-2 md:justify-end">
              <LinkButton href="/#salas" className="btn-glow">
                Jugar ahora
              </LinkButton>
              <LinkButton href="/billetera" variant="ghost">
                Billetera
              </LinkButton>
            </div>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------------------ secciones */}
      <AccountTabs
        tabs={[
          {
            id: "historial",
            label: "Historial de juego",
            content: (
              <Card>
                <h2 className="font-serif text-2xl font-semibold text-frost-50">Tus jugadas</h2>
                <p className="mb-5 mt-1 text-sm text-frost-500">Las rondas que has jugado en cada sala, de la más reciente a la más antigua.</p>
                <GameHistory />
              </Card>
            ),
          },
          {
            id: "datos",
            label: "Mis datos",
            content: (
              <div className="grid gap-5 lg:grid-cols-[1.4fr_1fr]">
                <Card>
                  <h2 className="font-serif text-2xl font-semibold text-frost-50">Tu perfil</h2>
                  <p className="mb-5 mt-1 text-sm text-frost-500">Tu alias aparece en la clasificación (puedes cambiarlo 3 veces al día).</p>
                  <ProfileForm alias={me.alias} avatar={me.avatar_key} />
                </Card>
                <Card>
                  <h2 className="font-serif text-2xl font-semibold text-frost-50">Datos de la cuenta</h2>
                  <dl className="mt-4 space-y-4 text-sm">
                    <div>
                      <dt className="text-xs uppercase tracking-wider text-frost-500">Correo</dt>
                      <dd className="mt-0.5 break-all text-frost-100">{me.email}</dd>
                    </div>
                    <div>
                      <dt className="text-xs uppercase tracking-wider text-frost-500">Mayoría de edad declarada</dt>
                      <dd className="mt-0.5 text-frost-100">{fmt.format(new Date(me.age_confirmed_at))}</dd>
                    </div>
                    <div>
                      <dt className="text-xs uppercase tracking-wider text-frost-500">Tu sesión caduca</dt>
                      <dd className="mt-0.5 text-frost-100">{fmt.format(new Date(me.session_expires_at))}</dd>
                    </div>
                  </dl>
                </Card>
              </div>
            ),
          },
          {
            id: "seguridad",
            label: "Seguridad",
            content: (
              <div className="grid gap-5 lg:grid-cols-2">
                <Card>
                  <h2 className="font-serif text-2xl font-semibold text-frost-50">Verificación en dos pasos</h2>
                  <div className="mt-3">
                    {me.mfa.enrolled ? (
                      <Badge tone="ok">
                        Activada · {[me.mfa.totp ? "aplicación" : null, me.mfa.webauthn > 0 ? `${me.mfa.webauthn} llave(s)` : null].filter(Boolean).join(" + ")} ·{" "}
                        {me.mfa.recovery_codes_left} códigos de recuperación
                      </Badge>
                    ) : (
                      <p className="text-sm text-frost-300">
                        <Badge tone="muted">Desactivada</Badge>{" "}
                        <Link href="/mfa" className="ml-1 text-cyan-300 underline-offset-4 hover:underline">
                          Activar ahora
                        </Link>
                      </p>
                    )}
                  </div>
                  <h3 className="mt-6 font-serif text-lg font-semibold text-frost-50">Llaves de seguridad</h3>
                  <p className="mb-4 mt-1 text-sm text-frost-500">Llaves físicas o passkeys como segundo factor.</p>
                  {me.mfa.enrolled || me.mfa.required ? (
                    <SecurityKeys hasTotp={me.mfa.totp} />
                  ) : (
                    <p className="text-sm text-frost-300">Activa primero la verificación en dos pasos.</p>
                  )}
                </Card>
                <Card>
                  <h2 className="font-serif text-2xl font-semibold text-frost-50">Cambiar contraseña</h2>
                  <p className="mb-4 mt-1 text-sm text-frost-500">Al cambiarla se cierran tus sesiones en otros dispositivos.</p>
                  <PasswordForm />
                </Card>
              </div>
            ),
          },
          {
            id: "sesiones",
            label: "Sesiones",
            content: (
              <Card>
                <h2 className="font-serif text-2xl font-semibold text-frost-50">Dispositivos conectados</h2>
                <p className="mb-4 mt-1 text-sm text-frost-500">Si no reconoces una sesión, ciérrala.</p>
                <SessionsList />
              </Card>
            ),
          },
        ]}
      />

      <p className="text-center text-xs text-frost-500">Juega con moderación: los créditos son exclusivamente virtuales y no tienen valor real.</p>
    </div>
    </FitToScreen>
  );
}
