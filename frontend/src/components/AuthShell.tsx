import type { ReactNode } from "react";
import { LogoMark } from "./Logo";

/** Contenedor común de las pantallas de acceso: a la izquierda la marca del salón, a la derecha el formulario. */
export function AuthShell({ title, subtitle, children, footer }: { title: string; subtitle?: string; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="mx-auto grid w-full max-w-5xl animate-rise overflow-hidden rounded-3xl panel-lux lg:grid-cols-[1fr_1.05fr]">
      <aside className="relative hidden overflow-hidden border-r border-cyan-500/15 p-10 lg:flex lg:flex-col lg:justify-between" aria-hidden="true">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(80%_60%_at_30%_20%,rgb(31_157_110/0.22),transparent_70%),radial-gradient(60%_50%_at_80%_100%,rgb(214_178_102/0.16),transparent_70%)]" />
        <div className="relative">
          <p className="text-[0.7rem] font-bold uppercase tracking-[0.32em] text-cyan-400">Salón privado</p>
          <p className="mt-4 font-serif text-4xl font-semibold leading-tight text-frost-50">
            La mesa está servida.
            <br />
            <span className="text-metal italic">Juega con elegancia.</span>
          </p>
        </div>
        <LogoMark className="relative mx-auto my-8 size-40 drop-shadow-[0_0_40px_rgba(214,178,102,0.25)]" />
        <ul className="relative space-y-2 text-sm text-frost-300">
          <li>· Créditos exclusivamente virtuales</li>
          <li>· Resultados verificables y auditados</li>
          <li>· Segundo factor para administración</li>
        </ul>
      </aside>
      <div className="p-6 sm:p-10">
        <div className="mb-7 flex flex-col items-center text-center lg:items-start lg:text-left">
          <LogoMark className="mb-4 size-12 lg:hidden" />
          <h1 className="font-serif text-3xl font-semibold tracking-tight text-frost-50">{title}</h1>
          <div className="gold-rule mt-3 w-40" aria-hidden="true" />
          {subtitle && <p className="mt-3 text-sm text-frost-500">{subtitle}</p>}
        </div>
        {children}
        {footer && <div className="mt-6 text-center text-sm text-frost-500 lg:text-left">{footer}</div>}
      </div>
    </div>
  );
}
