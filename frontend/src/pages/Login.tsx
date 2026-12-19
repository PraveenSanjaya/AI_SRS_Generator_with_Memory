import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { MockBanner, ThemeToggle, useTheme } from "../App";
import { ErrorBanner, TextInput } from "../components/ui";
import { useAuth } from "../lib/auth";
import { useAction } from "../lib/hooks";

const EMAIL_RX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const FEATURES = [
  { title: "Multi-Layer Project Memory", desc: "Retains approved requirements, versioned decisions, and conversation history across sessions." },
  { title: "RAG + Evidence Traceability", desc: "Links every extracted requirement to verbatim source quotes and document locations." },
  { title: "Conflict & Clarification Engine", desc: "Flags contradictions automatically and asks focused questions instead of guessing." },
  { title: "16-Section SRS & Exports", desc: "Generates immutable versions with diff comparison, QA review, and DOCX / PDF / Markdown export." },
];

export default function Login() {
  const { user, config, notice, devLogin, passwordLogin, register } = useAuth();
  const { theme, toggle } = useTheme();
  const loc = useLocation();
  const [mode, setMode] = useState<"dev" | "password" | "register">("dev");
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [touched, setTouched] = useState(false);
  const { busy, error, run } = useAction();

  if (user) return <Navigate to={(loc.state as { from?: string } | null)?.from ?? "/"} replace />;
  const emailError = touched && !EMAIL_RX.test(email) ? "Enter a valid email address." : null;
  const pwError = touched && mode !== "dev" && password.length < 8 ? "Password must be at least 8 characters." : null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (!EMAIL_RX.test(email)) return;
    if (mode === "dev") {
      await run(() => devLogin(email.trim(), name.trim()));
    } else if (mode === "password") {
      if (!password) return;
      await run(() => passwordLogin(email.trim(), password));
    } else {
      if (password.length < 8 || !name.trim()) return;
      await run(() => register(email.trim(), name.trim(), password));
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950">
      <div className="mx-auto flex max-w-5xl items-center justify-between px-4 pt-4">
        <MockBanner />
        <ThemeToggle theme={theme} onToggle={toggle} />
      </div>
      <div className="mx-auto grid max-w-5xl items-center gap-10 px-4 py-10 lg:grid-cols-2">
        <div className="space-y-6">
          <div className="inline-flex items-center gap-2.5">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-600 text-xs font-bold text-white shadow">
              SRS
            </div>
            <span className="text-lg font-bold tracking-tight text-brand-900">AI SRS Generator with Memory</span>
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">
            Turn messy project notes into traceable Software Requirements Specifications.
          </h1>
          <p className="text-sm leading-relaxed text-slate-600">
            Built with multi-agent orchestration, hybrid RAG retrieval, conflict detection, and persistent project memory so teams never re-explain decisions.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            {FEATURES.map((f) => (
              <div key={f.title} className="card p-3.5">
                <p className="text-xs font-semibold text-brand-700">{f.title}</p>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">{f.desc}</p>
              </div>
            ))}
          </div>
        </div>

        <div>
          {notice && (
            <div role="status" className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
              {notice}
            </div>
          )}
          <div className="card">
            {config && config.auth_mode === "oidc" ? (
              <a className="btn-primary w-full" href="/api/auth/oidc/login">
                Sign in with your organisation account
              </a>
            ) : (
              <>
                <div className="mb-4 flex gap-1 rounded-lg bg-slate-100 p-1 text-xs font-medium">
                  {(
                    [
                      ["dev", "Quick Dev Sign-In"],
                      ["password", "Password Sign-In"],
                      ["register", "Create Account"],
                    ] as const
                  ).map(([k, label]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => { setMode(k); setTouched(false); }}
                      className={`flex-1 rounded-md px-2.5 py-1.5 transition ${mode === k ? "bg-white text-brand-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <form onSubmit={submit} noValidate className="space-y-4" aria-label="Authentication form">
                  {mode === "dev" && (
                    <p className="rounded-lg bg-slate-100 p-2.5 text-xs text-slate-700">
                      Local development sign-in: enter any email (no password required). Disabled in production.
                    </p>
                  )}
                  <TextInput label="Email" type="email" value={email} onChange={setEmail} required placeholder="you@example.com" />
                  {emailError && <p role="alert" className="text-sm text-red-700">{emailError}</p>}

                  {(mode === "dev" || mode === "register") && (
                    <TextInput
                      label={mode === "dev" ? "Display name (optional)" : "Full name"}
                      value={name}
                      onChange={setName}
                      required={mode === "register"}
                      placeholder="Praveen"
                    />
                  )}

                  {mode !== "dev" && (
                    <>
                      <TextInput label="Password" type="password" value={password} onChange={setPassword} required placeholder="At least 8 characters" />
                      {pwError && <p role="alert" className="text-sm text-red-700">{pwError}</p>}
                    </>
                  )}

                  {error && <ErrorBanner message={error} />}
                  <button className="btn-primary w-full" disabled={busy} type="submit">
                    {busy ? "Please wait…" : mode === "register" ? "Create account" : "Sign in"}
                  </button>

                  {mode === "dev" && (
                    <>
                      <div className="relative py-1 text-center text-xs text-slate-400">
                        <span className="bg-white px-2">or try the pre-seeded workspace</span>
                      </div>
                      <button className="btn-secondary w-full" disabled={busy} type="button" onClick={() => void run(() => devLogin("demo@example.com", "Demo User"))}>
                        Continue as demo@example.com
                      </button>
                    </>
                  )}
                </form>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
