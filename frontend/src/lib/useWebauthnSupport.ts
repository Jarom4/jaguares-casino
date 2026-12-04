"use client";

import { useEffect, useState } from "react";
import { webauthnSupported } from "@/lib/webauthn";

/** Soporte de WebAuthn del navegador. Se calcula tras montar para que el HTML del servidor y el primer render coincidan. */
export function useWebauthnSupport(): boolean | null {
  const [supported, setSupported] = useState<boolean | null>(null);
  useEffect(() => setSupported(webauthnSupported()), []);
  return supported;
}
