"use client";

import { type ReactNode, useLayoutEffect, useRef } from "react";

/** En pantallas anchas la mesa completa (mesa, apuestas y botón de jugar) cabe en una sola pantalla, sin deslizar:
 *  si mide más que el espacio libre, se reduce proporcionalmente. En el teléfono se deja la columna normal. */
export function FitToScreen({ children, stretch = false }: { children: ReactNode; stretch?: boolean }) {
  const outer = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const o = outer.current;
    const i = inner.current;
    if (!o || !i) return;
    const wide = window.matchMedia("(min-width: 1024px)");
    const fit = () => {
      const top = o.getBoundingClientRect().top + window.scrollY;
      const main = o.closest("main");
      const below = (main ? parseFloat(getComputedStyle(main).paddingBottom) : 0) + (document.querySelector("body > div footer, footer")?.getBoundingClientRect().height ?? 0); // margen inferior y pie
      const avail = window.innerHeight - top - below - 2;
      const grid = i.querySelector<HTMLElement>(".game-split");
      const items = grid ? [...grid.children].filter((c): c is HTMLElement => c instanceof HTMLElement && c.tagName !== "DIALOG") : [];
      for (const c of items) for (const p of ["width", "transform", "transform-origin", "margin-bottom"]) c.style.removeProperty(p);
      i.style.transform = "";
      i.style.width = "";
      o.style.height = "";
      if (!wide.matches) return;
      // Juegos: cada columna (la mesa a la izquierda; botón, apuesta y marcador a la derecha) se reduce por separado solo
      // lo necesario para caber a lo alto y ocupa todo el ancho de su columna: así nada queda más chico de lo necesario.
      if (grid && items.length > 1 && getComputedStyle(grid).display === "grid") {
        const extra = i.offsetHeight - grid.offsetHeight;
        const gap = parseFloat(getComputedStyle(grid).rowGap) || 0;
        const cols = [items.slice(0, 1), items.slice(1).filter((c) => c.offsetHeight > 0)];
        for (const col of cols) {
          if (!col.length) continue;
          const room = avail - extra - gap * (col.length - 1);
          const fitCol = (z: number) => {
            for (const c of col) {
              const w = c.getBoundingClientRect().width / (parseFloat(c.style.transform.slice(6)) || 1);
              c.style.setProperty("width", `${w / z}px`);
            }
          };
          let z = Math.min(1, room / col.reduce((t, c) => t + c.offsetHeight, 0));
          if (z >= 1) continue;
          fitCol(z);
          z = Math.min(1, room / col.reduce((t, c) => t + c.offsetHeight, 0)); // al ensancharse cambia un poco el alto
          for (const c of col) c.style.removeProperty("width");
          fitCol(z);
          for (const c of col) {
            const h = c.offsetHeight;
            c.style.setProperty("transform", `scale(${z})`);
            c.style.setProperty("transform-origin", "top left");
            c.style.setProperty("margin-bottom", `${-h * (1 - z)}px`, "important");
          }
        }
        return;
      }
      // Resto (billetera, perfil): se reduce todo junto; con `stretch` además se ensancha para ocupar todo el ancho de la pantalla: las
      // columnas quedan más anchas, el texto usa menos líneas y la escala final es mayor (se repite hasta estabilizarse).
      const fullW = document.documentElement.clientWidth - 16;
      const left = o.getBoundingClientRect().left;
      let s = 1;
      for (let k = 0; k < 4; k++) {
        const h = i.offsetHeight; // transform no cambia el alto medido
        const next = h > 0 ? Math.min(1, avail / h) : 1;
        if (Math.abs(next - s) < 0.005 && k > 0) break;
        s = next;
        if (s >= 1 || !stretch) break;
        i.style.width = `${fullW / s}px`;
      }
      if (s >= 1) { i.style.width = ""; return; }
      s = Math.min(s, avail / i.offsetHeight); // por si no terminó de estabilizarse
      i.style.transform = stretch ? `translateX(${8 - left}px) scale(${s})` : `scale(${s})`;
      i.style.transformOrigin = stretch ? "top left" : "";
      o.style.height = `${Math.ceil(i.offsetHeight * s)}px`;
    };
    const ro = new ResizeObserver(fit);
    ro.observe(i);
    window.addEventListener("resize", fit);
    wide.addEventListener("change", fit);
    fit();
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", fit);
      wide.removeEventListener("change", fit);
    };
  }, [stretch]);
  return (
    <div ref={outer} className="fit-screen">
      <div ref={inner} className="fit-screen-inner">
        {children}
      </div>
    </div>
  );
}
