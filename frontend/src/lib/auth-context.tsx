"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, setAccessToken } from "./api";
import type { UserResponse, UserRole } from "./types";

const ROLE_ORDER: Record<UserRole, number> = {
  viewer: 1,
  operator: 2,
  admin: 3,
};

interface AuthContextValue {
  user: UserResponse | null;
  loading: boolean;
  viewRole: UserRole;
  setViewRole: (role: UserRole) => void;
  canActAs: (minRole: UserRole) => boolean;
  dryRunMode: boolean;
  setDryRunMode: React.Dispatch<React.SetStateAction<boolean>>;
  killSwitchEnabled: boolean;
  pendingApprovalsCount: number;
  anomalyAlerts: string[];
  refreshSessionStats: () => Promise<void>;
  register: (email: string, password: string) => Promise<UserResponse>;
  login: (email: string, password: string) => Promise<UserResponse>;
  switchDemoRole: (role: UserRole) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const DEV_DEMO_CREDS: Record<UserRole, { email: string; password: string }> = {
  admin: { email: "admin@opscrew.dev", password: "AdminOpsCrew!2026" },
  operator: { email: "operator@opscrew.dev", password: "OperatorOpsCrew!2026" },
  viewer: { email: "viewer@opscrew.dev", password: "ViewerOpsCrew!2026" },
};

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [viewRole, setViewRoleState] = useState<UserRole>("viewer");
  const [dryRunMode, setDryRunMode] = useState(true);
  const [killSwitchEnabled, setKillSwitchEnabled] = useState(false);
  const [pendingApprovalsCount, setPendingApprovalsCount] = useState(0);
  const [anomalyAlerts, setAnomalyAlerts] = useState<string[]>([]);

  const refreshSessionStats = useCallback(async () => {
    try {
      const ov = await api.overview();
      setKillSwitchEnabled(ov.kill_switch_enabled);
      setPendingApprovalsCount(ov.pending_approvals);
      setAnomalyAlerts(ov.anomaly_alerts || []);
    } catch {
      // Unauthenticated or backend offline
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const res = await api.refresh();
        if (!mounted) return;
        setAccessToken(res.access_token);
        setUser(res.user);
        setViewRoleState(res.user.role);
        await refreshSessionStats();
      } catch {
        // Not signed in yet
      } finally {
        if (mounted) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, [refreshSessionStats]);

  const register = useCallback(
    async (email: string, password: string): Promise<UserResponse> => {
      const res = await api.register(email, password);
      setAccessToken(res.access_token);
      setUser(res.user);
      setViewRoleState(res.user.role);
      await refreshSessionStats();
      return res.user;
    },
    [refreshSessionStats]
  );

  const login = useCallback(
    async (email: string, password: string): Promise<UserResponse> => {
      const res = await api.login(email, password);
      setAccessToken(res.access_token);
      setUser(res.user);
      setViewRoleState(res.user.role);
      await refreshSessionStats();
      return res.user;
    },
    [refreshSessionStats]
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setAccessToken(null);
    setUser(null);
    setViewRoleState("viewer");
    setPendingApprovalsCount(0);
  }, []);

  const setViewRole = useCallback(
    (target: UserRole) => {
      if (!user) {
        setViewRoleState(target);
        return;
      }
      // Never escalate UI permissions above authenticated backend role
      if (ROLE_ORDER[target] <= ROLE_ORDER[user.role]) {
        setViewRoleState(target);
      }
    },
    [user]
  );

  const switchDemoRole = useCallback(
    async (role: UserRole) => {
      const devEnabled = process.env.NEXT_PUBLIC_ENABLE_DEV_ROLE_SWITCH === "true";
      if (devEnabled) {
        const creds = DEV_DEMO_CREDS[role];
        await login(creds.email, creds.password);
        return;
      }
      setViewRole(role);
    },
    [login, setViewRole]
  );

  const canActAs = useCallback(
    (minRole: UserRole) => {
      if (!user) return false;
      const effectiveRank = Math.min(ROLE_ORDER[user.role], ROLE_ORDER[viewRole]);
      return effectiveRank >= ROLE_ORDER[minRole];
    },
    [user, viewRole]
  );

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        viewRole,
        setViewRole,
        canActAs,
        dryRunMode,
        setDryRunMode,
        killSwitchEnabled,
        pendingApprovalsCount,
        anomalyAlerts,
        refreshSessionStats,
        register,
        login,
        switchDemoRole,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
