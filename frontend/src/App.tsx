import { useEffect, useState } from "react";
import { BrowserRouter, Link, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";

import { Spinner } from "./components/ui";
import { AuthProvider, useAuth } from "./lib/auth";
import Account from "./pages/Account";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import Workspace from "./pages/Workspace";

type Theme = "light" | "dark";

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      const saved = localStorage.getItem("srs_theme");
      if (saved === "dark" || saved === "light") return saved;
      return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    } catch {
      return "light";
    }
  });

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      localStorage.setItem("srs_theme", theme);
    } catch {
      /* ignore storage errors */
    }
  }, [theme]);

  const toggle = () => setTheme((t) => (t === "dark" ? "light" : "dark"));
  return { theme, toggle };
}

export function ThemeToggle({ theme, onToggle }: { theme: Theme; onToggle: () => void }) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
      title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
      className="btn-secondary px-2.5 py-1.5 text-xs"
    >
      <span aria-hidden>{theme === "dark" ? "☀" : "☾"}</span>
      <span className="hidden sm:inline">{theme === "dark" ? "Light" : "Dark"}</span>
    </button>
  );
}

function Protected() {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <Spinner label="Checking your session" />;
  if (!user) return <Navigate to="/login" state={{ from: loc.pathname }} replace />;
  return <Outlet />;
}

export function MockBanner() {
  const { config } = useAuth();
  if (!config || config.ai_mode !== "mock") return null;
  return (
    <span
      role="note"
      title="Deterministic rule-based provider, not a language model. Set AI_PROVIDER=openai for real analysis."
      className="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-900 dark:border-amber-700/60 dark:bg-amber-950/50 dark:text-amber-200"
    >
      <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-amber-500" />
      <span>MOCK AI MODE</span>
    </span>
  );
}

function Shell({ theme, onToggleTheme }: { theme: Theme; onToggleTheme: () => void }) {
  const { user, logout } = useAuth();
  const initial = (user?.name || user?.email || "?").slice(0, 1).toUpperCase();
  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:p-2">
        Skip to content
      </a>
      <header className="sticky top-0 z-30 border-b border-slate-200/90 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-900/90">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <Link to="/" className="group flex items-center gap-2.5 text-base font-semibold text-brand-900 dark:text-white">
              <span aria-hidden className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-xs font-bold text-white shadow-sm transition-transform group-hover:scale-105">
                SRS
              </span>
              <span>
                AI SRS Generator <span className="font-normal text-slate-500 dark:text-slate-400">with Memory</span>
              </span>
            </Link>
            <div className="hidden md:block">
              <MockBanner />
            </div>
          </div>
          <div className="flex items-center gap-2 text-sm">
            <ThemeToggle theme={theme} onToggle={onToggleTheme} />
            <Link to="/account" className="hidden items-center gap-2 rounded-full border border-slate-200 bg-slate-50 py-1 pl-1.5 pr-3 transition hover:border-brand-300 hover:bg-brand-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:border-brand-500 sm:flex">
              <span aria-hidden className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-100 text-xs font-semibold text-brand-700 dark:bg-brand-900 dark:text-brand-200">
                {initial}
              </span>
              <span className="text-xs font-medium text-slate-700 dark:text-slate-200">{user?.email}</span>
            </Link>
            <button className="btn-secondary py-1.5" onClick={logout}>
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-7xl px-4 py-7">
        <Outlet />
      </main>
    </div>
  );
}

export default function App() {
  const { theme, toggle } = useTheme();
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route element={<Protected />}>
            <Route element={<Shell theme={theme} onToggleTheme={toggle} />}>
              <Route path="/" element={<Dashboard />} />
              <Route path="/account" element={<Account />} />
              <Route path="/projects/:projectId/:tab?" element={<Workspace />} />
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
