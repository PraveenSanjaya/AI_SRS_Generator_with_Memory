import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { api, AUTH_EVENT, clearToken, getToken, setToken } from "./api";
import type { AppConfig } from "./types";

interface User {
  id: string;
  email: string;
  name: string;
  has_password?: boolean;
}
interface AuthState {
  user: User | null;
  config: AppConfig | null;
  loading: boolean;
  notice: string | null;
  devLogin: (email: string, name: string) => Promise<void>;
  passwordLogin: (email: string, password: string) => Promise<void>;
  register: (email: string, name: string, password: string) => Promise<void>;
  refreshUser: () => Promise<void>;
  logout: () => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        setConfig(await api.get<AppConfig>("/api/config"));
      } catch {
        /* config is optional for rendering */
      }
      if (getToken()) {
        try {
          setUser(await api.get<User>("/api/me"));
        } catch {
          /* 401 handled by the auth event */
        }
      }
      setLoading(false);
    })();
    const onFail = (e: Event) => {
      const code = (e as CustomEvent<string>).detail;
      setUser(null);
      setNotice(code === "session_expired" ? "Your session has expired. Please sign in again." : "Please sign in to continue.");
    };
    window.addEventListener(AUTH_EVENT, onFail);
    return () => window.removeEventListener(AUTH_EVENT, onFail);
  }, []);

  const devLogin = useCallback(async (email: string, name: string) => {
    const r = await api.post<{ token: string; user: User }>("/api/auth/dev-login", { email, name });
    setToken(r.token);
    setUser(r.user);
    setNotice(null);
  }, []);

  const passwordLogin = useCallback(async (email: string, password: string) => {
    const r = await api.post<{ token: string; user: User }>("/api/auth/login", { email, password });
    setToken(r.token);
    setUser(r.user);
    setNotice(null);
  }, []);

  const register = useCallback(async (email: string, name: string, password: string) => {
    const r = await api.post<{ token: string; user: User }>("/api/auth/register", { email, name, password });
    setToken(r.token);
    setUser(r.user);
    setNotice(null);
  }, []);

  const refreshUser = useCallback(async () => {
    if (getToken()) setUser(await api.get<User>("/api/me"));
  }, []);

  const logout = useCallback(() => {
    clearToken();
    setUser(null);
    setNotice("You have been signed out.");
  }, []);

  const value = useMemo(
    () => ({ user, config, loading, notice, devLogin, passwordLogin, register, refreshUser, logout }),
    [user, config, loading, notice, devLogin, passwordLogin, register, refreshUser, logout],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
