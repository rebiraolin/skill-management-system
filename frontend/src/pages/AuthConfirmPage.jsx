import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardDescription,
} from "@/components/ui/card";
import Icon from "@/components/common/Icon";
import Notice from "@/components/common/Notice";
import { supabase, supabaseConfigError } from "@/lib/supabaseClient";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import PasswordStrength from "../components/common/PasswordStrength";
import { isPasswordStrong } from "@/lib/auth";
import {
  friendlyAuthError,
  markEmailVerified,
  clearPendingVerification,
} from "@/lib/auth";


/* Landing page for Supabase email links (signup confirmation, password
   recovery) when the project uses token-hash style links pointing at
   /auth/confirm. Hash-style links are consumed automatically by the
   supabase client on load (session + PASSWORD_RECOVERY event), so a visit
   with no link parameters simply redirects home and lets routing resolve. */
export default function AuthConfirmPage({ onRecovery, onPendingChange }) {
  const [params] = useSearchParams();
  // working | password (invite: choose a password first) | ok | error
  const [status, setStatus] = useState("working");
  const [message, setMessage] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState("");
  const [passwordDone, setPasswordDone] = useState(false);
  const attemptedRef = useRef(null);

  useEffect(() => {
    const signature = window.location.search;
    // Run once per link: React remounts must not re-consume a one-time
    // token (the second verify would fail and flip ok -> error).
    if (attemptedRef.current === signature) return;
    attemptedRef.current = signature;

    let cancelled = false;
    const clearPending = () => {
      clearPendingVerification();
      onPendingChange?.(null);
    };
    const finish = (nextStatus, nextMessage, isRecovery = false) => {
      if (cancelled) return;
      setStatus(nextStatus);
      setMessage(nextMessage);
      if (isRecovery) onRecovery?.();
    };

    (async () => {
      if (!supabase) {
        finish("error", supabaseConfigError);
        return;
      }
      const linkError = params.get("error");
      if (linkError) {
        finish(
          "error",
          friendlyAuthError(
            {
              message:
                params.get("error_description") ||
                "This email link is invalid or has expired.",
            },
            "verify",
          ),
        );
        return;
      }
      const tokenHash = params.get("token_hash");
      const type = params.get("type");
      const code = params.get("code");
      try {
        if (tokenHash && type) {
          const { error } = await supabase.auth.verifyOtp({
            token_hash: tokenHash,
            type,
          });
          if (error) throw error;
          // Any successful email-link verification proves inbox ownership,
          // remember it so a later login on this browser skips the
          // one-time code check. Any stale pending verification is done:
          // clearing it lets the new session route into the app.
          let sessionUser = null;
          try {
            const { data } = await supabase.auth.getSession();
            sessionUser = data.session?.user ?? null;
            markEmailVerified(sessionUser?.email);
          } catch {
            // Best effort only.
          }
          clearPending();
          if (type === "recovery") {
            // The App shows its reset-password screen from here.
            finish("working", "", true);
            return;
          }
          if (
            type === "invite" ||
            sessionUser?.user_metadata?.invite_password_required === true
          ) {
            // An invited account has no password yet: the link already
            // signed them in, so ask for a password before entering.
            finish("password", "");
            return;
          }
          finish(
            "ok",
            "Your email is verified. You can now log in with your new account.",
          );
        } else if (code) {
          const { error } =
            await supabase.auth.exchangeCodeForSession(code);
          if (error) throw error;
          // Recovery continues via the PASSWORD_RECOVERY event; anything
          // else resolves through normal session routing.
          clearPending();
          let sessionUser = null;
          try {
            const { data } = await supabase.auth.getSession();
            sessionUser = data.session?.user ?? null;
          } catch {
            // Best effort only.
          }
          if (
            type === "invite" ||
            sessionUser?.user_metadata?.invite_password_required === true
          ) {
            finish("password", "");
          } else {
            finish("ok", "Verified. Taking you in…");
          }
        }
      } catch (verifyError) {
        finish("error", friendlyAuthError(verifyError, "verify"));
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [params, onRecovery, onPendingChange]);

  const hasLinkParams = Boolean(
    params.get("token_hash") || params.get("code") || params.get("error"),
  );

  // No visible link params. The supabase client consumes PKCE links on
  // load and strips `code` from the URL, so an invited user arriving here
  // often has a session but NO parameters - which used to mean an
  // unconditional Navigate straight into the app, password never asked.
  // Ask the session first: an invited-without-password account (the
  // user_metadata marker set by POST /admin/users, or a legacy link still
  // carrying type=invite) must choose a password BEFORE entering.
  const [entryDecision, setEntryDecision] = useState("checking");
  useEffect(() => {
    if (hasLinkParams) return undefined;
    let cancelled = false;
    (async () => {
      let user;
      try {
        const { data } = supabase
          ? await supabase.auth.getSession()
          : { data: null };
        user = data?.session?.user ?? null;
      } catch {
        user = null;
      }
      if (cancelled) return;
      const invited =
        Boolean(user) &&
        (user.user_metadata?.invite_password_required === true ||
          params.get("type") === "invite");
      clearPendingVerification();
      onPendingChange?.(null);
      if (invited) {
        try {
          markEmailVerified(user.email);
        } catch {
          // Best effort only.
        }
        setStatus("password");
        setEntryDecision("password");
      } else {
        setEntryDecision("enter");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [hasLinkParams, params, onPendingChange]);

  if (!hasLinkParams && entryDecision === "enter") {
    return <Navigate to="/" replace />;
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-muted p-6">
      <Card className="w-full max-w-[480px]" aria-label="Email confirmation">
        <CardHeader className="pb-2">
          <div aria-label="MMCY Talent Intelligence">
            <span className="block text-3xl font-bold leading-none tracking-tight text-foreground">
              MM<span className="text-primary">C</span>Y
            </span>
            <small className="mt-1.5 block text-xs font-medium uppercase tracking-[0.22em] text-muted-foreground">
              Skill Management System
            </small>
          </div>
          <CardDescription className="pt-2 leading-relaxed">
            {status === "working"
              ? "Verifying your email link…"
              : status === "password"
                ? "One last step: choose your password."
                : status === "ok"
                  ? "Email link verified."
                  : "This email link didn't work."}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {status === "working" && (
            <div
              className="flex items-center gap-2.5 rounded-lg border bg-muted/40 px-3 py-2.5 text-sm font-medium"
              role="status"
            >
              <span className="h-2.5 w-2.5 shrink-0 animate-pulse rounded-full bg-primary" />
              Verifying…
            </div>
          )}
          {status === "ok" && <Notice kind="success">{message}</Notice>}
          {status === "error" && <Notice kind="error">{message}</Notice>}

          {status === "password" && !passwordDone && (
            <form
              className="grid gap-3"
              onSubmit={async (event) => {
                event.preventDefault();
                setPasswordError("");
                if (!isPasswordStrong(password)) {
                  setPasswordError(
                    "Use at least 8 characters with an uppercase letter, a lowercase letter, a number and a symbol.",
                  );
                  return;
                }
                if (password !== confirm) {
                  setPasswordError("The two passwords do not match.");
                  return;
                }
                setSavingPassword(true);
                try {
                  // Clear the invite marker in the same call. user_metadata
                  // is replaced wholesale by GoTrue, so merge with what the
                  // account already carries (full_name etc.).
                  const { data: live } = await supabase.auth.getSession();
                  const metadata = {
                    ...(live.session?.user?.user_metadata || {}),
                    invite_password_required: false,
                  };
                  const { error } = await supabase.auth.updateUser({
                    password,
                    data: metadata,
                  });
                  if (error) throw error;
                  setPasswordDone(true);
                } catch (saveError) {
                  setPasswordError(
                    saveError.message || "Unable to set the password.",
                  );
                } finally {
                  setSavingPassword(false);
                }
              }}
            >
              <div className="grid gap-1.5">
                <Label htmlFor="invite-password">Password</Label>
                <Input
                  id="invite-password"
                  type="password"
                  autoComplete="new-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  autoFocus
                />
                <PasswordStrength password={password} />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="invite-confirm">Confirm password</Label>
                <Input
                  id="invite-confirm"
                  type="password"
                  autoComplete="new-password"
                  value={confirm}
                  onChange={(event) => setConfirm(event.target.value)}
                />
              </div>
              {passwordError && (
                <p className="text-sm text-destructive">{passwordError}</p>
              )}
              <Button type="submit" disabled={savingPassword}>
                {savingPassword ? "Setting…" : "Set password and continue"}
              </Button>
            </form>
          )}

          {status === "password" && passwordDone && (
            <>
              <Notice kind="success">
                Password set. You are signed in and ready to go.
              </Notice>
              <Link to="/" className={buttonVariants({ className: "w-full" })}>
                Continue
              </Link>
            </>
          )}

          {(status === "ok" || status === "error") && (
            <Link to="/auth" className={buttonVariants({ className: "w-full" })}>
              <Icon name="login" size={13} /> Back to login
            </Link>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
