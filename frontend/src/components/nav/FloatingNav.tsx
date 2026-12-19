"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Keyboard, LogIn, LogOut, Menu, X } from "lucide-react";
import { useAuth } from "@/lib/auth-context";

export function FloatingNav() {
  const pathname = usePathname();
  const { user, pendingApprovalsCount, killSwitchEnabled, logout } = useAuth();
  const [showShortcuts, setShowShortcuts] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const navLinks = [
    { href: "/#crew", label: "CREW" },
    { href: "/#pipeline", label: "PIPELINE" },
    { href: "/#console", label: "CONSOLE" },
    { href: "/approvals", label: `APPROVALS (${pendingApprovalsCount})` },
    { href: "/runs/new", label: "DEPLOY" },
    { href: "/integrations", label: "100 APPS" },
    { href: "/docs", label: "DOCS" },
  ];

  if (user?.role === "admin") {
    navLinks.push({ href: "/settings", label: "SETTINGS" });
  }

  return (
    <>
      <header className="fixed top-0 left-0 right-0 z-50 px-4 md:px-8 py-4 flex items-center justify-between gap-3 pointer-events-none">
        <Link
          href="/"
          className="pointer-events-auto font-brutal-display text-sm md:text-base bg-black text-white border-2 border-black px-4 py-2 hover:bg-white hover:text-black transition-colors whitespace-nowrap"
        >
          OPS//CREW
        </Link>

        <nav
          aria-label="Primary Navigation"
          className="pointer-events-auto hidden lg:flex items-center gap-1 bg-black rounded-full p-1.5 shadow-[0_10px_24px_rgba(0,0,0,0.28)]"
        >
          {navLinks.map((item) => {
            const active =
              item.href !== "/" && !item.href.startsWith("/#") && pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`font-brutal-mono text-[12px] uppercase px-3.5 py-1.5 rounded-full transition-colors whitespace-nowrap ${
                  active
                    ? "bg-[#FF4D00] text-black font-bold"
                    : "text-white hover:bg-white hover:text-black"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="pointer-events-auto flex items-center gap-2">
          <Link
            href="/#console"
            title={killSwitchEnabled ? "SYSTEM HALTED (Kill Switch Active)" : "System Operational"}
            className="w-10 h-10 rounded-full bg-black text-white border-2 border-black flex items-center justify-center hover:scale-110 transition-transform"
          >
            <span
              className={`w-3 h-3 rounded-full ${
                killSwitchEnabled ? "bg-[#FF4D00] animate-ping" : "bg-[#FF4D00]"
              }`}
            />
          </Link>

          <button
            type="button"
            onClick={() => setShowShortcuts(true)}
            title="Keyboard Shortcuts"
            aria-label="Keyboard Shortcuts"
            className="hidden sm:flex w-10 h-10 rounded-full bg-black text-white border-2 border-black items-center justify-center hover:scale-110 transition-transform"
          >
            <Keyboard className="w-4 h-4" />
          </button>

          {user ? (
            <button
              type="button"
              onClick={() => logout()}
              title={`Signed in as ${user.email} (${user.role.toUpperCase()}) — Sign out`}
              className="h-10 px-3.5 rounded-full bg-black text-white border-2 border-black flex items-center gap-2 font-brutal-mono text-[11px] uppercase hover:scale-110 transition-transform"
            >
              <Activity className="w-3.5 h-3.5 text-[#FF4D00]" />
              <span className="hidden sm:inline">{user.role}</span>
              <LogOut className="w-3.5 h-3.5" />
            </button>
          ) : (
            <Link
              href="/login"
              title="Sign in"
              className="h-10 px-4 rounded-full bg-black text-white border-2 border-black flex items-center gap-1.5 font-brutal-mono text-[11px] uppercase hover:scale-110 transition-transform"
            >
              <LogIn className="w-3.5 h-3.5" />
              <span>LOGIN</span>
            </Link>
          )}

          <button
            type="button"
            onClick={() => setMobileMenuOpen((v) => !v)}
            aria-label="Toggle Navigation Menu"
            className="lg:hidden w-10 h-10 rounded-full bg-black text-white border-2 border-black flex items-center justify-center hover:scale-110 transition-transform"
          >
            {mobileMenuOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
          </button>
        </div>
      </header>

      {mobileMenuOpen && (
        <div className="fixed inset-x-4 top-20 z-50 lg:hidden bg-black text-white border-2 border-black p-4 space-y-2 shadow-[0_10px_24px_rgba(0,0,0,0.28)]">
          {navLinks.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              onClick={() => setMobileMenuOpen(false)}
              className="block px-4 py-2.5 border border-white/20 font-brutal-mono text-xs uppercase hover:bg-[#FF4D00] hover:text-black transition-colors"
            >
              {item.label}
            </Link>
          ))}
        </div>
      )}

      {showShortcuts && (
        <div className="fixed inset-0 z-[100] bg-black/80 flex items-center justify-center p-4">
          <div className="bg-[#FF4D00] text-black border-2 border-black max-w-lg w-full p-6">
            <div className="flex items-center justify-between border-b-2 border-black pb-3 mb-4">
              <h2 className="font-brutal-display text-2xl">GLOBAL KEYBOARD SHORTCUTS</h2>
              <button
                type="button"
                onClick={() => setShowShortcuts(false)}
                className="w-9 h-9 rounded-full bg-black text-white flex items-center justify-center hover:scale-110 transition-transform"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-2 font-brutal-mono text-xs">
              {[
                { key: "L", action: "Launch simulated crew run", guard: "OPERATOR / ADMIN" },
                { key: "A", action: "Approve paused WAITING_APPROVAL run", guard: "OPERATOR / ADMIN" },
                { key: "R", action: "Reject paused run & cancel", guard: "OPERATOR / ADMIN" },
                { key: "D", action: "Toggle Dry-Run / Simulation Mode", guard: "ALL ROLES" },
                { key: "K", action: "Toggle Emergency Kill Switch", guard: "ADMIN ONLY" },
              ].map((row) => (
                <div
                  key={row.key}
                  className="flex items-center justify-between bg-black text-white p-3 border-2 border-black"
                >
                  <div className="flex items-center gap-3">
                    <span className="bg-[#FF4D00] text-black font-bold px-2.5 py-1 border border-black">
                      [{row.key}]
                    </span>
                    <span>{row.action}</span>
                  </div>
                  <span className="text-[10px] text-[#FF4D00]">{row.guard}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
