"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { UserRole } from "@/lib/types";

export default function LoginPage() {
  const router = useRouter();
  const { login, register, switchDemoRole } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("operator@opscrew.dev");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (mode === "register") {
        await register(email, password);
      } else {
        await login(email, password);
      }
      router.push("/");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(typeof err.detail === "string" ? err.detail : "Authentication failed");
      } else {
        setError("Unable to reach authentication server");
      }
    } finally {
      setLoading(false);
    }
  };

  const handleDemo = async (role: UserRole) => {
    setError(null);
    setLoading(true);
    try {
      await switchDemoRole(role);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo login failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="min-h-screen bg-[#FF4D00] text-black pt-28 pb-16 px-6 flex items-center justify-center">
      <div className="w-full max-w-lg bg-white border-2 border-black p-8 space-y-6">
        <div className="border-b-2 border-black pb-4 flex items-center justify-between gap-2">
          <div>
            <div className="font-brutal-mono text-xs uppercase text-black font-bold">
              [ RBAC CONTROL PLANE // JWT + ARGON2ID ]
            </div>
            <h1 className="font-brutal-display text-4xl mt-1">
              {mode === "login" ? "OPERATOR SIGN IN" : "CREATE ACCOUNT"}
            </h1>
          </div>
          <button
            type="button"
            onClick={() => {
              setMode(mode === "login" ? "register" : "login");
              setError(null);
            }}
            className="border-2 border-black px-3 py-1.5 font-brutal-mono text-[11px] uppercase font-bold hover:bg-black hover:text-white transition-colors"
          >
            {mode === "login" ? "REGISTER NEW USER" : "BACK TO SIGN IN"}
          </button>
        </div>

        {error && (
          <div className="bg-black text-[#FF4D00] p-3 border-2 border-black font-brutal-mono text-xs">
            ERROR: {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4 font-brutal-mono text-xs">
          <div>
            <label className="block uppercase font-bold mb-1">EMAIL ADDRESS</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full border-2 border-black bg-white px-3 py-2.5 focus:outline-none focus:bg-[#FF4D00]/10"
            />
          </div>

          <div>
            <label className="block uppercase font-bold mb-1">PASSWORD</label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full border-2 border-black bg-white px-3 py-2.5 focus:outline-none focus:bg-[#FF4D00]/10"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 rounded-full bg-black text-white uppercase font-bold hover:scale-[1.02] transition-transform disabled:opacity-50"
          >
            {loading
              ? "AUTHENTICATING..."
              : mode === "login"
                ? "SIGN IN ->"
                : "CREATE ACCOUNT ->"}
          </button>
        </form>

        {process.env.NEXT_PUBLIC_ENABLE_DEV_ROLE_SWITCH === "true" && (
          <div className="border-t-2 border-black pt-4 space-y-2">
            <div className="font-brutal-mono text-[11px] uppercase font-bold">
              DEV SEEDED RBAC ACCOUNTS:
            </div>
            <div className="flex flex-wrap gap-2">
              {(["viewer", "operator", "admin"] as UserRole[]).map((role) => (
                <button
                  key={role}
                  type="button"
                  onClick={() => handleDemo(role)}
                  className="px-4 py-1.5 rounded-full border-2 border-black bg-[#FF4D00] text-black font-brutal-mono text-xs uppercase font-bold hover:bg-black hover:text-white transition-colors"
                >
                  {role}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
