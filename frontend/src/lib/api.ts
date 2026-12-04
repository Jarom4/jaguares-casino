/** Cliente HTTP del navegador. Mismo origen (Caddy), cookies HttpOnly, token CSRF por sesión. */

export class ApiError extends Error {
  status: number;
  code: string;
  retryAfter?: number;
  reason?: string;
  availableAt?: string;

  constructor(status: number, code: string, message: string, extra?: { retryAfter?: number; reason?: string; availableAt?: string }) {
    super(message);
    this.status = status;
    this.code = code;
    this.retryAfter = extra?.retryAfter;
    this.reason = extra?.reason;
    this.availableAt = extra?.availableAt;
  }
}

type Options = {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  csrf?: string | null;
  idempotencyKey?: string;
};

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.csrf) headers["X-CSRF-Token"] = opts.csrf;
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;

  let res: Response;
  try {
    res = await fetch(path, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "network", "No se pudo conectar con el servidor. Revisa que Jaguares esté en marcha.");
  }

  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string; retry_after?: number; reason?: string; available_at?: string } } | null)?.error;
    throw new ApiError(res.status, err?.code ?? "error", err?.message ?? "Ocurrió un error inesperado.", {
      retryAfter: err?.retry_after,
      reason: err?.reason,
      availableAt: err?.available_at,
    });
  }
  return data as T;
}

/** Lee el token de un enlace de correo (#token=...) y lo borra de la barra de direcciones. */
export function takeTokenFromHash(): string | null {
  const match = /(?:^#|&)token=([A-Za-z0-9_-]+)/.exec(window.location.hash);
  if (!match) return null;
  window.history.replaceState(null, "", window.location.pathname);
  return match[1];
}
