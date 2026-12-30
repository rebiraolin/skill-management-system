import { isPublicDemo } from "@/lib/publicDemo";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardDescription,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import WorkspaceTabs from "../components/development/WorkspaceTabs";
import Icon from "@/components/common/Icon";
import Notice from "@/components/common/Notice";
import { SectionHelp } from "../components/common/SectionHeader";
import DemoStart from "@/components/demo/DemoStart";
import PasswordStrength from "@/components/common/PasswordStrength";
import { apiPost } from "../api/client";
import { supabase, supabaseConfigError } from "@/lib/supabaseClient";
import {
  friendlyAuthError,
  isEmailUnconfirmed,
  isUnconfirmedError,
  isPasswordStrong,
  markEmailVerified,
  savePendingVerification,
  loadPendingVerification,
  clearPendingVerification,
  setServerEnforcesVerification,
  authConfirmRedirect,
  parseResendWaitSeconds,
  RATE_LIMIT_WAIT_RE,
} from "@/lib/auth";
import useCountdown from "../lib/useCountdown";

const DESCRIPTIONS = {
  login: "Log in to view your skill graph and development plan.",
  signup: "Sign up to create your employee profile.",
  forgot:
    "Enter your account email and we'll send you a password reset link.",
  reset: "Choose a new password for your account.",
  verifyCode:
    "Check your email, we sent a 6-digit verification code to activate your account.",
  verifyLoginCode:
    "First login on this browser, we sent a 6-digit code to confirm you own this email.",
  verifyLink:
    "Check your email, we sent a verification link to activate your account. Click it, then log in.",
};

/* Dev shortcut (VITE_DEV_AUTH_LINKS=true + backend DEV_AUTH_LINKS=true):
   auth links are generated server-side without sending any email and logged
   to the browser console, so signup/login/reset can be tested from the
   console. Never enable either flag in production. */
const DEV_AUTH_LINKS = import.meta.env.VITE_DEV_AUTH_LINKS === "true";
const SKIP_EMAIL_VERIFICATION =
  import.meta.env.VITE_SKIP_EMAIL_VERIFICATION === "true";

const DEV_LINK_LABELS = {
  signup: "Signup verification link",
  login: "Login verification link",
  recovery: "Password reset link",
};

async function requestDevLink(kind, { email, password, fullName }) {
  const type =
    kind === "signup" ? "signup" : kind === "recovery" ? "recovery" : "magiclink";
  const result = await apiPost("/dev/auth-link", {
    type,
    email: email.trim(),
    ...(type === "signup" && password ? { password } : {}),
    ...(fullName?.trim() ? { full_name: fullName.trim() } : {}),
    redirect_to: authConfirmRedirect(),
  });
  console.log(
    `[dev-auth] ${DEV_LINK_LABELS[kind]} for ${email.trim()}:\n${result.action_link}`,
  );
  return result;
}

function devLinkErrorMessage(devError) {
  return /not found|failed to fetch|networkerror|load failed|503/i.test(
    devError.message,
  )
    ? "Dev auth links are unavailable, is the backend running with DEV_AUTH_LINKS=true?"
    : devError.message;
}

/* Seed from unfinished verification business (survives the remount that a
   signup auto-session causes), otherwise start on the requested mode. */
function initialAuthState(initialMode) {
  if (initialMode === "login") {
    if (SKIP_EMAIL_VERIFICATION) {
      clearPendingVerification();
      return { mode: "login", email: "", codeSent: false, verifyContext: "signup" };
    }
    const pending = loadPendingVerification();
    if (pending) {
      return {
        mode: "verify",
        email: pending.email,
        codeSent: pending.codeSent,
        verifyContext: pending.context,
      };
    }
  }
  return { mode: initialMode, email: "", codeSent: false, verifyContext: "signup" };
}

/* Account access: login, signup (with mandatory email verification),
   forgot-password requests, and the post-recovery password reset form.
   Errors and notices render inline so they are visible immediately on
   this screen. `initialMode="reset"` + `onPasswordUpdated` render the
   recovery screen shown after clicking a reset link. */
export default function AuthPage({
  initialMode = "login",
  onPasswordUpdated,
  onPendingChange,
}) {
  const [seed] = useState(() => initialAuthState(initialMode));
  const [mode, setMode] = useState(seed.mode);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState(seed.email);
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [code, setCode] = useState("");
  const [codeSent, setCodeSent] = useState(seed.codeSent);
  const [verifyContext, setVerifyContext] = useState(seed.verifyContext);
  const [loading, setLoading] = useState(false);
  const [resendLoading, setResendLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [canResend, setCanResend] = useState(false);
  const [resetDone, setResetDone] = useState(false);
  // Supabase throttles verification resends per email (~1/minute) and the
  // FIRST email was still sent, so throttle responses render as a cooldown
  // notice with a live countdown instead of an error.
  const resendCooldown = useCountdown(0);

  const handleResendThrottled = (throttleError) => {
    const seconds = parseResendWaitSeconds(throttleError?.message || "");
    resendCooldown.start(seconds || 60);
    setNotice(
      seconds
        ? `A verification email was already sent and is still valid. You can request another in ${seconds}s.`
        : "A verification email was already sent and is still valid. Wait a minute before requesting another.",
    );
  };

  const visibleError = error || supabaseConfigError;
  const isTabMode = mode === "login" || mode === "signup";
  const description =
    mode === "verify"
      ? !codeSent
        ? DESCRIPTIONS.verifyLink
        : verifyContext === "login"
          ? DESCRIPTIONS.verifyLoginCode
          : DESCRIPTIONS.verifyCode
      : DESCRIPTIONS[mode];

  // Every pending write goes through these so App's routing gate (which
  // keeps us mounted through transient sessions) stays in sync.
  const writePending = (next) => {
    savePendingVerification(next);
    onPendingChange?.(next);
  };
  const dropPending = () => {
    clearPendingVerification();
    onPendingChange?.(null);
  };

  const changeMode = (nextMode) => {
    // Explicit navigation abandons unfinished verification.
    dropPending();
    setMode(nextMode);
    setError("");
    setNotice("");
    setCanResend(false);
    setResetDone(false);
    setCode("");
    setCodeSent(false);
    setVerifyContext("signup");
    resendCooldown.start(0);
  };

  const handleResendLink = async () => {
    setError("");
    setNotice("");
    if (DEV_AUTH_LINKS) {
      setResendLoading(true);
      try {
        const kind =
          mode === "verify" && verifyContext === "login" ? "login" : "signup";
        await requestDevLink(kind, { email });
        setNotice(
          "Dev mode: no email was sent. The link is logged to the browser console.",
        );
      } catch (devError) {
        setError(devLinkErrorMessage(devError));
      } finally {
        setResendLoading(false);
      }
      return;
    }
    if (!supabase) {
      setError(supabaseConfigError);
      return;
    }
    setResendLoading(true);
    try {
      const { error: resendError } = await supabase.auth.resend({
        type: "signup",
        email: email.trim(),
      });
      if (resendError) {
        if (
          RATE_LIMIT_WAIT_RE.test(resendError.message || "") ||
          /rate limit|too many requests/i.test(resendError.message || "")
        ) {
          handleResendThrottled(resendError);
          return;
        }
        throw resendError;
      }
      resendCooldown.start(60);
      setNotice(
        "Verification link sent. Check your inbox (and spam folder), then log in.",
      );
    } catch (resendError) {
      setError(friendlyAuthError(resendError, "resend"));
    } finally {
      setResendLoading(false);
    }
  };

  // Offer the code path to users whose email arrived as a magic link:
  // signInWithOtp delivers a 6-digit code to the same address. Accounts
  // that have never confirmed their signup can't take this shortcut
  // (Supabase rejects OTP for unconfirmed users), so errors surface
  // through the usual friendly mapping.
  const handleSendCodeInstead = async () => {
    setError("");
    setNotice("");
    if (!supabase) {
      setError(supabaseConfigError);
      return;
    }
    setResendLoading(true);
    try {
      const { error: otpError } = await supabase.auth.signInWithOtp({
        email: email.trim(),
        options: {
          shouldCreateUser: false,
          emailRedirectTo: authConfirmRedirect(),
        },
      });
      if (otpError) {
        if (
          RATE_LIMIT_WAIT_RE.test(otpError.message || "") ||
          /rate limit|too many requests/i.test(otpError.message || "")
        ) {
          handleResendThrottled(otpError);
          return;
        }
        throw otpError;
      }
      resendCooldown.start(60);
      setCodeSent(true);
      setCode("");
      writePending({
        email: email.trim(),
        codeSent: true,
        context: verifyContext,
      });
      setNotice(
        "6-digit code sent. Enter it below, or use the link from the first email.",
      );
    } catch (otpError) {
      setError(friendlyAuthError(otpError, "resend"));
    } finally {
      setResendLoading(false);
    }
  };

  const handleResendCode = async () => {
    setError("");
    setNotice("");
    if (!supabase) {
      setError(supabaseConfigError);
      return;
    }
    setResendLoading(true);
    try {
      const { error: otpError } = await supabase.auth.signInWithOtp({
        email: email.trim(),
        options: {
          shouldCreateUser: false,
          emailRedirectTo: authConfirmRedirect(),
        },
      });
      if (otpError) {
        if (
          RATE_LIMIT_WAIT_RE.test(otpError.message || "") ||
          /rate limit|too many requests/i.test(otpError.message || "")
        ) {
          handleResendThrottled(otpError);
          return;
        }
        throw otpError;
      }
      resendCooldown.start(60);
      setNotice(
        "New code sent. Check your inbox (and spam folder), it can take a minute to arrive.",
      );
    } catch (otpError) {
      setError(friendlyAuthError(otpError, "resend"));
    } finally {
      setResendLoading(false);
    }
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");
    setNotice("");
    setCanResend(false);
    // Login/signup may transiently create a session (which App ignores
    // while pending is set). Save provisionally FIRST so a remount, or a
    // reload, still lands on the verify screen. Forgot/reset/verify touch
    // no session state, so they leave pending alone.
    if ((mode === "login" || mode === "signup") && email.trim()) {
      writePending({
        email: email.trim(),
        codeSent: true,
        context: mode,
      });
    }

    if (!supabase) {
      setError(supabaseConfigError);
      return;
    }

    setLoading(true);

    try {
      if (mode === "signup") {
        if (!isPasswordStrong(password)) {
          setError(
            "Please choose a password that meets all the requirements below.",
          );
          dropPending();
          return;
        }
        if (DEV_AUTH_LINKS) {
          // No email is sent: the backend mints the verification link and
          // we log it to the console for one-click testing.
          try {
            await requestDevLink("signup", { email, password, fullName });
          } catch (devError) {
            setError(devLinkErrorMessage(devError));
            return;
          }
          setCodeSent(false);
          setCode("");
          setPassword("");
          setVerifyContext("signup");
          writePending({
            email: email.trim(),
            codeSent: false,
            context: "signup",
          });
          setNotice(
            "Dev mode: no email was sent. The verification link is logged to the browser console, click it to finish signing in.",
          );
          setMode("verify");
          return;
        }
        if (SKIP_EMAIL_VERIFICATION) {
          await apiPost("/dev/instant-signup", {
            email: email.trim(),
            password,
            full_name: fullName.trim(),
          });
          const { error: instantSignInError } =
            await supabase.auth.signInWithPassword({
              email: email.trim(),
              password,
            });
          if (instantSignInError) throw instantSignInError;
          setServerEnforcesVerification(false);
          markEmailVerified(email.trim());
          dropPending();
          setNotice("Account created. Signing you in…");
          return;
        }
        const { data, error: signUpError } = await supabase.auth.signUp({
          email: email.trim(),
          password,
          options: {
            data: { full_name: fullName.trim() },
            emailRedirectTo: authConfirmRedirect(),
          },
        });

        if (signUpError) throw signUpError;

        // Learn the project's enforcement mode: no session means accounts
        // are born unconfirmed (the server enforces verification, so the
        // browser check is redundant); a confirmed session means
        // auto-confirm (the browser check stays useful).
        if (!data.session) setServerEnforcesVerification(true);
        else if (!isEmailUnconfirmed(data.user)) {
          setServerEnforcesVerification(false);
        }

        // Mandatory verification: a fresh signup must never enter the app
        // directly, not even when the project auto-confirms emails (which
        // is why signup used to land straight on the development page).
        // Drop any auto-created session and prove inbox ownership first.
        await supabase.auth.signOut();
        const { error: otpError } = await supabase.auth.signInWithOtp({
          email: email.trim(),
          options: {
            shouldCreateUser: false,
            emailRedirectTo: authConfirmRedirect(),
          },
        });
        // Accounts that still need link confirmation can't take the code
        // path, show them the link instructions instead.
        const sent = !otpError;
        setCodeSent(sent);
        setCode("");
        setPassword("");
        setVerifyContext("signup");
        writePending({
          email: email.trim(),
          codeSent: sent,
          context: "signup",
        });
        if (otpError && !isUnconfirmedError(otpError)) {
          setError(friendlyAuthError(otpError, "resend"));
        }
        setMode("verify");
      } else if (mode === "verify") {
        const { error: verifyError } = await supabase.auth.verifyOtp({
          email: email.trim(),
          token: code.trim(),
          type: "email",
        });
        if (verifyError) throw verifyError;
        markEmailVerified(email.trim());
        // Signup is done proving: open the gate so the verified session
        // enters the app. Login keeps pending (it must bounce to login).
        if (verifyContext !== "login") dropPending();
        if (verifyContext === "login") {
          // Prove-it-then-log-in: the code proved inbox ownership, but the
          // password is gone after the remount, so ask for it once more.
          await supabase.auth.signOut();
          setMode("login");
          setVerifyContext("signup");
          setNotice("Email verified. Please log in to continue.");
        } else {
          // The verified session takes over routing from here.
          setNotice("Email verified. Taking you in…");
        }
      } else if (mode === "forgot") {
        if (DEV_AUTH_LINKS) {
          try {
            await requestDevLink("recovery", { email });
          } catch (devError) {
            setError(devLinkErrorMessage(devError));
            return;
          }
          setNotice(
            "Dev mode: no email was sent. The reset link is logged to the browser console, click it to set a new password.",
          );
          return;
        }
        const { error: resetError } =
          await supabase.auth.resetPasswordForEmail(email.trim(), {
            redirectTo: authConfirmRedirect(),
          });
        if (resetError) throw resetError;
        // Always report success: revealing whether an email is registered
        // would leak which accounts exist.
        setNotice(
          "If an account exists for this email, a reset link is on its way. Check your inbox (and spam folder).",
        );
      } else if (mode === "reset") {
        if (newPassword !== confirmPassword) {
          setError("The new passwords do not match.");
          return;
        }
        if (!isPasswordStrong(newPassword)) {
          setError(
            "Please choose a password that meets all the requirements below.",
          );
          return;
        }
        // Clear the invite marker if there is one: an invited account that
        // recovered its password should not then be asked to choose a
        // password again by the invite gate. GoTrue replaces user_metadata
        // wholesale, so merge what the account already carries.
        const { data: liveSession } = await supabase.auth.getSession();
        const { error: updateError } = await supabase.auth.updateUser({
          password: newPassword,
          data: {
            ...(liveSession?.session?.user?.user_metadata || {}),
            invite_password_required: false,
          },
        });
        if (updateError) throw updateError;
        setResetDone(true);
        setNewPassword("");
        setConfirmPassword("");
      } else {
        const { data, error: signInError } =
          await supabase.auth.signInWithPassword({
            email: email.trim(),
            password,
          });

        if (signInError) {
          if (isUnconfirmedError(signInError)) {
            // Observed server-side enforcement: the browser check is
            // redundant from here on.
            setServerEnforcesVerification(true);
            setCanResend(true);
            // Reload fidelity: this account needs the link UI, not codes.
            writePending({
              email: email.trim(),
              codeSent: false,
              context: "login",
            });
          }
          throw signInError;
        }
        if (SKIP_EMAIL_VERIFICATION) {
          setServerEnforcesVerification(false);
          markEmailVerified(email.trim());
          dropPending();
          return;
        }
        // Belt and braces: even if Supabase lets the sign-in through, an
        // unverified account must not enter the app.
        if (isEmailUnconfirmed(data.user)) {
          setServerEnforcesVerification(true);
          await supabase.auth.signOut();
          setCanResend(true);
          writePending({
            email: email.trim(),
            codeSent: false,
            context: "login",
          });
          setError(
            "Please verify your email before logging in. Check your inbox for the verification link.",
          );
          return;
        }
        // Plain login success: clear the provisional save so a later reload
        // never resurrects a verify screen for a live session.
        dropPending();
      }
    } catch (authError) {
      // The inline setError paths above all return instead of throwing,
      // so a throw always means a fresh failure to report.
      setError(friendlyAuthError(authError, mode));
      // Failed attempts start no verification business, except unconfirmed
      // logins, whose link-UI pending was already saved above.
      if (
        mode === "signup" ||
        (mode === "login" && !isUnconfirmedError(authError))
      ) {
        dropPending();
      }
    } finally {
      setLoading(false);
    }
  };

  const handleBackToLogin = async () => {
    if (mode === "reset") await supabase?.auth.signOut();
    if (mode === "reset" && onPasswordUpdated) {
      await onPasswordUpdated();
      return;
    }
    changeMode("login");
  };

  return (
    <main className="flex min-h-screen justify-center overflow-y-auto bg-muted p-6">
      <Card
        className="my-auto w-full max-w-[480px]"
        aria-label="Account access"
      >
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
            {description}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {isTabMode && isPublicDemo && (
            <DemoStart />
          )}
          {/* New accounts are switched off in the public demo's database. */}
          {isTabMode && !isPublicDemo && (
            <WorkspaceTabs
              tabs={[
                { id: "login", label: "Login", icon: "login" },
                { id: "signup", label: "Sign up", icon: "signup" },
              ]}
              active={mode}
              onChange={(key) => changeMode(key)}
              label="Authentication mode"
              className="mb-5 w-full"
            />
          )}

          {mode === "reset" && resetDone ? (
            <div className="flex flex-col gap-4">
              <Notice kind="success">
                Your password has been updated. Use it to log in.
              </Notice>
              <Button
                type="button"
                className="w-full"
                onClick={handleBackToLogin}
              >
                <Icon name="login" size={13} /> Back to login
              </Button>
            </div>
          ) : (
            <form className="flex flex-col gap-4" onSubmit={handleSubmit}>
              {mode === "signup" && (
                <div className="grid gap-1.5">
                  <Label htmlFor="signup-name">
                    <Icon name="user" size={12} /> Full name
                  </Label>
                  <Input
                    id="signup-name"
                    type="text"
                    value={fullName}
                    onChange={(event) => setFullName(event.target.value)}
                    autoComplete="name"
                    required
                  />
                </div>
              )}

              {mode !== "reset" && mode !== "verify" && (
                <div className="grid gap-1.5">
                  <Label htmlFor="auth-email">
                    <Icon name="mail" size={12} /> Email
                  </Label>
                  <Input
                    id="auth-email"
                    type="email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    autoComplete="email"
                    required
                  />
                </div>
              )}

              {(mode === "login" || mode === "signup") && (
                <div className="grid gap-1.5">
                  <div className="flex items-center gap-1">
                    <Label htmlFor="auth-password">
                      <Icon name="lock" size={12} /> Password
                    </Label>
                    {mode === "login" && (
                      <SectionHelp>
                        <p>
                          Invite link expired? Use{" "}
                          <strong>Forgot password</strong> below to reset your
                          password, or contact your administrator.
                        </p>
                      </SectionHelp>
                    )}
                  </div>
                  <Input
                    id="auth-password"
                    type="password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    autoComplete={
                      mode === "login" ? "current-password" : "new-password"
                    }
                    minLength={mode === "signup" ? 8 : 6}
                    required
                  />
                  {mode === "signup" && (
                    <PasswordStrength password={password} />
                  )}
                  {mode === "login" && (
                    <div className="text-right">
                      <button
                        type="button"
                        onClick={() => changeMode("forgot")}
                        className="cursor-pointer text-xs font-medium text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
                      >
                        Forgot password?
                      </button>
                    </div>
                  )}
                </div>
              )}

              {mode === "verify" && codeSent && (
                <div className="grid gap-1.5">
                  <Label htmlFor="verify-code">
                    <Icon name="mail" size={12} /> 6-digit code
                  </Label>
                  <Input
                    id="verify-code"
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    placeholder="123456"
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    maxLength={6}
                    required
                  />
                  <p className="text-xs text-muted-foreground">
                    Sent to <strong>{email}</strong>. You can also just
                    click the sign-in link in the same email.
                  </p>
                </div>
              )}

              {mode === "verify" && !codeSent && (
                <>
                  <p className="text-sm text-muted-foreground">
                    We sent a verification link to <strong>{email}</strong>.
                    Click it, then come back and log in.
                  </p>
                  {!supabaseConfigError && (
                    <p className="text-xs text-muted-foreground">
                      Prefer a code?{" "}
                      <button
                        type="button"
                        onClick={handleSendCodeInstead}
                        disabled={resendLoading || resendCooldown.running}
                        className="cursor-pointer font-semibold text-foreground underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-50"
                      >
                        {resendLoading
                          ? "Sending…"
                          : resendCooldown.running
                            ? `Code available in ${resendCooldown.secondsLeft}s`
                            : "Email me a 6-digit code instead"}
                      </button>
                    </p>
                  )}
                </>
              )}

              {mode === "reset" && (
                <>
                  <div className="grid gap-1.5">
                    <Label htmlFor="reset-password">
                      <Icon name="lock" size={12} /> New password
                    </Label>
                    <Input
                      id="reset-password"
                      type="password"
                      value={newPassword}
                      onChange={(event) => setNewPassword(event.target.value)}
                      autoComplete="new-password"
                      minLength={8}
                      required
                    />
                    <PasswordStrength password={newPassword} />
                  </div>
                  <div className="grid gap-1.5">
                    <Label htmlFor="reset-password-confirm">
                      <Icon name="lock" size={12} /> Confirm new password
                    </Label>
                    <Input
                      id="reset-password-confirm"
                      type="password"
                      value={confirmPassword}
                      onChange={(event) =>
                        setConfirmPassword(event.target.value)
                      }
                      autoComplete="new-password"
                      minLength={8}
                      required
                    />
                  </div>
                </>
              )}

              {visibleError && <Notice kind="error">{visibleError}</Notice>}
              {notice && <Notice kind="success">{notice}</Notice>}
              {canResend && email.trim() && !supabaseConfigError && (
                <p className="text-xs text-muted-foreground">
                  Didn&apos;t get the email?{" "}
                  <button
                    type="button"
                    onClick={handleResendLink}
                    disabled={resendLoading || resendCooldown.running}
                    className="cursor-pointer font-semibold text-foreground underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-50"
                  >
                    {resendLoading
                      ? "Sending…"
                      : resendCooldown.running
                        ? `Resend available in ${resendCooldown.secondsLeft}s`
                        : "Resend verification email"}
                  </button>
                </p>
              )}
              {mode === "verify" && codeSent && !supabaseConfigError && (
                <p className="text-xs text-muted-foreground">
                  Didn&apos;t get a code?{" "}
                  <button
                    type="button"
                    onClick={handleResendCode}
                    disabled={resendLoading || resendCooldown.running}
                    className="cursor-pointer font-semibold text-foreground underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-50"
                  >
                    {resendLoading
                      ? "Sending…"
                      : resendCooldown.running
                        ? `Resend available in ${resendCooldown.secondsLeft}s`
                        : "Resend code"}
                  </button>
                </p>
              )}
              {mode === "verify" && !codeSent && !supabaseConfigError && (
                <p className="text-xs text-muted-foreground">
                  Didn&apos;t get the email?{" "}
                  <button
                    type="button"
                    onClick={handleResendLink}
                    disabled={resendLoading || resendCooldown.running}
                    className="cursor-pointer font-semibold text-foreground underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-50"
                  >
                    {resendLoading
                      ? "Sending…"
                      : resendCooldown.running
                        ? `Resend available in ${resendCooldown.secondsLeft}s`
                        : "Resend link"}
                  </button>
                </p>
              )}

              {(mode !== "verify" || codeSent) && (
                <Button
                  type="submit"
                  className="w-full"
                  disabled={loading || Boolean(supabaseConfigError)}
                >
                  {loading ? (
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" />{" "}
                      Please wait…
                    </span>
                  ) : mode === "login" ? (
                    <>
                      <Icon name="login" size={13} /> Log in
                    </>
                  ) : mode === "signup" ? (
                    <>
                      <Icon name="userPlus" size={13} /> Create account
                    </>
                  ) : mode === "forgot" ? (
                    <>
                      <Icon name="mail" size={13} /> Send reset link
                    </>
                  ) : mode === "verify" ? (
                    <>
                      <Icon name="check" size={13} /> Verify & continue
                    </>
                  ) : (
                    <>
                      <Icon name="check" size={13} /> Set new password
                    </>
                  )}
                </Button>
              )}
              {!isTabMode && (
                <div className="text-center">
                  <button
                    type="button"
                    onClick={() => changeMode("login")}
                    className="cursor-pointer text-xs font-medium text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
                  >
                    Back to login
                  </button>
                </div>
              )}
              {loading && (
                <div
                  className="flex items-center gap-2.5 rounded-lg border bg-muted/40 px-3 py-2.5 text-sm font-medium"
                  role="status"
                >
                  <span className="h-2.5 w-2.5 shrink-0 animate-pulse rounded-full bg-primary" />
                  Authenticating…
                </div>
              )}
            </form>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
