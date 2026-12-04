/** Formato de créditos y etiquetas de movimientos. Solo presentación: el servidor decide todo importe y fecha. */

const nf = new Intl.NumberFormat("es-MX");
export const credits = (n: number): string => nf.format(n);
export const signed = (n: number): string => (n > 0 ? `+${nf.format(n)}` : nf.format(n));

export const TYPE_LABELS: Record<string, string> = {
  signup_grant: "Saldo inicial",
  daily_bonus: "Bono diario",
  recovery_topup: "Recarga de recuperación",
  bet_place: "Apuesta reservada",
  bet_settle: "Apuesta liquidada",
  refund: "Reembolso de apuesta",
  surplus_release: "Liberación de excedente",
  admin_adjust: "Ajuste administrativo",
  reversal: "Reversión",
  deposit: "Depósito con tarjeta (prueba)",
  chip_purchase: "Compra de fichas (Mercado Pago)",
  chip_purchase_refund: "Fichas retiradas (pago devuelto)",
};

export const typeLabel = (t: string): string => TYPE_LABELS[t] ?? t;

/** Tiempo restante legible (hh:mm:ss o "1 d 03:12:09"). */
export function remaining(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const d = Math.floor(total / 86400);
  const h = Math.floor((total % 86400) / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const hms = [h, m, s].map((x) => String(x).padStart(2, "0")).join(":");
  return d > 0 ? `${d} d ${hms}` : hms;
}
