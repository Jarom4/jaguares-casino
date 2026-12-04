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

/** Numerales mayas: un punto por unidad. */
function MayaNumeral({ n }: { n: 1 | 2 | 3 }) {
  return (
    <span className="maya-num" aria-hidden="true">
      {Array.from({ length: n }, (_, i) => (
        <i key={i} />
      ))}
    </span>
  );
}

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
    <div className="space-y-20 sm:space-y-28">
      <Reveal />
      <DemoNotice />
      <SoundControl scene="templo" />

      {/* ------------------------------------------------------------------ portada: pirámide en 3D */}
      <section className="hero-temple full-bleed" aria-labelledby="hero-t">
        <div className="hero-paint" aria-hidden="true" />
        <HeroTemple3D />
        <div className="hero-shade" aria-hidden="true" />
        <div className="hero-content relative mx-auto flex max-w-7xl flex-col justify-end px-5 pb-14 sm:px-8 sm:pb-20">
          <p className="hero-in hero-d1 text-[0.7rem] font-semibold uppercase tracking-[0.42em] text-cyan-300 sm:text-xs">
            Jaguares Casino · Demo ficticia · Créditos virtuales
          </p>
          <h1 id="hero-t" className="hero-title hero-in hero-d2 mt-4 max-w-4xl font-serif text-5xl font-bold leading-[0.95] text-frost-50 sm:text-7xl lg:text-8xl">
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
          <a href="#salas" className="hero-in hero-d5 scroll-cue mt-12 hidden self-center sm:flex" aria-label="Ver las salas">
            <span />
          </a>
        </div>
      </section>

      {/* ------------------------------------------------------------------ franja de datos */}
      <section aria-label="Lo esencial" className="reveal grid gap-3 sm:grid-cols-3">
        {[
          ["10 000", "créditos de bienvenida al crear tu cuenta"],
          ["5 mesas", "en 3D, más apuestas de fútbol real"],
          ["0 pesos", "todo es virtual: nada se compra ni se cobra"],
        ].map(([big, small]) => (
          <div key={big} className="stone-stat">
            <p className="text-gold font-serif text-3xl font-bold sm:text-4xl">{big}</p>
            <p className="mt-1 text-sm text-frost-300">{small}</p>
          </div>
        ))}
      </section>

      {/* ------------------------------------------------------------------ salas como portales de piedra */}
      <section id="salas" aria-labelledby="salas-t" className="scroll-mt-24">
        <div className="reveal mb-10 text-center">
          <p className="text-[0.7rem] font-bold uppercase tracking-[0.4em] text-cyan-400">Las cámaras del templo</p>
          <h2 id="salas-t" className="mt-2 font-serif text-4xl font-bold text-frost-50 sm:text-5xl">
            Elige tu sala
          </h2>
          <div className="friso-rule mx-auto mt-5 w-40" aria-hidden="true" />
        </div>
        <ul className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {SALAS.map((s, i) => {
            const inner = (
              <>
                <span className="portal-glow" aria-hidden="true" />
                <span className="portal-kind">{s.kind}</span>
                <span className="portal-arch">
                  <SalaFx name={s.glyph} />
                  <GameGlyph name={s.glyph} className="portal-glyph size-20" />
                </span>
                <h3 className="mt-5 font-serif text-3xl font-bold text-frost-50">{s.name}</h3>
                <p className="mt-2 max-w-[18rem] text-sm leading-relaxed text-frost-300">{s.line}</p>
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
      </section>

      {/* ------------------------------------------------------------------ cómo funciona (numerales mayas) */}
      <section aria-labelledby="como-t" className="reveal">
        <h2 id="como-t" className="text-center font-serif text-3xl font-bold text-frost-50 sm:text-4xl">
          Tres pasos para entrar
        </h2>
        <ol className="mt-10 grid gap-5 md:grid-cols-3">
          {(
            [
              [1, "Crea tu cuenta", "En segundos, con tu correo. Recibes 10 000 créditos al instante."],
              [2, "Elige una sala", "Blackjack, ruleta, baccarat, póker, crash o fútbol real."],
              [3, "Juega con cabeza", "Los créditos son virtuales: sin depósitos, sin retiros, sin dinero real."],
            ] as const
          ).map(([n, title, text]) => (
            <li key={n} className="step-stone">
              <MayaNumeral n={n} />
              <h3 className="mt-4 font-serif text-xl font-semibold text-frost-50">{title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-frost-300">{text}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* ------------------------------------------------------------------ llamado final */}
      <section className="reveal cta-band full-bleed" aria-label="Empezar">
        <div className="relative mx-auto max-w-4xl px-5 py-16 text-center sm:py-20">
          <h2 className="font-serif text-4xl font-bold text-frost-50 sm:text-5xl">
            Las antorchas ya están <span className="text-gold-live">encendidas</span>.
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-frost-300">La puerta del templo está abierta. Solo falta que entres.</p>
          <div className="mt-8 flex justify-center">{mainCta}</div>
        </div>
      </section>

      <p className="text-center text-xs text-frost-500">
        Juega con moderación. Los créditos son exclusivamente virtuales y no tienen valor real. Solo para mayores de edad.
      </p>
    </div>
  );
}
