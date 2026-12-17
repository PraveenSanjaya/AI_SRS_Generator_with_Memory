import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { MockBanner } from "../App";
import { ErrorBanner, TextInput } from "../components/ui";
import { useAuth } from "../lib/auth";
import { useAction } from "../lib/hooks";

const EMAIL_RX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function Login() {
  const { user, config, notice, devLogin } = useAuth();
  const loc = useLocation();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [touched, setTouched] = useState(false);
  const { busy, error, run } = useAction();

  if (user) return <Navigate to={(loc.state as { from?: string } | null)?.from ?? "/"} replace />;
  const emailError = touched && !EMAIL_RX.test(email) ? "Enter a valid email address." : null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (!EMAIL_RX.test(email)) return;
    await run(() => devLogin(email.trim(), name.trim()));
  };

  return (
    <div className="min-h-screen">
      <MockBanner />
      <div className="mx-auto max-w-md px-4 py-16">
        <h1 className="text-2xl font-semibold text-brand-900">AI SRS Generator with Memory</h1>
        <p className="mt-2 text-sm text-slate-700">Turn messy notes into a traceable Software Requirements Specification.</p>
        {notice && (
          <div role="status" className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            {notice}
          </div>
        )}
        <div className="card mt-6">
          {config && config.auth_mode === "oidc" ? (
            <a className="btn-primary w-full" href="/api/auth/oidc/login">
              Sign in with your organisation account
            </a>
          ) : (
            <form onSubmit={submit} noValidate className="space-y-4" aria-label="Local development sign in">
              <p className="rounded bg-slate-100 p-2 text-xs text-slate-700">
                Local development sign-in: no password or external account. Disabled in production.
              </p>
              <TextInput label="Email" type="email" value={email} onChange={setEmail} required placeholder="you@example.com" />
              {emailError && <p role="alert" className="text-sm text-red-700">{emailError}</p>}
              <TextInput label="Display name (optional)" value={name} onChange={setName} />
              {error && <ErrorBanner message={error} />}
              <button className="btn-primary w-full" disabled={busy} type="submit">
                {busy ? "Signing in…" : "Sign in"}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
