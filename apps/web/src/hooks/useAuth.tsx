"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { AuthUser } from "@/lib/types";
import { apiFetch, clearStoredSession, getStoredToken, setStoredSession } from "@/lib/api";

interface AuthContextValue {
  user: AuthUser | null;
  ready: boolean;
  loginSession: (token: string, user: AuthUser) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  ready: false,
  loginSession: () => {},
  logout: () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const onExpired = () => {
      clearStoredSession();
      setUser(null);
    };
    window.addEventListener("gst-auth-expired", onExpired);

    const token = getStoredToken();
    if (!token) {
      clearStoredSession();
      setReady(true);
      return () => window.removeEventListener("gst-auth-expired", onExpired);
    }

    let active = true;
    void (async () => {
      try {
        const me = await apiFetch<{
          user_id: number;
          tenant_id: number;
          email: string;
          role: AuthUser["role"];
        }>("/auth/me");
        if (!active) return;
        let cached: Partial<AuthUser> = {};
        try {
          const raw = localStorage.getItem("gst_recon_user");
          if (raw) cached = JSON.parse(raw) as Partial<AuthUser>;
        } catch {
          // ignore invalid stored metadata
        }
        const verified: AuthUser = {
          id: me.user_id,
          tenant_id: me.tenant_id,
          email: me.email,
          role: me.role,
          name: cached.name || me.email.split("@")[0],
          tenant_name: cached.tenant_name || `Tenant #${me.tenant_id}`,
        };
        setStoredSession(token, verified);
        setUser(verified);
      } catch {
        if (!active) return;
        clearStoredSession();
        setUser(null);
      } finally {
        if (active) setReady(true);
      }
    })();

    return () => {
      active = false;
      window.removeEventListener("gst-auth-expired", onExpired);
    };
  }, []);

  const loginSession = (token: string, u: AuthUser) => {
    setStoredSession(token, u);
    setUser(u);
  };

  const logout = () => {
    clearStoredSession();
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, ready, loginSession, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
