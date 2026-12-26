import React, { useState } from "react";
import { Loader2, X } from "lucide-react";
import { KodraLogo } from "./KodraLogo";
import { forgotPassword, login, signup, type KodraUser } from "../account";

interface Props {
  initialMode?: "login" | "signup";
  onClose: () => void;
  onAuthenticated: (user: KodraUser) => void;
}

/** Mobile-first login / create-account sheet. */
export const AccountModal: React.FC<Props> = ({ initialMode = "login", onClose, onAuthenticated }) => {
  const [mode, setMode] = useState<"login" | "signup" | "forgot">(initialMode);
  const [notice, setNotice] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      if (mode === "forgot") {
        const data = await forgotPassword(email.trim());
        setNotice(
          data?.message ||
            "If an account exists for that email, a password reset link is on its way.",
        );
        return;
      }
      const user =
        mode === "signup"
          ? await signup(email.trim(), password)
          : await login(email.trim(), password);
      onAuthenticated(user);
      onClose();
    } catch (e: any) {
      setError(e?.message || "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const inputClass =
    "w-full min-w-0 rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-3 text-base text-slate-100 placeholder:text-slate-500 focus:border-cyan-500/70 focus:outline-none focus:ring-4 focus:ring-cyan-500/10 sm:text-sm";

  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4">
      <button aria-label="Close" className="absolute inset-0" onClick={onClose} />
      <div className="relative w-full max-w-md rounded-t-3xl border border-slate-800 bg-[#1c1c1c] p-5 shadow-2xl sm:rounded-3xl">
        <button
          onClick={onClose}
          aria-label="Close"
          className="absolute right-3 top-3 rounded-lg p-2 text-slate-400 hover:bg-white/10 hover:text-white"
        >
          <X className="h-5 w-5" />
        </button>
        <div className="flex items-center gap-3">
          <KodraLogo className="h-9 w-9" />
          <div>
            <h2 className="text-lg font-bold text-white">
              {mode === "signup" ? "Create your Kodra account" : mode === "forgot" ? "Reset your password" : "Log in to Kodra"}
            </h2>
            <p className="text-sm text-slate-400">
              {mode === "forgot"
                ? "Enter your account email and we will send you a reset link."
                : "One account for your Kodra subscription and your Kodra API plan."}
            </p>
          </div>
        </div>

        {mode !== "forgot" && (
        <div className="mt-5 grid grid-cols-2 rounded-xl border border-slate-800 bg-slate-950/60 p-1">
          {(["login", "signup"] as const).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              className={`rounded-lg px-3 py-2.5 text-sm font-semibold transition ${
                mode === m ? "bg-cyan-500/15 text-cyan-300" : "text-slate-400 hover:text-white"
              }`}
            >
              {m === "login" ? "Log in" : "Create account"}
            </button>
          ))}
        </div>
        )}

        <div className="mt-4 space-y-3">
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-400" htmlFor="kodra-auth-email">
              Email
            </label>
            <input
              id="kodra-auth-email"
              className={inputClass}
              type="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoCapitalize="off"
              autoComplete="email"
            />
          </div>
          {mode !== "forgot" && (
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-400" htmlFor="kodra-auth-password">
              Password
            </label>
            <input
              id="kodra-auth-password"
              className={inputClass}
              type="password"
              placeholder={mode === "signup" ? "At least 8 characters" : "Your password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && email.trim() && password && !busy) submit();
              }}
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
            />
          </div>
          )}
          {mode === "login" && (
            <button
              type="button"
              onClick={() => { setMode("forgot"); setError(null); setNotice(null); }}
              className="text-sm font-medium text-cyan-300 hover:text-cyan-200"
            >
              Forgot password?
            </button>
          )}
          {notice && (
            <p role="status" className="rounded-xl border border-emerald-800/60 bg-emerald-950/40 px-3.5 py-2.5 text-sm leading-6 text-emerald-300">
              {notice}
            </p>
          )}
          {error && (
            <p role="alert" className="rounded-xl border border-red-800/60 bg-red-950/40 px-3.5 py-2.5 text-sm leading-6 text-red-300">
              {error}
            </p>
          )}
          <button
            onClick={submit}
            disabled={busy || !email.trim() || (mode !== "forgot" && !password)}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-3.5 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
            {mode === "signup" ? "Create account" : mode === "forgot" ? "Send reset link" : "Log in"}
          </button>
          <p className="text-center text-xs leading-5 text-slate-500">
            By continuing, you agree to Kodra&apos;s{" "}
            <a href="/terms" className="font-medium text-cyan-300 hover:text-cyan-200">Terms</a>{" "}
            and{" "}
            <a href="/privacy" className="font-medium text-cyan-300 hover:text-cyan-200">Privacy Policy</a>.
          </p>
          {mode === "forgot" && (
            <button
              type="button"
              onClick={() => { setMode("login"); setError(null); setNotice(null); }}
              className="w-full text-center text-sm font-medium text-cyan-300 hover:text-cyan-200"
            >
              Back to log in
            </button>
          )}
          <p className="text-center text-xs leading-5 text-slate-500">
            Bought a Kodra API plan before? Create the account with the same
            email and your API key will be linked to it.
          </p>
        </div>
      </div>
    </div>
  );
};
