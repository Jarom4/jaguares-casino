import Link from "next/link";
import { GameGlyph, type GlyphName } from "@/components/GameGlyph";
import { DemoNotice } from "@/components/home/DemoNotice";
import { HeroTemple3D } from "@/components/home/HeroTemple3D";
import { SalaFx } from "@/components/home/SalaFx";
import { SoundControl } from "@/components/fx/SoundControl";
import { Reveal } from "@/components/home/Reveal";
import { LinkButton } from "@/components/ui";
import { getMe } from "@/lib/server";

type Sala = { name: string; href: string; glyph: GlyphName; kind: string; line: string };

const SALAS: Sala[] = [
  { name: "Blackjack", href: "/juegos/blackjack", glyph: "blackjack", kind: "Mesa", line: "Seis barajas, doblar y dividir. Llega a 21 sin pasarte." },
  { name: "Ruleta", href: "/juegos/ruleta", glyph: "ruleta", kind: "Mesa", line: "Ruleta europea de 37 números. Haz girar la rueda dorada." },
  { name: "Baccarat", href: "/juegos/baccarat", glyph: "baccarat", kind: "Mesa", line: "Punto Banco: Player, Banker o Tie, carta por carta." },
  { name: "Póker", href: "/juegos/poker", glyph: "poker", kind: "Mesa", line: "Casino Hold'em: tú contra el crupier." },
  { name: "Crash", href: "/juegos/crash", glyph: "crash", kind: "Instantáneo", line: "Cobra antes de que el multiplicador caiga." },
  { name: "Deportes", href: "/deportes", glyph: "deportes", kind: "Apuestas", line: "Fútbol real: ganador, goles y parlays de hasta 8 partidos." },
];

export default async function Home() {
  const me = await getMe();
  const full = me?.auth_level === "full";

  const mainCta = full ? (
    <LinkButton href="#salas" className="btn-glow min-h-14 px-8 text-base">
      Elegir una sala
    </LinkButton>
  ) : me ? (
    <LinkButton href="/mfa" className="btn-glow min-h-14 px-8 text-base">
      Completar verificación
    </LinkButton>
  ) : (
    <LinkButton href="/registro" className="btn-glow min-h-14 px-8 text-base">
      Crear cuenta · 10 000 créditos
    </LinkButton>
  );

  return (
    <div>
      <Reveal />
      <DemoNotice />
      <SoundControl scene="templo" />

      {/* ------------------------------------------------------------------ portada: pirámide en 3D */}
      <section className="hero-temple full-bleed" aria-labelledby="hero-t">
        <div className="hero-paint" aria-hidden="true" />
        <HeroTemple3D />
        <div className="hero-shade" aria-hidden="true" />
        <div className="hero-content home-split relative mx-auto max-w-7xl px-5 pb-14 sm:px-8 sm:pb-20">
          <div className="flex flex-col justify-end">
          <p className="hero-in hero-d1 text-[0.7rem] font-semibold uppercase tracking-[0.42em] text-cyan-300 sm:text-xs">
            Jaguares Casino · Demo ficticia · Créditos virtuales
          </p>
          <h1 id="hero-t" className="hero-title hero-in hero-d2 mt-4 max-w-4xl font-serif text-5xl font-bold leading-[0.95] text-frost-50 sm:text-7xl">
            Entra al <span className="text-gold-live">templo</span>
            <br />
            de la suerte.
          </h1>
          <div className="hero-in hero-d3 friso-rule mt-6 w-48 sm:w-72" aria-hidden="true" />
          <p className="hero-in hero-d3 mt-6 max-w-xl text-base leading-relaxed text-frost-100 sm:text-lg">
            Mesas de blackjack, ruleta, baccarat y póker en 3D, bajo la luz de las antorchas. Cada sala es una cámara del
            templo.
          </p>
          <div className="hero-in hero-d4 mt-8 flex flex-wrap items-center gap-3">
            {mainCta}
            {full ? (
              <LinkButton href="/perfil" variant="ghost" className="min-h-14 px-6">
                Mi cuenta
              </LinkButton>
            ) : !me ? (
              <LinkButton href="/entrar" variant="ghost" className="min-h-14 px-6">
                Ya tengo cuenta
              </LinkButton>
            ) : null}
          </div>
          <p className="hero-in hero-d5 mt-6 text-xs text-frost-500">
            Juega con moderación. Créditos de bienvenida: 10 000 al crear tu cuenta. Solo para mayores de edad.
          </p>
          </div>
          <ul id="salas" aria-label="Salas" className="home-salas grid scroll-mt-24 gap-4 sm:grid-cols-2 lg:grid-cols-3 lg:gap-3">
            {SALAS.map((s, i) => {
              const inner = (
                <>
                  <span className="portal-glow" aria-hidden="true" />
                  <span className="portal-kind">{s.kind}</span>
                  <span className="portal-arch">
                    <SalaFx name={s.glyph} />
                    <GameGlyph name={s.glyph} className="portal-glyph size-20" />
                  </span>
                  <h2 className="portal-name mt-5 font-serif text-3xl font-bold text-frost-50">{s.name}</h2>
                  <p className="portal-line mt-2 max-w-[18rem] text-sm leading-relaxed text-frost-300">{s.line}</p>
                  <span className="portal-cta">{full ? (s.glyph === "deportes" ? "Ver partidos" : "Entrar a la sala") : "Inicia sesión para jugar"}</span>
                </>
              );
              return (
                <li key={s.href} className={`reveal reveal-d${(i % 3) + 1}`}>
                  {full ? (
                    <Link href={s.href} className="portal" data-fx={s.glyph} aria-label={`Entrar a ${s.name}`}>
                      {inner}
                    </Link>
                  ) : (
                    <div className="portal" data-fx={s.glyph} aria-disabled="true">
                      {inner}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      </section>
    </div>
  );
}
