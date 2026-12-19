"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { AuthUser } from "@/lib/types";
import { clearStoredSession, setStoredSession } from "@/lib/api";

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
    try {
      const raw = localStorage.getItem("gst_recon_user");
      if (raw) {
        setUser(JSON.parse(raw) as AuthUser);
      }
    } catch {
      // ignore invalid storage
    } finally {
      setReady(true);
    }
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
