"use client";

import { createContext, useContext, type ReactNode } from "react";
import type { Me } from "@/lib/types";

const Ctx = createContext<Me | null>(null);

/** Entrega al cliente la identidad que el servidor ya resolvió (solo lectura; el backend decide los permisos). */
export function SessionProvider({ me, children }: { me: Me | null; children: ReactNode }) {
  return <Ctx.Provider value={me}>{children}</Ctx.Provider>;
}

export function useMe(): Me | null {
  return useContext(Ctx);
}

export function useCsrf(): string | null {
  return useContext(Ctx)?.csrf_token ?? null;
}
