import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

export function Spinner({ className = "" }: { className?: string }) {
  return (
    <svg className={cx("size-4 animate-spin", className)} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

type Variant = "primary" | "copper" | "ghost" | "danger";

const variants: Record<Variant, string> = {
  primary:
    "bg-gradient-to-b from-cyan-300 to-cyan-400 text-ink-950 hover:from-[#f6e6b8] hover:to-cyan-300 shadow-glow-cyan disabled:from-ink-600 disabled:to-ink-600 disabled:text-frost-600 disabled:shadow-none",
  copper:
    "bg-copper-500 text-frost-50 hover:bg-copper-400 shadow-glow-copper disabled:bg-ink-600 disabled:text-frost-600 disabled:shadow-none",
  ghost:
    "bg-ink-800 text-frost-100 ring-1 ring-ink-600 hover:bg-ink-700 hover:ring-ink-500 disabled:text-frost-600",
  danger: "bg-bad/10 text-bad ring-1 ring-bad/40 hover:bg-bad/20 disabled:opacity-50",
};

export function Button({
  variant = "primary",
  loading = false,
  className,
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={cx(
        "relative inline-flex min-h-11 items-center justify-center gap-2 overflow-hidden rounded-xl px-5 text-sm font-semibold",
        "transition duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-300",
        "disabled:cursor-not-allowed",
        variants[variant],
        className,
      )}
    >
      {loading && <Spinner />}
      {children}
    </button>
  );
}

export function LinkButton({
  href,
  variant = "primary",
  children,
  className,
}: {
  href: string;
  variant?: Variant;
  children: ReactNode;
  className?: string;
}) {
  return (
    <a
      href={href}
      className={cx(
        "sheen relative inline-flex min-h-11 items-center justify-center gap-2 overflow-hidden rounded-xl px-5 text-sm font-semibold",
        "transition duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-300",
        variants[variant],
        className,
      )}
    >
      {children}
    </a>
  );
}

export function Card({
  children,
  className,
  as: Tag = "section",
}: {
  children: ReactNode;
  className?: string;
  as?: "section" | "div" | "article";
}) {
  return (
    <Tag
      className={cx(
        "stone-card rounded-2xl border border-ink-700/80 bg-ink-850/80 p-6 shadow-panel",
        className,
      )}
    >
      {children}
    </Tag>
  );
}

const alertStyles = {
  error: "border-bad/40 bg-bad/10 text-[#ffd5d5]",
  ok: "border-ok/40 bg-ok/10 text-[#c9fbe8]",
  info: "border-cyan-500/40 bg-cyan-500/10 text-cyan-300",
  warn: "border-warn/40 bg-warn/10 text-[#ffe9ad]",
} as const;

export function Alert({
  tone = "info",
  title,
  children,
}: {
  tone?: keyof typeof alertStyles;
  title?: string;
  children: ReactNode;
}) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      aria-live={tone === "error" ? "assertive" : "polite"}
      className={cx("rounded-xl border px-4 py-3 text-sm leading-relaxed", alertStyles[tone])}
    >
      {title && <p className="mb-0.5 font-semibold">{title}</p>}
      <div>{children}</div>
    </div>
  );
}

export function Field({
  label,
  hint,
  error,
  id,
  className,
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string; id: string }) {
  const describedBy = [hint ? `${id}-hint` : null, error ? `${id}-err` : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-frost-300">
        {label}
      </label>
      <input
        id={id}
        aria-describedby={describedBy}
        aria-invalid={error ? true : undefined}
        {...rest}
        className={cx(
          "min-h-11 w-full rounded-xl border bg-ink-900 px-3.5 text-base text-frost-50 placeholder:text-frost-600 sm:text-sm",
          "transition focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/30",
          error ? "border-bad/60" : "border-ink-600 hover:border-ink-500",
          className,
        )}
      />
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-frost-500">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-err`} className="text-xs text-bad">
          {error}
        </p>
      )}
    </div>
  );
}

export function Select({
  label,
  id,
  children,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & { label: string; id: string }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-frost-300">
        {label}
      </label>
      <select
        id={id}
        {...rest}
        className="min-h-11 w-full rounded-xl border border-ink-600 bg-ink-900 px-3 text-base text-frost-50 hover:border-ink-500 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/30 sm:text-sm"
      >
        {children}
      </select>
    </div>
  );
}

export function Badge({ children, tone = "cyan" }: { children: ReactNode; tone?: "cyan" | "copper" | "muted" | "ok" }) {
  const tones = {
    cyan: "bg-cyan-500/10 text-cyan-300 ring-cyan-500/30",
    copper: "bg-copper-500/10 text-copper-300 ring-copper-500/30",
    muted: "bg-ink-700 text-frost-300 ring-ink-600",
    ok: "bg-ok/10 text-ok ring-ok/30",
  } as const;
  return (
    <span className={cx("inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1", tones[tone])}>
      {children}
    </span>
  );
}

export function SectionTitle({ eyebrow, title, children }: { eyebrow?: string; title: string; children?: ReactNode }) {
  return (
    <header className="mb-6 lg:mb-3">
      {eyebrow && <p className="mb-1.5 text-[0.7rem] font-bold uppercase tracking-[0.32em] text-cyan-400">{eyebrow}</p>}
      <h1 className="font-serif text-3xl font-semibold tracking-tight text-frost-50 sm:text-[2.6rem] sm:leading-[1.05] lg:text-3xl">{title}</h1>
      <div className="gold-rule mt-3 max-w-xs" aria-hidden="true" />
      {children && <p className="mt-2 max-w-2xl text-sm leading-relaxed text-frost-500">{children}</p>}
    </header>
  );
}
