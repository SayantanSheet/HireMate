"use client";
// HireMate UI kit, built on the design tokens in app/globals.css.
// Every colour comes from a token, so light and dark mode work everywhere.
import {
  AlertCircle, AlertTriangle, CheckCircle2, ChevronLeft, Inbox, Info, Loader2, RotateCw, X, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import {
  cloneElement, createContext, isValidElement, useCallback, useContext, useEffect, useId, useMemo, useRef, useState,
  type ButtonHTMLAttributes, type InputHTMLAttributes, type KeyboardEvent, type ReactElement, type ReactNode,
  type TextareaHTMLAttributes,
} from "react";

/** Join class names, skipping falsy values. */
export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

/* ------------------------------------------------------------------ */
/* Button                                                              */
/* ------------------------------------------------------------------ */
type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md" | "lg" | "icon";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-accent text-accent-fg shadow-xs hover:bg-accent-hover",
  secondary: "border border-border bg-surface text-fg shadow-xs hover:bg-surface-2",
  ghost: "text-fg-muted hover:bg-surface-3 hover:text-fg",
  danger: "bg-danger-solid text-white shadow-xs hover:bg-danger-solid-hover",
};
const SIZES: Record<Size, string> = {
  sm: "h-8 gap-1.5 px-3 text-caption font-medium",
  md: "h-9 gap-2 px-3.5 text-body font-medium",
  lg: "h-10 gap-2 px-4 text-body font-medium",
  icon: "h-9 w-9",
};

export function Button({ variant = "primary", size = "md", loading = false, className = "", children, disabled, type = "button", ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size; loading?: boolean }) {
  return (
    <button
      {...rest}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cx(
        "inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap rounded-lg transition-colors",
        "disabled:cursor-not-allowed disabled:opacity-50 [&_svg]:h-4 [&_svg]:w-4 [&_svg]:shrink-0",
        VARIANTS[variant], SIZES[size], className)}
    >
      {loading && <Loader2 className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

/* ------------------------------------------------------------------ */
/* Card                                                                */
/* ------------------------------------------------------------------ */
export function Card({ title, description, actions, children, className = "", padded = true }:
  { title?: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={cx("rounded-xl border border-border bg-surface shadow-card", className)}>
      {(title || actions) && (
        <div className={cx("flex flex-wrap items-start justify-between gap-x-4 gap-y-2", padded ? "px-5 pt-4" : "px-5 py-4")}>
          <div className="min-w-0">
            {title && <h2 className="text-section text-fg">{title}</h2>}
            {description && <p className="mt-0.5 text-caption text-fg-subtle">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={padded ? (title || actions ? "px-5 pb-5 pt-3" : "p-5") : ""}>{children}</div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* Badge / Pill                                                        */
/* ------------------------------------------------------------------ */
export type Tone = "neutral" | "accent" | "success" | "warning" | "danger" | "info"
  | "slate" | "green" | "amber" | "rose" | "blue";   // legacy names still accepted
const TONES: Record<Tone, string> = {
  neutral: "border-border bg-surface-2 text-fg-muted",
  accent: "border-transparent bg-accent-soft text-accent-soft-fg",
  success: "border-transparent bg-success-soft text-success-soft-fg",
  warning: "border-transparent bg-warning-soft text-warning-soft-fg",
  danger: "border-transparent bg-danger-soft text-danger-soft-fg",
  info: "border-transparent bg-info-soft text-info-soft-fg",
  slate: "", green: "", amber: "", rose: "", blue: "",
};
const LEGACY: Partial<Record<Tone, Tone>> = { slate: "neutral", green: "success", amber: "warning", rose: "danger", blue: "accent" };

export function Badge({ children, tone = "neutral", icon: Icon, className = "" }:
  { children: ReactNode; tone?: Tone; icon?: LucideIcon; className?: string }) {
  const t = LEGACY[tone] ?? tone;
  return (
    <span className={cx("inline-flex max-w-full items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-caption font-medium",
      TONES[t], className)}>
      {Icon && <Icon className="h-3 w-3 shrink-0" aria-hidden />}
      {children}
    </span>
  );
}
/** Old name, same component. */
export const Pill = Badge;

/* ------------------------------------------------------------------ */
/* Scores                                                              */
/* ------------------------------------------------------------------ */
/** Same thresholds as before: >= 75 good, >= 50 fair, below 50 weak. */
export function scoreTone(score: number): "success" | "warning" | "danger" {
  return score >= 75 ? "success" : score >= 50 ? "warning" : "danger";
}

export function ScoreBadge({ score }: { score: number | null | undefined }) {
  if (score === null || score === undefined) return <Badge>not scored</Badge>;
  return <Badge tone={scoreTone(score)}>{score}/100</Badge>;
}

/** Circular score indicator (SVG). */
export function ScoreRing({ score, size = 56, stroke = 5, className = "" }:
  { score: number | null | undefined; size?: number; stroke?: number; className?: string }) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const has = score !== null && score !== undefined;
  const pct = has ? Math.max(0, Math.min(100, score)) : 0;
  const color = has ? `var(--${scoreTone(score)})` : "var(--border-input)";
  return (
    <span role="img" aria-label={has ? `Match score ${score} out of 100` : "Not scored"}
      className={cx("relative inline-flex shrink-0 items-center justify-center", className)} style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90" aria-hidden>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--surface-3)" strokeWidth={stroke}
          strokeDasharray={has ? undefined : "3 4"} />
        {has && (
          <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round"
            strokeDasharray={c} strokeDashoffset={c * (1 - pct / 100)} className="transition-[stroke-dashoffset] duration-200" />
        )}
      </svg>
      <span className="absolute font-semibold tabular-nums text-fg" style={{ fontSize: Math.round(size * 0.3) }}>
        {has ? score : "–"}
      </span>
    </span>
  );
}

/* ------------------------------------------------------------------ */
/* Form fields                                                         */
/* ------------------------------------------------------------------ */
export const inputClass = cx(
  "block w-full rounded-lg border border-border-input bg-surface px-3 py-2 text-body text-fg shadow-xs",
  "placeholder:text-fg-subtle focus:border-accent disabled:cursor-not-allowed disabled:opacity-60",
  "aria-[invalid=true]:border-danger",
);

export function Input({ className = "", ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...rest} className={cx(inputClass, "h-9", className)} />;
}

export function Textarea({ className = "", ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...rest} className={cx(inputClass, "min-h-20 leading-relaxed", className)} />;
}

/** Label + control + hint/error, wired together for screen readers. */
export function Field({ label, hint, error, children, htmlFor }:
  { label: ReactNode; hint?: ReactNode; error?: ReactNode; children: ReactNode; htmlFor?: string }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-caption font-medium text-fg-muted">{label}</label>
      {children}
      {error ? <p className="text-caption text-danger" role="alert">{error}</p>
        : hint ? <p className="text-caption text-fg-subtle">{hint}</p> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Tabs (WAI-ARIA tabs: arrow keys, Home, End)                          */
/* ------------------------------------------------------------------ */
export function Tabs<T extends string>({ items, value, onChange, label, children, className = "" }: {
  items: { value: T; label: ReactNode; icon?: LucideIcon }[];
  value: T; onChange: (v: T) => void; label: string; children?: ReactNode; className?: string;
}) {
  const base = useId();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  function onKey(e: KeyboardEvent, i: number) {
    const last = items.length - 1;
    const next = e.key === "ArrowRight" ? (i === last ? 0 : i + 1) : e.key === "ArrowLeft" ? (i === 0 ? last : i - 1)
      : e.key === "Home" ? 0 : e.key === "End" ? last : null;
    if (next === null) return;
    e.preventDefault();
    const item = items[next];
    if (item) { onChange(item.value); refs.current[next]?.focus(); }
  }
  return (
    <div className={className}>
      <div role="tablist" aria-label={label} className="inline-flex max-w-full gap-1 overflow-x-auto rounded-lg border border-border bg-surface-2 p-1">
        {items.map((it, i) => {
          const on = it.value === value;
          const Icon = it.icon;
          return (
            <button key={it.value} ref={(el) => { refs.current[i] = el; }} type="button" role="tab"
              id={`${base}-tab-${it.value}`} aria-selected={on} aria-controls={`${base}-panel`} tabIndex={on ? 0 : -1}
              onClick={() => onChange(it.value)} onKeyDown={(e) => onKey(e, i)}
              className={cx("inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md px-3 text-body font-medium transition-colors",
                on ? "bg-surface text-fg shadow-xs" : "text-fg-muted hover:text-fg")}>
              {Icon && <Icon className="h-4 w-4" aria-hidden />}
              {it.label}
            </button>
          );
        })}
      </div>
      {children !== undefined && (
        <div role="tabpanel" id={`${base}-panel`} aria-labelledby={`${base}-tab-${value}`} className="mt-4">{children}</div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Loading: skeletons (spinner kept for buttons and live badges)        */
/* ------------------------------------------------------------------ */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div aria-hidden className={cx("animate-pulse rounded-md bg-surface-3", className)} />;
}

export function SkeletonText({ lines = 3, className = "" }: { lines?: number; className?: string }) {
  return (
    <div className={cx("space-y-2", className)} aria-hidden>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cx("h-3.5", i === lines - 1 ? "w-3/5" : "w-full")} />
      ))}
    </div>
  );
}

export function Spinner({ small = false, className = "" }: { small?: boolean; className?: string }) {
  return <Loader2 aria-label="loading" className={cx("animate-spin", small ? "h-3.5 w-3.5" : "h-5 w-5", className)} />;
}

/** Generic page/section loading state: a skeleton card plus text for screen readers. */
export function Loading({ text = "Loading..." }: { text?: string }) {
  return (
    <div role="status" className="space-y-4">
      <span className="sr-only">{text}</span>
      <div className="rounded-xl border border-border bg-surface p-5 shadow-card">
        <Skeleton className="mb-4 h-4 w-40" />
        <SkeletonText lines={4} />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Empty and error states                                              */
/* ------------------------------------------------------------------ */
export function EmptyState({ icon: Icon = Inbox, title, children, action, className = "" }:
  { icon?: LucideIcon; title: ReactNode; children?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cx("flex flex-col items-center rounded-xl border border-dashed border-border bg-surface px-6 py-10 text-center", className)}>
      <span className="mb-3 inline-flex h-11 w-11 items-center justify-center rounded-full bg-accent-soft text-accent-soft-fg">
        <Icon className="h-5 w-5" aria-hidden />
      </span>
      <p className="text-section text-fg">{title}</p>
      {children && <div className="mt-1 max-w-sm text-body text-fg-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
/** Old name, same component. */
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <EmptyState title={title}>{children}</EmptyState>;
}

export function ErrorBox({ message, onRetry, title = "Something went wrong" }:
  { message: string; onRetry?: () => void; title?: string }) {
  return (
    <div role="alert" className="flex flex-wrap items-start gap-3 rounded-xl border border-danger/30 bg-danger-soft p-4 text-danger-soft-fg">
      <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-body font-semibold">{title}</p>
        <p className="text-body break-words">{message}</p>
      </div>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}><RotateCw aria-hidden />Try again</Button>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Page top bar: title, subtitle, main action(s). Sticky on desktop.    */
/* Pages put their content in <PageBody> below it.                     */
/* ------------------------------------------------------------------ */
export function PageHeader({ title, subtitle, actions, back }: {
  title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; back?: { href: string; label: string };
}) {
  return (
    // full-bleed bar (negative margin cancels the shell padding, padding restores it), content
    // in the same max-w-6xl column as <PageBody>, so titles line up with the cards below
    <div className="z-20 -mx-4 mb-6 border-b border-border bg-bg/85 px-4 backdrop-blur sm:-mx-6 sm:px-6 lg:sticky lg:top-0 lg:-mx-8 lg:px-8">
      <div className="mx-auto flex max-w-6xl flex-wrap items-end justify-between gap-x-6 gap-y-3 py-5">
        <div className="min-w-0">
          {back && (
            <Link href={back.href} className="mb-1 inline-flex items-center gap-1 rounded text-caption font-medium text-fg-subtle hover:text-fg">
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden />{back.label}
            </Link>
          )}
          <h1 className="text-title text-fg break-words">{title}</h1>
          {subtitle && <div className="mt-1 text-body text-fg-muted">{subtitle}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function PageBody({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={cx("mx-auto max-w-6xl space-y-6", className)}>{children}</div>;
}

/** Old API: a top bar without actions. */
export function PageTitle({ title, subtitle }: { title: string; subtitle?: string }) {
  return <PageHeader title={title} subtitle={subtitle} />;
}

/* ------------------------------------------------------------------ */
/* Tooltip (hover + keyboard focus)                                     */
/* ------------------------------------------------------------------ */
export function Tooltip({ content, children, side = "top" }: { content: ReactNode; children: ReactNode; side?: "top" | "bottom" }) {
  const id = useId();
  const trigger = isValidElement(children)
    ? cloneElement(children as ReactElement<{ "aria-describedby"?: string }>, { "aria-describedby": id })
    : children;
  return (
    <span className="group/tt relative inline-flex">
      {trigger}
      <span role="tooltip" id={id}
        className={cx("pointer-events-none absolute left-1/2 z-50 -translate-x-1/2 whitespace-nowrap rounded-md bg-fg px-2 py-1",
          "text-caption font-medium text-bg opacity-0 shadow-pop transition-opacity duration-150",
          "group-hover/tt:opacity-100 group-focus-within/tt:opacity-100",
          side === "top" ? "bottom-full mb-2" : "top-full mt-2")}>
        {content}
      </span>
    </span>
  );
}

/* ------------------------------------------------------------------ */
/* Modal / Drawer (native <dialog>: focus trap, Esc, top layer)        */
/* ------------------------------------------------------------------ */
export function Modal({ open, onClose, title, description, children, footer, variant = "dialog" }: {
  open: boolean; onClose: () => void; title: ReactNode; description?: ReactNode;
  children: ReactNode; footer?: ReactNode; variant?: "dialog" | "drawer";
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  const drawer = variant === "drawer";
  return (
    <dialog ref={ref} aria-labelledby={titleId}
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      onClose={() => { if (open) onClose(); }}
      onClick={(e) => { if (e.target === ref.current) onClose(); }}   // click on the backdrop
      className={cx("hm-dialog border border-border bg-surface p-0 text-fg shadow-pop",
        drawer ? "hm-drawer my-0 ml-auto mr-0 h-dvh max-h-dvh w-full max-w-lg rounded-none border-y-0 border-r-0"
          : "m-auto w-[calc(100%-2rem)] max-w-lg rounded-xl")}>
      <div className={cx("flex flex-col", drawer ? "h-full" : "max-h-[85dvh]")}>
        <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <h2 id={titleId} className="text-section text-fg">{title}</h2>
            {description && <p className="mt-0.5 text-caption text-fg-subtle">{description}</p>}
          </div>
          <Button variant="ghost" size="icon" aria-label="Close" onClick={onClose} className="-mr-2 -mt-1"><X aria-hidden /></Button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-border px-5 py-3">{footer}</div>}
      </div>
    </dialog>
  );
}

/* ------------------------------------------------------------------ */
/* Toasts                                                              */
/* ------------------------------------------------------------------ */
type ToastTone = "success" | "error" | "info";
type ToastItem = { id: number; tone: ToastTone; title: string; description?: string };
type ToastApi = { success: (title: string, description?: string) => void; error: (title: string, description?: string) => void; info: (title: string, description?: string) => void };

const ToastContext = createContext<ToastApi | null>(null);
const TOAST_STYLE: Record<ToastTone, { Icon: LucideIcon; color: string }> = {
  success: { Icon: CheckCircle2, color: "text-success" },
  error: { Icon: AlertTriangle, color: "text-danger" },
  info: { Icon: Info, color: "text-info" },
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const dismiss = useCallback((id: number) => setItems((xs) => xs.filter((t) => t.id !== id)), []);
  const push = useCallback((tone: ToastTone, title: string, description?: string) => {
    const id = nextId.current++;
    setItems((xs) => [...xs.slice(-3), { id, tone, title, description }]);
    setTimeout(() => dismiss(id), tone === "error" ? 7000 : 4500);
  }, [dismiss]);
  const api = useMemo<ToastApi>(() => ({
    success: (t, d) => push("success", t, d), error: (t, d) => push("error", t, d), info: (t, d) => push("info", t, d),
  }), [push]);
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div aria-live="polite" aria-relevant="additions"
        className="pointer-events-none fixed inset-x-0 bottom-0 z-[60] flex flex-col items-center gap-2 p-4 sm:inset-x-auto sm:right-0 sm:items-end">
        {items.map((t) => {
          const { Icon, color } = TOAST_STYLE[t.tone];
          return (
            <div key={t.id} role={t.tone === "error" ? "alert" : "status"}
              className="pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-xl border border-border bg-surface p-3.5 shadow-pop [animation:hm-toast_180ms_ease-out]">
              <Icon className={cx("mt-0.5 h-5 w-5 shrink-0", color)} aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="text-body font-medium text-fg">{t.title}</p>
                {t.description && <p className="text-caption text-fg-muted">{t.description}</p>}
              </div>
              <button type="button" aria-label="Dismiss notification" onClick={() => dismiss(t.id)}
                className="-m-1 rounded-md p-1 text-fg-subtle hover:bg-surface-3 hover:text-fg">
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

const NO_TOASTS: ToastApi = { success: () => {}, error: () => {}, info: () => {} };
/** toast.success("Saved"), toast.error("Could not save", message) */
export function useToast(): ToastApi {
  return useContext(ToastContext) ?? NO_TOASTS;
}
