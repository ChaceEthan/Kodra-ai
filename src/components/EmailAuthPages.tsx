import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import { KodraLogo } from "./KodraLogo";
import { resetPassword, verifyEmail } from "../account";

const inputClass =
  "w-full min-w-0 rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-3 text-base text-slate-100 placeholder:text-slate-500 focus:border-cyan-500/70 focus:outline-none focus:ring-4 focus:ring-cyan-500/10 sm:text-sm";
const buttonClass =
  "flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-3.5 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50";

function Shell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center overflow-y-auto bg-[#161616] p-4">
      <div className="w-full max-w-md rounded-3xl border border-slate-800 bg-[#1c1c1c] p-6 shadow-2xl">
        <div className="flex items-center gap-3">
          <KodraLogo className="h-9 w-9" />
          <h1 className="text-lg font-bold text-white">{title}</h1>
        </div>
        <div className="mt-5 space-y-4">{children}</div>
      </div>
    </div>
  );
}

function tokenFromUrl(): string {
  try {
    return new URLSearchParams(window.location.search).get("token") || "";
  } catch {
    return "";
  }
}

/** Landing page for the emailed verification link. */
export const VerifyEmailPage: React.FC<{ onNavigate: (path: string) => void }> = ({ onNavigate }) => {
  const [state, setState] = useState<"working" | "done" | "error">("working");
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // token is single-use; run once
    started.current = true;
    verifyEmail(tokenFromUrl())
      .then(() => setState("done"))
      .catch((e: any) => {
        setError(e?.message || "This verification link is invalid or has expired.");
        setState("error");
      });
  }, []);

  return (
    <Shell title="Verify your email">
      {state === "working" && (
        <p className="flex items-center gap-2 text-sm text-slate-300">
          <Loader2 className="h-4 w-4 animate-spin" /> Verifying your email…
        </p>
      )}
      {state === "done" && (
        <>
          <p className="flex items-start gap-2 text-sm leading-6 text-emerald-300">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0" />
            Your email is verified. Subscriptions and API key linking are now unlocked.
          </p>
          <button className={buttonClass} onClick={() => onNavigate("/app")}>
            Open Kodra
          </button>
        </>
      )}
      {state === "error" && (
        <>
          <p role="alert" className="flex items-start gap-2 text-sm leading-6 text-red-300">
            <XCircle className="mt-0.5 h-5 w-5 shrink-0" /> {error}
          </p>
          <button className={buttonClass} onClick={() => onNavigate("/app")}>
            Open Kodra
          </button>
        </>
      )}
    </Shell>
  );
};

/** Landing page for the emailed password-reset link. */
export const ResetPasswordPage: React.FC<{ onNavigate: (path: string) => void }> = ({ onNavigate }) => {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setError(null);
    if (password.length < 8) return setError("Use a password of at least 8 characters.");
    if (password !== confirm) return setError("The two passwords do not match.");
    setBusy(true);
    try {
      await resetPassword(tokenFromUrl(), password);
      setDone(true);
    } catch (e: any) {
      setError(e?.message || "This reset link is invalid or has expired.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Shell title="Reset your password">
      {done ? (
        <>
          <p className="flex items-start gap-2 text-sm leading-6 text-emerald-300">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0" />
            Password updated. You have been signed out everywhere — log in with your new password.
          </p>
          <button className={buttonClass} onClick={() => onNavigate("/app")}>
            Log in to Kodra
          </button>
        </>
      ) : (
        <>
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-400" htmlFor="kodra-reset-password">
              New password
            </label>
            <input
              id="kodra-reset-password"
              className={inputClass}
              type="password"
              placeholder="At least 8 characters"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="new-password"
            />
          </div>
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-400" htmlFor="kodra-reset-confirm">
              Confirm new password
            </label>
            <input
              id="kodra-reset-confirm"
              className={inputClass}
              type="password"
              placeholder="Repeat the new password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && password && confirm && !busy) submit();
              }}
              autoComplete="new-password"
            />
          </div>
          {error && (
            <p role="alert" className="rounded-xl border border-red-800/60 bg-red-950/40 px-3.5 py-2.5 text-sm leading-6 text-red-300">
              {error}
            </p>
          )}
          <button className={buttonClass} onClick={submit} disabled={busy || !password || !confirm}>
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
            Set new password
          </button>
        </>
      )}
    </Shell>
  );
};
