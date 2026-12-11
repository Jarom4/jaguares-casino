import type { Metadata, Viewport } from "next";
import { Cinzel, Manrope } from "next/font/google";
import { headers } from "next/headers";
import type { ReactNode } from "react";
import { SessionProvider } from "@/components/SessionContext";
import { SiteFooter, SiteHeader } from "@/components/SiteHeader";
import { getMe } from "@/lib/server";
import "./globals.css";

const manrope = Manrope({ subsets: ["latin"], variable: "--font-manrope", display: "swap" });
// letras «talladas en piedra» para títulos
const cinzel = Cinzel({ subsets: ["latin"], weight: ["500", "600", "700"], variable: "--font-cinzel", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Jaguares Casino", template: "%s · Jaguares Casino" },
  description: "Casino digital con créditos virtuales: las fichas se compran con Mercado Pago y no se cambian por dinero.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { themeColor: "#0a0907", colorScheme: "dark" };

export default async function RootLayout({ children }: { children: ReactNode }) {
  // Leer `headers()` hace dinámico el renderizado: Next aplica el nonce de la CSP a sus scripts.
  await headers();
  const me = await getMe();
  return (
    <html lang="es" className={`${manrope.variable} ${cinzel.variable}`}>
      <body className="bg-aurora flex min-h-dvh flex-col">
        <a
          href="#contenido"
          className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-cyan-400 focus:px-3 focus:py-2 focus:text-ink-950"
        >
          Saltar al contenido
        </a>
        <SessionProvider me={me}>
          <SiteHeader />
          <main id="contenido" className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6 sm:py-12">
            {children}
          </main>
          <SiteFooter />
        </SessionProvider>
      </body>
    </html>
  );
}
