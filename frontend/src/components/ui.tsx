import { useId, type ReactNode } from "react";

import type { Loaded } from "../lib/hooks";

const TONES: Record<string, string> = {
  green: "bg-green-100 text-green-900 border-green-300 dark:bg-emerald-950/80 dark:text-emerald-200 dark:border-emerald-700/70",
  amber: "bg-amber-100 text-amber-900 border-amber-300 dark:bg-amber-950/80 dark:text-amber-200 dark:border-amber-700/70",
  red: "bg-red-100 text-red-900 border-red-300 dark:bg-red-950/80 dark:text-red-200 dark:border-red-700/70",
  blue: "bg-blue-100 text-blue-900 border-blue-300 dark:bg-blue-950/80 dark:text-blue-200 dark:border-blue-700/70",
  slate: "bg-slate-100 text-slate-800 border-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-600",
  purple: "bg-purple-100 text-purple-900 border-purple-300 dark:bg-purple-950/80 dark:text-purple-200 dark:border-purple-700/70",
};
const STATUS_TONE: Record<string, string> = {
  approved: "green", processed: "green", succeeded: "green", answered: "green", active: "green", created: "green",
  reconciled: "green", skipped_existing: "slate",
  draft: "slate", pending: "slate", queued: "slate", open: "amber", deferred: "amber", needs_clarification: "amber",
  processing: "blue", running: "blue", proposed: "amber", retry: "amber", no_text: "amber", partial: "amber",
  rejected: "red", failed: "red", superseded: "slate",
};

export function Badge({ children, tone }: { children: ReactNode; tone?: keyof typeof TONES }) {
  return <span className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${TONES[tone ?? "slate"]}`}>{children}</span>;
}
export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "slate"}>{status.replace(/_/g, " ")}</Badge>;
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-800">
        {label}
      </label>
      {children(id)}
      {hint && <p className="mt-1 text-xs text-slate-600">{hint}</p>}
    </div>
  );
}

export function TextInput({ label, value, onChange, hint, type = "text", required, placeholder }: {
  label: string; value: string; onChange: (v: string) => void; hint?: string; type?: string; required?: boolean; placeholder?: string;
}) {
  return (
    <Field label={label} hint={hint}>
      {(id) => <input id={id} className="input" type={type} value={value} required={required} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />}
    </Field>
  );
}

export function TextArea({ label, value, onChange, rows = 4, hint }: { label: string; value: string; onChange: (v: string) => void; rows?: number; hint?: string }) {
  return (
    <Field label={label} hint={hint}>
      {(id) => <textarea id={id} className="input font-mono" rows={rows} value={value} onChange={(e) => onChange(e.target.value)} />}
    </Field>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 py-6 text-sm text-slate-700">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-400 border-t-transparent" aria-hidden />
      {label}…
    </div>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
      <span>{message}</span>
      {onRetry && (
        <button className="btn-secondary" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
      <p className="font-medium text-slate-900">{title}</p>
      {children && <div className="mt-2 text-sm text-slate-700">{children}</div>}
    </div>
  );
}

/** Renders loading / error(with retry) / empty / content for a useLoad result. */
export function LoadState<T>({ state, isEmpty, empty, children }: {
  state: Loaded<T>; isEmpty?: (d: T) => boolean; empty?: ReactNode; children: (d: T) => ReactNode;
}) {
  if (state.error && !state.data) return <ErrorBanner message={state.error.message} onRetry={() => void state.reload()} />;
  if (state.loading && !state.data) return <Spinner />;
  if (!state.data) return null;
  if (isEmpty?.(state.data)) return <>{empty}</>;
  return (
    <>
      {state.error && <ErrorBanner message={state.error.message} onRetry={() => void state.reload()} />}
      {children(state.data)}
    </>
  );
}

export function Section({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}
