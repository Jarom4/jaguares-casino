"use client";

import { useEffect, useState } from "react";

/** Coincidencia de una consulta de medios (solo para elegir la disposición visual). */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(false);
  useEffect(() => {
    const q = window.matchMedia(query);
    setMatches(q.matches);
    const on = () => setMatches(q.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, [query]);
  return matches;
}
