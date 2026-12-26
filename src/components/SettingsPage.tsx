import React, { useState } from "react";
import {
  BadgeCheck,
  CreditCard,
  KeyRound,
  LogIn,
  LogOut,
  Mail,
  MailWarning,
  Settings as SettingsIcon,
  ShieldCheck,
} from "lucide-react";
import { forgotPassword, planLabel, resendVerification, type KodraUser } from "../account";
import type { BillingSection } from "../tools";

interface SettingsPageProps {
  user: KodraUser | null;
  onOpenAccount: () => void;
  onOpenBilling: (section: BillingSection) => void;
  onLogout: () => void;
}

type SendState = "idle" | "sending" | "sent" | "error";

const card =
  "rounded-2xl border border-white/10 bg-white/[0.03] p-4 sm:p-5";
const primaryButton =
  "inline-flex items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-60";
const ghostButton =
  "inline-flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/5 px-4 py-2.5 text-sm font-semibold text-slate-200 transition-colors hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-60";

/**
 * Account settings: email verification, password reset, plans, logout.
 * Verification state lives here — never as a banner over the chat.
 */
export const SettingsPage: React.FC<SettingsPageProps> = ({
  user,
  onOpenAccount,
  onOpenBilling,
  onLogout,
}) => {
  const [verifyState, setVerifyState] = useState<SendState>("idle");
  const [resetState, setResetState] = useState<SendState>("idle");

  const resendVerify = async () => {
    setVerifyState("sending");
    try {
      await resendVerification();
      setVerifyState("sent");
    } catch {
      setVerifyState("error");
    }
  };

  const sendReset = async () => {
    if (!user) return;
    setResetState("sending");
    try {
      await forgotPassword(user.email);
      setResetState("sent");
    } catch {
      setResetState("error");
    }
  };

  return (
    <div className="mx-auto w-full max-w-2xl">
      <div className="flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-300">
          <SettingsIcon className="h-5 w-5" />
        </span>
        <div>
          <h1 className="text-lg font-semibold text-white">Settings</h1>
          <p className="text-sm text-slate-400">Your account, email and password.</p>
        </div>
      </div>

      {!user ? (
        <div className={`${card} mt-6`}>
          <h2 className="flex items-center gap-2 text-[15px] font-semibold text-white">
            <LogIn className="h-[18px] w-[18px] text-cyan-400" /> Account
          </h2>
          <p className="mt-2 text-sm leading-relaxed text-slate-400">
            You are not logged in. Log in to manage your email, password and
            subscriptions. Chats you make while logged out stay separate from
            any account's chats on this device.
          </p>
          <button type="button" onClick={onOpenAccount} className={`${primaryButton} mt-4 w-full sm:w-auto`}>
            Log in / Create account
          </button>
        </div>
      ) : (
        <div className="mt-6 space-y-4">
          {/* Account + email verification */}
          <section className={card} aria-labelledby="settings-account">
            <h2 id="settings-account" className="flex items-center gap-2 text-[15px] font-semibold text-white">
              <Mail className="h-[18px] w-[18px] text-cyan-400" /> Account
            </h2>
            <p className="mt-3 break-all text-sm font-medium text-slate-100">{user.email}</p>
            {user.email_verified === false ? (
              <div className="mt-3 rounded-xl border border-amber-800/50 bg-amber-950/40 px-3.5 py-3">
                <p className="flex items-start gap-2 text-sm text-amber-200">
                  <MailWarning className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    This email is not verified yet. Verify it to unlock
                    subscriptions and link your API plan.
                  </span>
                </p>
                <button
                  type="button"
                  onClick={resendVerify}
                  disabled={verifyState === "sending" || verifyState === "sent"}
                  className={`${primaryButton} mt-3 w-full sm:w-auto`}
                >
                  {verifyState === "sending"
                    ? "Sending…"
                    : verifyState === "sent"
                      ? "Verification email sent"
                      : "Resend verification email"}
                </button>
                {verifyState === "sent" && (
                  <p className="mt-2 text-[13px] text-emerald-300">
                    Check your inbox (and Spam) for the verification link.
                  </p>
                )}
                {verifyState === "error" && (
                  <p className="mt-2 text-[13px] text-red-300">
                    Could not send. Try again in a minute.
                  </p>
                )}
              </div>
            ) : (
              <p className="mt-2 flex items-center gap-1.5 text-sm text-emerald-300">
                <BadgeCheck className="h-4 w-4" /> Email verified
              </p>
            )}
          </section>

          {/* Plans */}
          <section className={card} aria-labelledby="settings-plans">
            <h2 id="settings-plans" className="flex items-center gap-2 text-[15px] font-semibold text-white">
              <CreditCard className="h-[18px] w-[18px] text-cyan-400" /> Plans
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-400">
              The Kodra subscription and the Kodra API are separate — buying
              one does not include the other.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => onOpenBilling("app")}
                className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-300 transition-colors hover:bg-cyan-500/20 hover:text-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              >
                Kodra {planLabel(user.app_plan)}
              </button>
              <button
                type="button"
                onClick={() => onOpenBilling("api")}
                className="rounded-full border border-slate-600 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-300 transition-colors hover:bg-slate-700 hover:text-white focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              >
                API {planLabel(user.api_plan)}
              </button>
            </div>
            {user.credits && (
              <p className="mt-3 text-[13px] text-slate-400">
                <span className="font-semibold text-cyan-300">
                  {user.credits.credits_remaining.toLocaleString()}
                </span>{" "}
                / {user.credits.credits_total.toLocaleString()} credits left
                this month
              </p>
            )}
          </section>

          {/* Password */}
          <section className={card} aria-labelledby="settings-password">
            <h2 id="settings-password" className="flex items-center gap-2 text-[15px] font-semibold text-white">
              <KeyRound className="h-[18px] w-[18px] text-cyan-400" /> Password
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-400">
              Send a password reset link to {user.email}. The link expires in
              1 hour, works once, and resetting signs you out everywhere.
            </p>
            <button
              type="button"
              onClick={sendReset}
              disabled={resetState === "sending" || resetState === "sent"}
              className={`${ghostButton} mt-3 w-full sm:w-auto`}
            >
              <ShieldCheck className="h-4 w-4" />
              {resetState === "sending"
                ? "Sending…"
                : resetState === "sent"
                  ? "Reset email sent"
                  : "Send password reset email"}
            </button>
            {resetState === "sent" && (
              <p className="mt-2 text-[13px] text-emerald-300">
                Check your inbox (and Spam) for the reset link.
              </p>
            )}
            {resetState === "error" && (
              <p className="mt-2 text-[13px] text-red-300">
                Could not send. Try again in a minute.
              </p>
            )}
          </section>

          {/* Session */}
          <section className={card} aria-labelledby="settings-session">
            <h2 id="settings-session" className="flex items-center gap-2 text-[15px] font-semibold text-white">
              <LogOut className="h-[18px] w-[18px] text-cyan-400" /> Session
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-400">
              Your chats on this device belong to this account only. Logging
              out hides them; another account logging in starts with its own
              chats.
            </p>
            <button type="button" onClick={onLogout} className={`${ghostButton} mt-3 w-full sm:w-auto`}>
              <LogOut className="h-4 w-4" /> Log out
            </button>
          </section>
        </div>
      )}
    </div>
  );
};
