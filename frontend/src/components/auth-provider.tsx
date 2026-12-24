"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  loginApi,
  logoutAllApi,
  logoutApi,
  refreshSessionApi,
  setAuthMemoryTokens,
  type UserSummary,
} from "@/lib/auth-api";

interface AuthContextValue {
  user: UserSummary | null;
  loading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<UserSummary>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
  setUser: (user: UserSummary | null) => void;
  refreshUser: () => Promise<UserSummary | null>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserSummary | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async (): Promise<UserSummary | null> => {
    try {
      const issued = await refreshSessionApi();
      setUser(issued.user);
      return issued.user;
    } catch {
      setAuthMemoryTokens(null, null);
      setUser(null);
      return null;
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const issued = await refreshSessionApi();
        if (mounted) setUser(issued.user);
      } catch {
        if (mounted) {
          setAuthMemoryTokens(null, null);
          setUser(null);
        }
      } finally {
        if (mounted) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string): Promise<UserSummary> => {
    const issued = await loginApi({ email, password });
    setUser(issued.user);
    return issued.user;
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    await logoutApi();
    setUser(null);
  }, []);

  const logoutAll = useCallback(async (): Promise<void> => {
    await logoutAllApi();
    setUser(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      isAuthenticated: user !== null,
      login,
      logout,
      logoutAll,
      setUser,
      refreshUser,
    }),
    [user, loading, login, logout, logoutAll, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return ctx;
}
