import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

/* Profile projection. The onboarding columns exist only after
   supabase_onboarding.sql; if they are missing the query fails, so the
   fetch falls back to the base projection (see the profile effect) instead
   of dropping the whole app into a degraded state. */
const PROFILE_COLUMNS =
  "id, full_name, email, user_type, target_role_id, onboarding_completed, onboarding_checklist_dismissed";
const PROFILE_COLUMNS_BASE =
  "id, full_name, email, user_type, target_role_id";

import Toasts from "./components/common/Toasts";
import AppHeader from "./components/layout/AppHeader";
import DemoViewAsBar from "./components/layout/DemoViewAsBar";
import { PageLoading } from "./components/common/LoadingState";
import { supabase } from "./lib/supabaseClient";
import { loadPendingVerification, markEmailVerified } from "./lib/auth";
import { spotlightUsedKey, writeFlag } from "./lib/flags";
import { apiGet } from "./api/client";
import AuthPage from "./pages/AuthPage";
import AuthConfirmPage from "./pages/AuthConfirmPage";
import AdminPage from "./pages/AdminPage";
import ForbiddenPage from "./pages/ForbiddenPage";
import GraphPage from "./pages/GraphPage";
import DevelopmentPage from "./pages/DevelopmentPage";
import SkillQuizPage from "./pages/SkillQuizPage";
import Spotlight from "./components/spotlight/Spotlight";
import NotFoundPage from "./pages/NotFoundPage";
import ProfilePage from "./pages/ProfilePage";
import TestPipelinePage from "./pages/TestPipelinePage";

export default function App() {
  const [session, setSession] = useState(null);
  const [profile, setProfile] = useState(null);
  const [profileLoading, setProfileLoading] = useState(Boolean(supabase));
  // Demo-mode impersonation state from GET /admin/demo/state: which role the
  // backend is currently enforcing for us. null until loaded (or when the
  // request fails), in which case the real profile role is the safe default.
  const [demoState, setDemoState] = useState(null);
  const [skillsRevision, setSkillsRevision] = useState(0);
  const [authLoading, setAuthLoading] = useState(Boolean(supabase));
  // True while a password-recovery session is active: the user must set a
  // new password before entering the app. Seeded from the URL so a
  // recovery link shows the reset screen without flashing the app first.
  const [isRecovery, setIsRecovery] = useState(
    () =>
      typeof window !== "undefined" &&
      window.location.hash.includes("type=recovery"),
  );
  const handleRecovery = useCallback(() => setIsRecovery(true), []);
  // Unfinished email verification, mirrored from sessionStorage (AuthPage
  // writes through onPendingChange below). While set, a session, e.g. the
  // transient auto-session from signup/signin, must NOT route into the
  // app: staying on the auth routes keeps AuthPage mounted, so the verify
  // screen and its messages survive the sign-in/sign-out round trip.
  const [pendingVerification, setPendingVerification] = useState(() =>
    loadPendingVerification(),
  );
  const [spotOpen, setSpotOpen] = useState(false);
  // Bumped when the app must re-read the profile for the SAME user (a
  // role mismatch means the stored session and our state disagree).
  const [profileRevision, setProfileRevision] = useState(0);

  // Which account `profile` actually belongs to. Anything on screen for a
  // different id would be the previous session's role - an admin signing in
  // as a regular user (or the reverse) must never render from it.
  const profileOwnerId = useRef(null);
  const profileColumnsRef = useRef(PROFILE_COLUMNS);
  const handlePendingChange = useCallback(
    (next) => setPendingVerification(next),
    [],
  );

  useEffect(() => {
    // Email links in Supabase's default (hash) style are consumed
    // automatically on client init and route straight into the app,
    // bypassing AuthConfirmPage, so record that proof here. Otherwise the
    // "verified on this browser" marker is never set and every later login
    // asks to verify again. getSession() awaits init, so the URL-derived
    // session is ready when this resolves.
    if (!supabase || typeof window === "undefined") return undefined;
    let active = true;
    try {
      const hashParams = new URLSearchParams(
        window.location.hash.replace(/^#/, ""),
      );
      const searchParams = new URLSearchParams(window.location.search);
      const linkType = hashParams.get("type");
      const isEmailLink =
        (hashParams.get("access_token") &&
          ["signup", "invite", "magiclink", "recovery", "email_change"].includes(
            linkType,
          )) ||
        Boolean(searchParams.get("code"));
      if (!isEmailLink) return undefined;
      supabase.auth.getSession().then(({ data }) => {
        if (!active) return;
        markEmailVerified(data.session?.user?.email);
      });
    } catch {
      // Best effort only, never block app startup.
    }
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!supabase) return undefined;

    let active = true;

    // Initial session restore – only show loading until this completes
    supabase.auth.getSession().then(({ data, error }) => {
      if (!active) return;
      if (error)
        console.error("Unable to restore Supabase session:", error.message);
      setSession(data.session ?? null);
      setAuthLoading(false);

      // If there's no session, there is no profile to load
      if (!data.session) {
        setProfileLoading(false);
      }
      // If there is a session, we leave profileLoading as true; the
      // profile effect below will fetch and then set it to false.
    });

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!active) return;
      setSession(nextSession);
      setAuthLoading(false);

      // A recovery link establishes a limited session: force the
      // reset-password screen instead of entering the app. Any real
      // sign-in clears the flag again.
      if (event === "PASSWORD_RECOVERY") {
        setIsRecovery(true);
      } else if (event === "SIGNED_IN" || event === "SIGNED_OUT") {
        setIsRecovery(false);
      }

      // Only clear profile on sign-out. Token refreshes should not
      // cause profileLoading to become true again.
      if (!nextSession) {
        setProfile(null);
        setDemoState(null);
        profileOwnerId.current = null;
        setProfileLoading(false);
      }
    });

    return () => {
      active = false;
      subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    const userId = session?.user?.id;
    if (!supabase || !userId) return undefined;

    let active = true;
    let retryTimer = null;
    // The deferred fetch below avoids a synchronous setState in the effect
    // body (cascading-render guard).
    const timer = setTimeout(() => {
      if (profileOwnerId.current !== userId) {
        profileOwnerId.current = null;
        setProfile(null);
        setDemoState(null);
        setProfileLoading(true);
      }

      // Demo-mode state loads together with the profile so the very first
      // paint already has the right role - without it, an admin who left off
      // viewing as an employee would flash the admin UI on every reload.
      const demoPromise = apiGet("/admin/demo/state").catch(() => null);

      // Retried on purpose: the employees row can lag the session by a beat
      // on first sign-up, and one transient failure used to silently drop an
      // admin into the employee view.
      const fetchProfile = (attempt) => {
        supabase
          .from("employees")
          .select(profileColumnsRef.current)
          .eq("id", userId)
          .single()
          .then(({ data, error }) => {
            if (!active) return;

            if (error) {
              // supabase_onboarding.sql not applied yet: the two onboarding
              // columns don't exist. Swap to the base projection once
              // instead of burning the transient retries on a query that
              // can never succeed.
              const missing =
                /onboarding_/.test(String(error.message || "")) ||
                /onboarding_/.test(String(error.details || ""));
              if (
                missing &&
                profileColumnsRef.current !== PROFILE_COLUMNS_BASE
              ) {
                profileColumnsRef.current = PROFILE_COLUMNS_BASE;
                fetchProfile(attempt);
                return;
              }
              if (attempt < 2) {
                retryTimer = setTimeout(
                  () => fetchProfile(attempt + 1),
                  300 * (attempt + 1),
                );
                return;
              }
              console.error("Unable to load employee profile:", error.message);
              setProfile(null);
              profileOwnerId.current = null;
              setProfileLoading(false);
              return;
            }

            profileOwnerId.current = userId;
            setProfile(data);
            demoPromise.then((state) => {
              if (!active) return;
              setDemoState(state);
              setProfileLoading(false);
            });
          });
      };

      fetchProfile(0);
    }, 0);

    return () => {
      active = false;
      clearTimeout(timer);
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [session?.user?.id, profileRevision]);

  // An admin endpoint rejected our token as non-admin: the stored session
  // and this tab's state disagree (second account elsewhere, rotated
  // session). Re-read the stored session and the profile so the UI shows
  // the truth instead of a page that 403s on every request.
  useEffect(() => {
    if (!supabase) return undefined;
    const resync = () => {
      supabase.auth
        .getSession()
        .then(({ data }) => {
          setSession(data.session ?? null);
          setProfileRevision((n) => n + 1);
        })
        .catch(() => {
          /* handled by the profile load */
        });
    };
    window.addEventListener("skillgraph:role-mismatch", resync);
    return () => window.removeEventListener("skillgraph:role-mismatch", resync);
  }, []);

  // An admin just saved the platform settings (that component dispatches
  // this): re-read the demo state so turning demo mode off immediately
  // restores the real admin role instead of waiting for a reload.
  useEffect(() => {
    if (!supabase) return undefined;
    const refreshDemoState = () => {
      apiGet("/admin/demo/state")
        .then((state) => setDemoState(state))
        .catch(() => {
          /* keep the last known state; the role gates fail safe */
        });
    };
    window.addEventListener("skillgraph:demo-state-changed", refreshDemoState);
    return () =>
      window.removeEventListener("skillgraph:demo-state-changed", refreshDemoState);
  }, []);

  const handleLogout = async () => {
    if (!supabase) return;
    const { error } = await supabase.auth.signOut({ scope: "local" });
    if (error) console.error("Unable to log out:", error.message);
  };

  // The role every gate below uses: the demo-mode swap when one is active,
  // otherwise the profile's real user_type. viewProfile is that role folded
  // back onto the profile so the nav, routes, admin gate and Spotlight all
  // agree on one perspective (memoized: a fresh object each render would
  // re-fire every child effect keyed on `profile`).
  const role = demoState?.viewing_as || profile?.user_type || null;
  const viewProfile = useMemo(
    () => (profile ? { ...profile, user_type: role || profile.user_type } : profile),
    [profile, role],
  );

  /* Skill spotlight shortcuts (employees). Ctrl/⌘+K works where the
     browser delivers it; Firefox reserves Ctrl+K and Linux desktops often
     grab Super+K, so bare "/" (outside text fields) opens it everywhere.
     Skipped while open, the overlay owns keys from there. */
  useEffect(() => {
    if (!session) return undefined;
    const onKey = (event) => {
      if (spotOpen) return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSpotOpen(true);
        return;
      }
      if (
        event.key === "/" &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey
      ) {
        const target = event.target;
        const typing =
          target &&
          (target.tagName === "INPUT" ||
            target.tagName === "TEXTAREA" ||
            target.isContentEditable);
        if (!typing) {
          event.preventDefault();
          setSpotOpen(true);
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [session, spotOpen]);

  /* First successful Spotlight interaction ticks the onboarding checklist
     item (DevelopmentPage listens for the event). Durable in localStorage -
     see lib/flags.js: with sessionStorage it reset every browser session. */
  const markSpotlightUsed = () => {
    writeFlag(spotlightUsedKey(session?.user?.id || ""), true);
    window.dispatchEvent(new CustomEvent("spotlight-used"));
  };

  const handleSpotPick = (kind, id, label = "") => {
    markSpotlightUsed();
    const role = viewProfile?.user_type || "employee";
    if (role === "admin" && kind === "skill") {
      window.location.href = "/admin/skills";
      return;
    }
    if (role === "admin" && kind === "role") {
      try {
        sessionStorage.setItem(`admin-role:${session?.user?.id || ""}`, id);
        sessionStorage.setItem(`admin-role-name:${session?.user?.id || ""}`, label);
      } catch {
        /* Role Management still opens when storage is unavailable. */
      }
      window.location.href = "/admin/roles";
      return;
    }
    if (role === "lnd" && kind === "skill") {
      window.location.href = "/lnd/demand";
      return;
    }
    if (role === "lnd" && kind === "role") {
      try {
        sessionStorage.setItem(`lnd-role:${session?.user?.id || ""}`, id);
        sessionStorage.setItem(`lnd-role-name:${session?.user?.id || ""}`, label);
      } catch {
        /* Role Readiness still opens when storage is unavailable. */
      }
      window.location.href = "/lnd/readiness";
      return;
    }
    const uid = session?.user?.id || "";
    try {
      sessionStorage.setItem(`${kind}-open:${uid}`, id);
    } catch {
      /* unavailable storage; the live event still works when mounted */
    }
    window.dispatchEvent(new CustomEvent("open-skill", { detail: { kind, id } }));
    if (window.location.pathname !== "/") window.location.href = "/";
  };

  /* Spotlight action runner: navigation targets per action type. Quiz and
     dev-tab targets carry their params through storage + live event. */
  const handleSpotAction = (action) => {
    if (!action) return;
    // Any run Spotlight answer counts as "tried Spotlight" for onboarding.
    markSpotlightUsed();
    if (action.link) {
      window.location.href = action.link;
      return;
    }
    const uid = session?.user?.id || "";
    const store = (key, value) => {
      try {
        sessionStorage.setItem(`${key}:${uid}`, value);
      } catch {
        /* unavailable storage */
      }
    };
    switch (action.type) {
      case "quiz_skill":
        if (action.skill_key) store("quiz-skill", action.skill_key);
        window.location.href = "/quiz";
        break;
      case "open_quiz":
        window.location.href = "/quiz";
        break;
      case "open_skill":
        if (action.skill_key) handleSpotPick("skill", action.skill_key);
        break;
      case "open_role":
        if (action.role_id) handleSpotPick("role", action.role_id, action.label);
        break;
      case "edit_skills":
      case "view_plan":
      case "browse_roles": {
        if (action.type === "browse_roles" && viewProfile?.user_type === "admin") {
          window.location.href = "/admin/roles";
          break;
        }
        if (action.type === "browse_roles" && viewProfile?.user_type === "lnd") {
          window.location.href = "/lnd/readiness";
          break;
        }
        const tab = action.type === "edit_skills" ? "skills" : action.type === "view_plan" ? "plan" : "roles";
        store("dev-tab", tab);
        window.dispatchEvent(new CustomEvent("dev-tab", { detail: tab }));
        if (window.location.pathname !== "/") window.location.href = "/";
        break;
      }
      case "open_profile":
        window.location.href = "/profile";
        break;
      case "lnd_section":
        window.location.href = `/lnd/${action.section || "overview"}`;
        break;
      case "admin_tab":
        window.location.href = `/admin/${action.tab || "users"}`;
        break;
      default:
        break;
    }
  };

  // After a password reset the limited recovery session is discarded so
  // the user logs in fresh with the new password.
  const handleRecoveryComplete = async () => {
    if (supabase) await supabase.auth.signOut();
    setIsRecovery(false);
  };

  // An account invited WITHOUT a password must choose one on
  // /auth/confirm before entering the app - wherever they navigate.
  // Cleared by AuthConfirmPage in the same updateUser call that sets the
  // password; this mirrors it from the live session either way.
  const invitePasswordRequired =
    session?.user?.user_metadata?.invite_password_required === true;

  if (authLoading) {
    return <PageLoading message="Restoring your session…" />;
  }

  return (
    <BrowserRouter>
      {/* Mounted for every route (including /auth): sonner toasts need
          their <Toaster /> host present, otherwise messages queued on the
          login screen only appear after a later login mounts it. */}
      <Toasts />
      {isRecovery ? (
        <AuthPage
          key="recovery"
          initialMode="reset"
          onPasswordUpdated={handleRecoveryComplete}
        />
      ) : !session || pendingVerification ? (
        <Routes>
          <Route
            path="/auth"
            element={<AuthPage onPendingChange={handlePendingChange} />}
          />
          <Route
            path="/auth/confirm"
            element={
              <AuthConfirmPage
                onRecovery={handleRecovery}
                onPendingChange={handlePendingChange}
              />
            }
          />
          <Route path="*" element={<Navigate to="/auth" replace />} />
        </Routes>
      ) : invitePasswordRequired ? (
        <AuthConfirmPage
          key="invite-password"
          onRecovery={handleRecovery}
          onPendingChange={handlePendingChange}
        />
      ) : (
        <div className="authenticated-app">
          <AppHeader
            profile={viewProfile}
            session={session}
            onLogout={handleLogout}
            onOpenSpotlight={() => setSpotOpen(true)}
          />
          <Spotlight
            session={session}
            userType={viewProfile?.user_type || "employee"}
            isOpen={spotOpen}
            onClose={() => setSpotOpen(false)}
            onPickSkill={(id) => handleSpotPick("skill", id)}
            onPickRole={(id, label) => handleSpotPick("role", id, label)}
            onRunAction={handleSpotAction}
          />
          <DemoViewAsBar
            session={session}
            demoState={demoState}
            onDemoState={setDemoState}
          />

          <div className="app-layout">
            <Routes>
              <Route
                path="/"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "admin" ? (
                    <Navigate to="/admin" replace />
                  ) : viewProfile?.user_type === "lnd" ? (
                    <Navigate to="/lnd/overview" replace />
                  ) : (
                    <DevelopmentPage
                      session={session}
                      profile={viewProfile}
                      onProfileUpdated={(updated) =>
                        setProfile((current) => ({ ...current, ...updated }))
                      }
                      skillsRevision={skillsRevision}
                      onOpenSpotlight={() => setSpotOpen(true)}
                    />
                  )
                }
              />
              <Route
                path="/graph"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "lnd" ? (
                    <GraphPage session={session} profile={viewProfile} />
                  ) : (
                    <Navigate to="/" replace />
                  )
                }
              />
              <Route
                path="/lnd"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "lnd" ? (
                    <Navigate to="/lnd/overview" replace />
                  ) : (
                    <ForbiddenPage />
                  )
                }
              />
              <Route
                path="/lnd/:section"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "lnd" ? (
                    <GraphPage session={session} profile={viewProfile} />
                  ) : (
                    <ForbiddenPage />
                  )
                }
              />
              <Route
                path="/profile"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "employee" ? (
                    <ProfilePage
                      session={session}
                      onProfileUpdated={(updatedProfile) =>
                        setProfile((current) => ({
                          ...current,
                          ...updatedProfile,
                        }))
                      }
                      onSkillsUpdated={() =>
                        setSkillsRevision((current) => current + 1)
                      }
                    />
                  ) : (
                    <ForbiddenPage />
                  )
                }
              />
              <Route
                path="/quiz"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "employee" ? (
                    <SkillQuizPage session={session} />
                  ) : (
                    <ForbiddenPage />
                  )
                }
              />
              <Route
                path="/admin"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "admin" ? (
                    <Navigate to="/admin/users" replace />
                  ) : (
                    <ForbiddenPage />
                  )
                }
              />
              <Route
                path="/admin/:tab"
                element={
                  <AdminPage
                    profile={viewProfile}
                    profileLoading={profileLoading}
                    session={session}
                  />
                }
              />
              <Route
                path="/test-pipeline"
                element={
                  profileLoading ? (
                    <PageLoading message="Checking access…" />
                  ) : viewProfile?.user_type === "admin" ? (
                    <TestPipelinePage />
                  ) : (
                    <ForbiddenPage />
                  )
                }
              />
              <Route path="/auth" element={<Navigate to="/" replace />} />
              <Route
                path="/auth/confirm"
                element={
                  <AuthConfirmPage
                    onRecovery={handleRecovery}
                    onPendingChange={handlePendingChange}
                  />
                }
              />
              <Route path="*" element={<NotFoundPage />} />
            </Routes>
          </div>
        </div>
      )}
    </BrowserRouter>
  );
}
