import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "motion/react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import Notice from "../components/common/Notice";
import EmptyState from "../components/common/EmptyState";
import { PageLoading } from "../components/common/LoadingState";
import { pushToast } from "../components/common/toast";
import { apiGet, apiPost } from "../api/client";
import { supabase } from "../lib/supabaseClient";
import { buildRoadmap } from "../lib/roadmap";
import usePageTitle from "../lib/usePageTitle";
import fetchAllRows from "../lib/fetchAllRows";
import { cleanRole } from "../lib/text";
import {
  multiSelectKey,
  onboardingDismissedKey,
  onboardingDoneKey,
  readFlag,
  spotlightUsedKey,
  writeFlag,
} from "../lib/flags";
import { previewBatchCascade } from "../lib/cascadePreview";
import {
  aspectsByParent,
  computeDerivedLevels,
  contextualKey,
  mergeEffectiveLevels,
} from "../lib/aspects";
import { resolveSelectedPlan } from "../lib/plan";
import PlanHeader from "../components/development/PlanHeader";
import StackPicker from "../components/development/StackPicker";
import RequirementChecklist from "../components/development/RequirementChecklist";
import WorkspaceTabs from "../components/development/WorkspaceTabs";
import WorkspaceSidebar from "../components/development/WorkspaceSidebar";
import RoleBrowser from "../components/development/RoleBrowser";
import RoleDetailSheet from "../components/development/RoleDetailSheet";
import SkillDetailSheet from "../components/development/SkillDetailSheet";
import AddSkillDialog from "../components/development/AddSkillDialog";
import MySkillsSection from "../components/development/MySkillsSection";
import OnboardingTour from "../components/development/OnboardingTour";
import FirstSessionChecklist from "../components/development/FirstSessionChecklist";

/* Stack choice per user+role.

   Source of truth is the `employee_plan_selections` row (see
   supabase_plan_selections.sql), so a pick survives a new tab/device/logout.
   sessionStorage is kept as a local mirror: it hydrates the UI instantly
   before the row is read and is the fallback when the table has not been
   migrated yet. */
const planSelectionKey = (userId, roleId) =>
  `plan-selection:${userId}:${roleId}`;
const planCompareKey = (userId, roleId) => `plan-compare:${userId}:${roleId}`;

const readStoredJson = (key) => {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || "{}");
    return saved && typeof saved === "object" ? saved : {};
  } catch {
    return {};
  }
};

const readPersistedSelection = (userId, roleId) => {
  if (!userId || !roleId) return {};
  return readStoredJson(planSelectionKey(userId, roleId));
};

const readPersistedCompare = (userId, roleId) => {
  if (!userId || !roleId) return {};
  return readStoredJson(planCompareKey(userId, roleId));
};

/* One "kept in this tab only" toast per session, however often the account
   sync fails (missing employee_plan_selections table, RLS, network). The
   console keeps the actionable detail for whoever operates the database. */
const warnStackSyncDown = (warnedRef, detail) => {
  console.warn(
    "Stack choice not synced to the account (apply supabase_plan_selections.sql):",
    detail,
  );
  if (warnedRef.current) return;
  warnedRef.current = true;
  pushToast(
    "error",
    "Your stack choice is being kept in this tab only - saving it to your " +
      "account isn't available yet.",
  );
};

/* The employee skill workspace: a target-first checklist that replaces the
   old dashboard + full-screen D3 graph. Owns all employee data loading and
   the draft -> cascade-batch save flow (moved out of GraphPage). */
export default function DevelopmentPage({
  session,
  profile,
  onProfileUpdated,
  skillsRevision = 0,
  onOpenSpotlight,
}) {
  const currentUserId = session?.user?.id || "";
  const draftKey = `skill-draft:${currentUserId}`;
  const navigate = useNavigate();
  usePageTitle("My plan");

  const [graphData, setGraphData] = useState(null);
  const [graphError, setGraphError] = useState("");
  const [employeeLoading, setEmployeeLoading] = useState(true);
  const [employee, setEmployee] = useState(null);
  const [roles, setRoles] = useState([]);

  const [targetSaving, setTargetSaving] = useState(false);

  const [plans, setPlans] = useState([]);
  const [plansError, setPlansError] = useState("");
  const [plansStale, setPlansStale] = useState(true);

  /* Stack comparison mode: off by default (one stack per group). When on,
     chips toggle independently and the plan unions every picked stack.
     Restored with the picks themselves - the ticked options are persisted
     in employee_plan_selections, so coming back without the mode would
     render them as a single chip. */
  const [compareStacks, setCompareStacks] = useState(() =>
    readFlag(multiSelectKey(currentUserId)),
  );
  const [multiPicks, setMultiPicks] = useState(() =>
    readPersistedCompare(currentUserId, profile?.target_role_id || ""),
  );
  const [planSelection, setPlanSelection] = useState(() =>
    readPersistedSelection(currentUserId, profile?.target_role_id || ""),
  );
  /* Whose server-side selection has been read. The persist effect waits for
     it, otherwise a fresh device would overwrite the saved pick with its
     empty local mirror before the read lands. */
  const [hydratedRoleId, setHydratedRoleId] = useState("");
  const lastPersistedRef = useRef("");
  const persistWarnedRef = useRef(false);
  /* Stack picks made inside a role sheet, keyed by role. Owned here because
     the sheet unmounts on close - local state there was destroyed - and
     because "Set as my target" applies them to the plan. Arrays of option
     labels; single mode keeps at most one. */
  const [sheetPicksByRole, setSheetPicksByRole] = useState({});
  const [sheetMultiSelect, setSheetMultiSelect] = useState(false);
  /* Set by saveTarget while a new target is being applied: those picks are
     newer than whatever row the server holds for the role, so the hydration
     read must not overwrite them with stale state. */
  const appliedRoleRef = useRef(null);

  const [draftLevels, setDraftLevels] = useState(() => {
    try {
      const draft = JSON.parse(sessionStorage.getItem(draftKey) || "{}");
      return Object.fromEntries(
        Object.entries(draft).filter(
          ([, value]) =>
            Number.isFinite(Number(value)) &&
            Number(value) >= 0 &&
            Number(value) <= 5,
        ),
      );
    } catch {
      return {};
    }
  });
  /* Contextual aspect drafts: "parent::aspect" -> level (0 removes the row).
     Persisted alongside global drafts so a refresh never loses radar edits. */
  const aspectDraftKey = `skill-aspect-draft:${currentUserId}`;
  const [aspectDrafts, setAspectDrafts] = useState(() => {
    try {
      const draft = JSON.parse(sessionStorage.getItem(aspectDraftKey) || "{}");
      return Object.fromEntries(
        Object.entries(draft).filter(
          ([key, value]) =>
            typeof key === "string" &&
            key.includes("::") &&
            Number.isFinite(Number(value)) &&
            Number(value) >= 0 &&
            Number(value) <= 5,
        ),
      );
    } catch {
      return {};
    }
  });
  /* Contextual aspect levels persisted in employee_aspect_levels. */
  const [contextualLevels, setContextualLevels] = useState({});
  const [savingSkills, setSavingSkills] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [saveSummary, setSaveSummary] = useState("");

  /* One sheet host for the whole workspace: a stack of views (role → skill).
     Only the top view renders; deeper views come back via the Back button. */
  const [sheetStack, setSheetStack] = useState([]);
  const [sheetExiting, setSheetExiting] = useState(false);
  const topSheet = sheetStack[sheetStack.length - 1] || null;
  const [addOpen, setAddOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  /* Deep links (Spotlight handoff) land in sessionStorage before mount;
     consume them here so the workspace opens on the requested tab. */
  const [tab, setTab] = useState(() => {
    try {
      const stored = sessionStorage.getItem(`dev-tab:${currentUserId}`);
      return ["plan", "roles", "skills"].includes(stored) ? stored : "plan";
    } catch {
      return "plan";
    }
  });

  /* ---- first-session onboarding ----
     Source of truth is the ACCOUNT (employees.onboarding_completed /
     onboarding_checklist_dismissed, supabase_onboarding.sql), so the tour
     plays once per account on every browser; the localStorage flag (see
     lib/flags.js) is only a same-browser cache. Either source being true
     keeps it quiet; absent/false everywhere = brand-new account -> the tour
     opens. Decided in state initializers rather than an effect so
     StrictMode's double-mount cannot swallow the first visit. */
  const serverTourDone = Boolean(profile?.onboarding_completed);
  const serverChecklistDismissed = Boolean(
    profile?.onboarding_checklist_dismissed,
  );
  const [tourOpen, setTourOpen] = useState(
    () => !(serverTourDone || readFlag(onboardingDoneKey(currentUserId))),
  );
  const [checklistDismissed, setChecklistDismissed] = useState(
    () =>
      serverChecklistDismissed ||
      readFlag(onboardingDismissedKey(currentUserId)),
  );
  /* Spotlight usage is recorded by App.jsx on first open; unknown storage
     defaults to true so the checklist never asks for a step already done. */
  const [spotlightUsed, setSpotlightUsed] = useState(() =>
    readFlag(spotlightUsedKey(currentUserId), true),
  );

  useEffect(() => {
    const onSpotlightUsed = () => setSpotlightUsed(true);
    window.addEventListener("spotlight-used", onSpotlightUsed);
    return () => window.removeEventListener("spotlight-used", onSpotlightUsed);
  }, []);

  /* Fire-and-forget write of onboarding state to the ACCOUNT (own-row RLS
     write). The UI has already flipped; a failed write only means the tour
     replays once on another browser. */
  const persistOnboarding = useCallback(
    (patch) => {
      if (!supabase || !currentUserId) return;
      supabase
        .from("employees")
        .update(patch)
        .eq("id", currentUserId)
        .then(({ error }) => {
          if (error)
            console.warn("Could not save onboarding state:", error.message);
        });
    },
    [currentUserId],
  );

  const finishTour = useCallback(() => {
    setTourOpen(false);
    writeFlag(onboardingDoneKey(currentUserId), true);
    persistOnboarding({ onboarding_completed: true });
  }, [currentUserId, persistOnboarding]);

  const dismissOnboarding = useCallback(() => {
    writeFlag(onboardingDismissedKey(currentUserId), true);
    setChecklistDismissed(true);
    persistOnboarding({ onboarding_checklist_dismissed: true });
  }, [currentUserId, persistOnboarding]);

  /* Migration for browsers that finished onboarding before it was
     account-level: if THIS browser remembers completion but the account row
     doesn't say so, push it up once so another browser can't replay what
     the user already did. */
  const onboardingBackfilled = useRef(false);
  useEffect(() => {
    if (
      onboardingBackfilled.current ||
      !supabase ||
      !currentUserId ||
      !profile
    )
      return;
    onboardingBackfilled.current = true;
    const patch = {};
    if (
      !profile.onboarding_completed &&
      readFlag(onboardingDoneKey(currentUserId))
    )
      patch.onboarding_completed = true;
    if (
      !profile.onboarding_checklist_dismissed &&
      readFlag(onboardingDismissedKey(currentUserId))
    )
      patch.onboarding_checklist_dismissed = true;
    if (!Object.keys(patch).length) return;
    supabase
      .from("employees")
      .update(patch)
      .eq("id", currentUserId)
      .then(({ error }) => {
        if (error)
          console.warn(
            "Could not sync onboarding to the account:",
            error.message,
          );
        else onProfileUpdated?.(patch);
      });
  }, [currentUserId, profile, onProfileUpdated]);

  const showChecklist = !tourOpen && !checklistDismissed;

  /* Per-role plans for the Roles tab (lazily loaded, invalidated on save). */
  const [rolePlansByRole, setRolePlansByRole] = useState({});
  const [rolePlansStale, setRolePlansStale] = useState(true);
  const rolePlansLoading =
    tab === "roles" && rolePlansStale && Boolean(employee) && roles.length > 0;

  const dirtyCount =
    Object.keys(draftLevels).length + Object.keys(aspectDrafts).length;

  /* ---- data loading (moved from GraphPage) ---- */

  useEffect(() => {
    apiGet("/analysis/graph")
      .then((data) => {
        const nodeById = Object.create(null);
        data.nodes.forEach((n) => (nodeById[n.id] = n));
        setGraphData({ ...data, nodeById });
      })
      .catch((error) => {
        console.error("Unable to load skill graph:", error);
        setGraphError(error.message || "Unable to load the skill graph.");
      });
  }, []);

  useEffect(() => {
    if (!supabase) return undefined;
    let active = true;

    const loadActiveRoles = async () => {
      // Paged to completion on every table: these six lists are joined in
      // memory, so a silently capped response would produce a role whose
      // requirements/options quietly stop at the server's row limit.
      const [
        rolesResult,
        requirementsResult,
        groupsResult,
        optionsResult,
        optionSkillsResult,
        skillsResult,
      ] = await Promise.all([
        fetchAllRows(() =>
          supabase
            .from("roles")
            .select("id,role_key,name,source_document_id", { count: "exact" })
            .eq("is_active", true)
            .order("name"),
        ),
        fetchAllRows(() =>
          supabase
            .from("role_requirements")
            .select("role_id,skill_id,required_level", { count: "exact" }),
        ),
        fetchAllRows(() =>
          supabase
            .from("role_alternative_groups")
            .select("id,role_id,group_label", { count: "exact" }),
        ),
        fetchAllRows(() =>
          supabase
            .from("role_alternative_options")
            .select("id,group_id,label,sort_order", { count: "exact" })
            .order("sort_order"),
        ),
        fetchAllRows(() =>
          supabase
            .from("role_alternative_option_skills")
            .select("option_id,skill_id,required_level", { count: "exact" }),
        ),
        fetchAllRows(() =>
          supabase.from("skills").select("id,skill_key", { count: "exact" }),
        ),
      ]);
      if (!active) return;
      const loadError =
        rolesResult.error ||
        requirementsResult.error ||
        groupsResult.error ||
        optionsResult.error ||
        optionSkillsResult.error ||
        skillsResult.error;
      if (loadError) {
        console.error(
          "Unable to load the Supabase role catalogue:",
          loadError.message,
        );
        return;
      }

      const keyById = Object.fromEntries(
        (skillsResult.data || []).map((skill) => [skill.id, skill.skill_key]),
      );
      const optionSkills = optionSkillsResult.data || [];
      const options = optionsResult.data || [];
      const groups = groupsResult.data || [];
      const databaseRoles = (rolesResult.data || []).map((role) => ({
        id: role.id,
        role_key: role.role_key,
        name: role.name,
        jd_document_id: role.source_document_id || null,
        mandatory: Object.fromEntries(
          (requirementsResult.data || [])
            .filter(
              (requirement) =>
                requirement.role_id === role.id &&
                keyById[requirement.skill_id],
            )
            .map((requirement) => [
              keyById[requirement.skill_id],
              requirement.required_level,
            ]),
        ),
        alternative_groups: groups
          .filter((group) => group.role_id === role.id)
          .map((group) => ({
            group_label: group.group_label,
            options: options
              .filter((option) => option.group_id === group.id)
              .map((option) => ({
                label: option.label,
                skills: Object.fromEntries(
                  optionSkills
                    .filter(
                      (row) =>
                        row.option_id === option.id && keyById[row.skill_id],
                    )
                    .map((row) => [keyById[row.skill_id], row.required_level]),
                ),
              })),
          })),
      }));
      setRoles(databaseRoles.map(cleanRole));
    };

    loadActiveRoles();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!supabase || !currentUserId) return undefined;
    let active = true;

    const loadPersistedSkills = async () => {
      const { data, error } = await supabase
        .from("employee_skills")
        .select("level, source, skills(skill_key)")
        .eq("employee_id", currentUserId);

      if (!active) return;
      if (error) {
        setGraphError(`Unable to load saved skills: ${error.message}`);
        return;
      }

      const levels = {};
      const sources = {};
      (data || []).forEach((row) => {
        const relatedSkill = Array.isArray(row.skills)
          ? row.skills[0]
          : row.skills;
        if (relatedSkill?.skill_key) {
          levels[relatedSkill.skill_key] = Number(row.level) || 0;
          sources[relatedSkill.skill_key] = row.source;
        }
      });

      setEmployee({
        id: currentUserId,
        name:
          profile?.full_name ||
          session.user.user_metadata?.full_name ||
          session.user.email ||
          "Current user",
        skills: levels,
        sources,
      });
      setEmployeeLoading(false);
    };

    loadPersistedSkills();
    return () => {
      active = false;
    };
  }, [currentUserId, profile?.full_name, session?.user, skillsRevision]);

  /* Contextual aspect levels (employee_aspect_levels). Missing table
     (pre-aspect DB) resolves to {} so derivation falls back to globals. */
  useEffect(() => {
    if (!supabase || !currentUserId || !graphData) return undefined;
    let active = true;
    const loadAspects = async () => {
      try {
        const [{ data: aspectRows }, { data: skillRows }] = await Promise.all([
          supabase
            .from("employee_aspect_levels")
            .select("level, parent_skill_id, aspect_skill_id")
            .eq("employee_id", currentUserId),
          supabase.from("skills").select("id,skill_key"),
        ]);
        if (!active) return;
        const keyById = Object.fromEntries(
          (skillRows || []).map((s) => [s.id, s.skill_key]),
        );
        const contextual = {};
        (aspectRows || []).forEach((row) => {
          const parent = keyById[row.parent_skill_id];
          const aspect = keyById[row.aspect_skill_id];
          if (parent && aspect) {
            contextual[contextualKey(parent, aspect)] = Number(row.level) || 0;
          }
        });
        setContextualLevels(contextual);
      } catch {
        if (active) setContextualLevels({});
      }
    };
    loadAspects();
    return () => {
      active = false;
    };
  }, [currentUserId, graphData, skillsRevision]);

  /* Persist aspect drafts alongside global drafts. */
  useEffect(() => {
    try {
      if (Object.keys(aspectDrafts).length) {
        sessionStorage.setItem(aspectDraftKey, JSON.stringify(aspectDrafts));
      } else {
        sessionStorage.removeItem(aspectDraftKey);
      }
    } catch {
      /* Storage may be unavailable. */
    }
  }, [aspectDraftKey, aspectDrafts]);

  /* ---- plans ---- */

  /* The target lives in the employee profile; saveTarget updates it via
     onProfileUpdated, so there is no separate local copy to keep in sync. */
  const targetId = profile?.target_role_id || "";
  const role = roles.find((r) => r.id === targetId) || null;
  const globalSkills = useMemo(() => employee?.skills || {}, [employee]);

  /* Aspect graph + derived levels. employeeSkills is display-ready: global
     leaf levels overlaid with derived parents (float 0..5, one decimal). */
  const aspectsGrouped = useMemo(
    () => aspectsByParent(graphData?.aspects || []),
    [graphData],
  );
  const derivedLevels = useMemo(
    () => computeDerivedLevels(globalSkills, contextualLevels, aspectsGrouped),
    [globalSkills, contextualLevels, aspectsGrouped],
  );
  const derivedCount = useMemo(
    () => Object.keys(derivedLevels).length,
    [derivedLevels],
  );
  /* Preview aspect drafts on top of persisted contextuals for instant radar
     feedback before saving. */
  const previewContextual = useMemo(
    () => ({ ...contextualLevels, ...aspectDrafts }),
    [contextualLevels, aspectDrafts],
  );
  const employeeSkills = useMemo(
    () =>
      mergeEffectiveLevels(
        { ...globalSkills, ...draftLevels },
        previewContextual,
        aspectsGrouped,
      ),
    [globalSkills, draftLevels, previewContextual, aspectsGrouped],
  );
  /* Saved display (no drafts): what MySkillsSection lists. Derived parents
     included so aspect-composed skills appear with their float levels. */
  const savedEffective = useMemo(
    () => mergeEffectiveLevels(globalSkills, contextualLevels, aspectsGrouped),
    [globalSkills, contextualLevels, aspectsGrouped],
  );
  const savedEmployee = useMemo(
    () => (employee ? { ...employee, skills: savedEffective } : employee),
    [employee, savedEffective],
  );
  const plansLoading = plansStale && Boolean(role) && Boolean(employee);

  useEffect(() => {
    if (!role || !employee || !plansStale) return undefined;
    let active = true;
    apiPost(
      "/analysis/role-plans",
      {
        employee_levels: employee.skills,
        role: {
          job_id: role.id,
          title: role.name,
          mandatory: role.mandatory,
          alternative_groups: role.alternative_groups,
        },
        sort_mode: "missing",
      },
      { accessToken: session?.access_token },
    )
      .then((data) => {
        if (active) {
          setPlans(data.plans || []);
          setPlansError("");
          setPlansStale(false);
        }
      })
      .catch((err) => {
        if (active) {
          setPlans([]);
          setPlansError(err.message || "Unable to load your learning plan.");
          setPlansStale(false);
        }
      });
    return () => {
      active = false;
    };
  }, [role, employee, plansStale, session?.access_token]);

  /* Read the saved stack choice for the target role. The server row wins
     over the local mirror (it survives devices), but only when it actually
     holds a pick - an empty row or an unapplied
     supabase_plan_selections.sql migration keeps the mirror. */
  useEffect(() => {
    if (!currentUserId || !targetId) return undefined;
    let active = true;
    lastPersistedRef.current = "";
    (async () => {
      const { data, error } = await supabase
        .from("employee_plan_selections")
        .select("selection, compare_selection")
        .eq("employee_id", currentUserId)
        .eq("role_id", targetId)
        .maybeSingle();
      if (!active) return;
      // Picks just applied from a role sheet outrank the row the server has
      // for this role: keep them (the persist effect writes them back).
      const skipServer = appliedRoleRef.current === targetId;
      appliedRoleRef.current = null;
      if (error) {
        warnStackSyncDown(persistWarnedRef, error.message);
      } else {
        const selection = data?.selection || {};
        const compare = data?.compare_selection || {};
        // Dev-facing breadcrumb: the difference between "no row yet" and "the
        // read is failing" is exactly what makes this feature confusing.
        console.info(
          "[stack-sync] read",
          skipServer
            ? "kept picks applied from the role sheet"
            : data
              ? "row found"
              : "no row for this role yet",
        );
        if (
          !skipServer &&
          (Object.keys(selection).length || Object.keys(compare).length)
        ) {
          lastPersistedRef.current = JSON.stringify({
            selection,
            compare_selection: compare,
          });
          setPlanSelection(selection);
          setMultiPicks(compare);
        }
      }
      setHydratedRoleId(targetId);
    })();
    return () => {
      active = false;
    };
  }, [currentUserId, targetId]);

  /* Persist the chosen stack per user+role: the sessionStorage mirror keeps
     the workspace instant and offline-safe, the employee_plan_selections row
     makes it survive a new device. Writes wait for the server read above and
     only run when the payload actually changed. */
  useEffect(() => {
    if (!targetId || hydratedRoleId !== targetId) return;
    const payload = { selection: planSelection, compare_selection: multiPicks };
    const serialized = JSON.stringify(payload);
    if (lastPersistedRef.current === serialized) return;
    lastPersistedRef.current = serialized;

    try {
      sessionStorage.setItem(
        planSelectionKey(currentUserId, targetId),
        JSON.stringify(planSelection),
      );
      sessionStorage.setItem(
        planCompareKey(currentUserId, targetId),
        JSON.stringify(multiPicks),
      );
    } catch {
      /* Mirror unavailable; the row below is still written. */
    }

    // Always attempt the write, even after a failed read: the table may get
    // created while this tab is open, and the next pick should sync without
    // requiring a reload (the read can only gate hydration, never saving).
    supabase
      .from("employee_plan_selections")
      .upsert(
        {
          employee_id: currentUserId,
          role_id: targetId,
          selection: planSelection,
          compare_selection: multiPicks,
        },
        { onConflict: "employee_id,role_id" },
      )
      // Request the written row back: an RLS `with check` rejection returns
      // NO error and NO rows, which would otherwise be reported as success.
      .select("employee_id, role_id")
      .then(({ data, error }) => {
        if (error) {
          warnStackSyncDown(persistWarnedRef, error.message);
          return;
        }
        if (Array.isArray(data) && data.length === 0) {
          warnStackSyncDown(
            persistWarnedRef,
            "upsert matched no row (RLS rejected the write)",
          );
          return;
        }
        console.info("[stack-sync] wrote row for role", targetId);
      });
  }, [currentUserId, targetId, planSelection, multiPicks, hydratedRoleId]);

  /* Plans for every role, loaded the first time the Roles tab opens (and
     re-loaded after skill changes invalidate the cache). */
  useEffect(() => {
    if (tab !== "roles" || !rolePlansStale) return;
    if (!employee || !roles.length || !graphData) return;
    Promise.all(
      roles.map((r) =>
        apiPost(
          "/analysis/role-plans",
          {
            employee_levels: employee.skills,
            role: {
              job_id: r.id,
              title: r.name,
              mandatory: r.mandatory,
              alternative_groups: r.alternative_groups,
            },
            sort_mode: "missing",
          },
          { accessToken: session?.access_token },
        )
          .then((data) => [r.id, data.plans || []])
          .catch((err) => {
            console.error(`Unable to load plans for role ${r.name}:`, err);
            return [r.id, []];
          }),
      ),
    ).then((entries) => {
      setRolePlansByRole(Object.fromEntries(entries));
      setRolePlansStale(false);
    });
  }, [tab, rolePlansStale, employee, roles, graphData, session?.access_token]);

  const { plan, matched: planMatched } = useMemo(
    () => resolveSelectedPlan(plans, planSelection),
    [plans, planSelection],
  );

  /* In compare mode the plan is the UNION of mandatory requirements plus
     every picked stack across all groups (built client-side; the backend's
     plan engine handles single combinations). With no picks yet we fall
     back to the resolved single plan so the checklist stays populated. */
  const activePlan = useMemo(() => {
    if (!compareStacks || !role) return plan;
    const picked = role.alternative_groups?.some(
      (group) => (multiPicks[group.group_label] || []).length > 0,
    );
    if (!picked) return plan;

    const requirements = Object.entries(role.mandatory).map(([skill, lvl]) => ({
      skill,
      required_level: lvl,
    }));
    role.alternative_groups?.forEach((group) =>
      (multiPicks[group.group_label] || []).forEach((label) => {
        const option = group.options.find((o) => o.label === label);
        if (!option) return;
        Object.entries(option.skills || {}).forEach(([skill, lvl]) => {
          const existing = requirements.find((r) => r.skill === skill);
          if (existing) {
            existing.required_level = Math.max(existing.required_level, lvl);
          } else {
            requirements.push({ skill, required_level: lvl });
          }
        });
      }),
    );
    const label =
      role.alternative_groups
        ?.flatMap((group) => multiPicks[group.group_label] || [])
        .join(" + ") || "Required skills";
    return {
      label,
      stack_options: {},
      requirements,
      missing: [],
      missing_count: 0,
      ready: false,
      per_requirement: [],
      unmet_targets: [],
      synthetic: true,
    };
  }, [compareStacks, role, multiPicks, plan]);

  const roadmap = useMemo(
    () =>
      activePlan && graphData
        ? buildRoadmap(graphData, activePlan.requirements || [], employeeSkills)
        : { nodes: [], links: [] },
    [activePlan, graphData, employeeSkills],
  );

  const readiness = useMemo(
    () => ({
      met: roadmap.nodes.filter((node) => node.met).length,
      total: roadmap.nodes.length,
      planLabel: activePlan?.label,
    }),
    [roadmap, activePlan],
  );

  /* Sidebar suggestions: unlocked but unlearned, ranked by unlock score.
     When Jev is configured, a debounced server ranking (value vs effort
     Scores, composed in code) reorders them; otherwise the local order
     stands and nothing ever waits on the network. Stale ranks are ignored
     by key instead of cleared, so no render-time syncing is needed. */
  const [jevOn, setJevOn] = useState(false);
  const [ranked, setRanked] = useState({ key: "", order: [] });
  useEffect(() => {
    let active = true;
    apiGet("/aspects/jev-status", { accessToken: session?.access_token })
      .then((res) => {
        if (active) setJevOn(Boolean(res?.configured));
      })
      .catch(() => {
        if (active) setJevOn(false);
      });
    return () => {
      active = false;
    };
  }, [session?.access_token]);
  const rankCandidates = useMemo(() => {
    if (!jevOn || !graphData || !role) return null;
    const unmet = (roadmap.nodes || [])
      .filter((n) => !n.met)
      .sort((a, b) => (b.unlockScore || 0) - (a.unlockScore || 0))
      .slice(0, 12);
    if (unmet.length < 2) return null;
    return {
      key: unmet.map((n) => n.id).join("|"),
      nodes: unmet,
    };
  }, [jevOn, graphData, roadmap, role]);
  const sidebarSuggestions = useMemo(() => {
    if (!graphData) return [];
    const base = graphData.nodes
      .filter((node) => !savedEffective[node.id])
      .filter((node) =>
        (graphData.links || [])
          .filter((l) => l.kind === "requires" && l.target === node.id)
          .every(
            (l) =>
              (savedEffective[l.source] || 0) >=
              (Number(l.required_level) || 1),
          ),
      )
      .sort((a, b) => (b.unlockScore || 0) - (a.unlockScore || 0))
      .slice(0, 8);
    const order =
      ranked.key && rankCandidates && ranked.key === rankCandidates.key
        ? ranked.order
        : null;
    if (order?.length) {
      const rank = new Map(order.map((id, i) => [id, i]));
      return [...base].sort(
        (a, b) => (rank.get(a.id) ?? 999) - (rank.get(b.id) ?? 999),
      );
    }
    return base.slice(0, 5);
  }, [graphData, savedEffective, ranked, rankCandidates]);
  useEffect(() => {
    if (!rankCandidates) return undefined;
    const { key, nodes } = rankCandidates;
    const timer = setTimeout(() => {
      const held = Object.entries(savedEffective)
        .filter(([, lvl]) => Number(lvl) >= 3)
        .map(([skill]) => graphData.nodeById[skill]?.label || skill)
        .slice(0, 12);
      apiPost(
        "/analysis/rank-next",
        {
          employee_summary: `Employee targeting ${role.name || "a role"}${
            held.length ? `; strong in ${held.join(", ")}` : ""
          }.`,
          candidates: nodes.map((n) => ({
            skill: n.id,
            label: graphData.nodeById[n.id]?.label || n.id,
            gap: Math.max(0, (n.required || 1) - (n.current || 0)),
            unlock: n.unlockScore || graphData.nodeById[n.id]?.unlockScore || 0,
          })),
        },
        { accessToken: session?.access_token },
      )
        .then((res) => {
          if (res?.method === "jev" && Array.isArray(res.ordered)) {
            setRanked({ key, order: res.ordered.map((o) => o.skill) });
          }
        })
        .catch(() => {});
    }, 700);
    return () => clearTimeout(timer);
  }, [rankCandidates, graphData, role, savedEffective, session?.access_token]);

  /* Topological index over requires edges, used to fold draft previews in
     prerequisite order like the backend does. */
  const topoIndex = useMemo(() => {
    if (!graphData) return {};
    const outAdj = {};
    const indegree = {};
    graphData.nodes.forEach((n) => {
      outAdj[n.id] = [];
      indegree[n.id] = 0;
    });
    graphData.links.forEach((l) => {
      if (l.kind !== "requires") return;
      outAdj[l.source]?.push(l.target);
      indegree[l.target] = (indegree[l.target] || 0) + 1;
    });
    const queue = graphData.nodes
      .filter((n) => !indegree[n.id])
      .map((n) => n.id);
    const index = {};
    let i = 0;
    while (queue.length) {
      const id = queue.shift();
      index[id] = i++;
      (outAdj[id] || []).forEach((target) => {
        indegree[target]--;
        if (!indegree[target]) queue.push(target);
      });
    }
    return index;
  }, [graphData]);

  /* ---- draft + save flow (moved from GraphPage) ---- */

  useEffect(() => {
    try {
      if (dirtyCount)
        sessionStorage.setItem(draftKey, JSON.stringify(draftLevels));
      else sessionStorage.removeItem(draftKey);
    } catch {
      /* Storage may be unavailable; leave-page protection still applies. */
    }
  }, [draftKey, draftLevels, dirtyCount]);

  useEffect(() => {
    if (!dirtyCount && !savingSkills) return undefined;
    const warn = (event) => {
      event.preventDefault();
      event.returnValue = "";
    };
    const guard = (event) => {
      const anchor = event.target.closest?.("a[href]");
      const logout = event.target
        .closest?.("button")
        ?.textContent?.includes("Logout");
      if (!anchor && !logout) return;
      if (
        anchor &&
        (anchor.target === "_blank" ||
          anchor.getAttribute("href")?.startsWith("#"))
      )
        return;
      if (
        savingSkills ||
        !window.confirm(
          "You have unsaved skill changes. Leave and discard them?",
        )
      ) {
        event.preventDefault();
        event.stopPropagation();
      } else {
        // Discard BOTH draft kinds synchronously: the state updates below
        // are lost on unmount, but storage removal survives it, a reload
        // must not resurrect a discarded draft.
        try {
          sessionStorage.removeItem(draftKey);
          sessionStorage.removeItem(aspectDraftKey);
        } catch {
          /* unavailable storage */
        }
        setDraftLevels({});
        setAspectDrafts({});
      }
    };
    window.addEventListener("beforeunload", warn);
    document.addEventListener("click", guard, true);
    return () => {
      window.removeEventListener("beforeunload", warn);
      document.removeEventListener("click", guard, true);
    };
  }, [dirtyCount, savingSkills, draftKey, aspectDraftKey]);

  /* Stable callbacks: they flow into memoized rows, so a draft edit only
     re-renders the row that changed. */
  const handleSetLevel = useCallback(
    (skillId, level) => {
      if (savingSkills) return;
      // Derived parents cannot be set directly, edit their aspects instead.
      if (aspectsGrouped[skillId]?.length) return;
      const saved = globalSkills[skillId] || 0;
      setDraftLevels((previous) => {
        const next = { ...previous };
        if (level === saved) delete next[skillId];
        else next[skillId] = level;
        return next;
      });
      setSaveError("");
      setSaveSummary("");
    },
    [savingSkills, globalSkills, aspectsGrouped],
  );

  const discardSkillChanges = useCallback(() => {
    if (!savingSkills) {
      setDraftLevels({});
      setAspectDrafts({});
      setSaveError("");
      setSaveSummary("");
    }
  }, [savingSkills]);

  /* Aspect drafts are contextual ("how good at <aspect> when in <parent>").
     They never touch the global level, Go stays 0 while Python is edited. */
  const handleSetAspectLevel = useCallback(
    (parent, aspect, level) => {
      if (savingSkills) return;
      const key = contextualKey(parent, aspect);
      const saved = contextualLevels[key] ?? globalSkills[aspect] ?? 0;
      setAspectDrafts((previous) => {
        const next = { ...previous };
        if (Number(level) === Number(saved)) delete next[key];
        else next[key] = Number(level);
        return next;
      });
      setSaveError("");
      setSaveSummary("");
    },
    [savingSkills, contextualLevels, globalSkills],
  );

  const openDetail = useCallback((skillId, rootParentId = null) => {
    setSheetStack((stack) => [
      ...stack,
      { type: "skill", id: skillId, rootParentId },
    ]);
  }, []);

  const openRoleSheet = useCallback(
    (roleId) => {
      setSheetStack([{ type: "role", id: roleId }]);
      // Materialise the plan's saved stacks into the sheet's own copy. Done
      // here (a user event) rather than in an effect: the sheet unmounts on
      // close, so it starts empty every time and needs seeding on open.
      if (roleId !== targetId) return;
      setSheetPicksByRole((previous) => {
        if (previous[roleId]) return previous;
        const seeded = {};
        for (const [group, option] of Object.entries(planSelection)) {
          if (option) seeded[group] = [option];
        }
        for (const [group, options] of Object.entries(multiPicks)) {
          if (Array.isArray(options) && options.length) seeded[group] = options;
        }
        return Object.keys(seeded).length
          ? { ...previous, [roleId]: seeded }
          : previous;
      });
    },
    [targetId, planSelection, multiPicks],
  );

  /* Spotlight handoff: open a skill/role pushed from the global ⌘K overlay,
     whether the workspace was already mounted (live event) or not yet
     (sessionStorage consumed on mount). */
  useEffect(() => {
    const consumeStored = () => {
      try {
        const skillId = sessionStorage.getItem(`skill-open:${currentUserId}`);
        const roleId = sessionStorage.getItem(`role-open:${currentUserId}`);
        if (skillId) {
          sessionStorage.removeItem(`skill-open:${currentUserId}`);
          openDetail(skillId);
        } else if (roleId) {
          sessionStorage.removeItem(`role-open:${currentUserId}`);
          openRoleSheet(roleId);
        }
      } catch {
        /* unavailable storage; live events still work */
      }
    };
    consumeStored();
    const onSpotlight = (event) => {
      const { kind, id } = event.detail || {};
      if (kind === "skill" && id) openDetail(id);
      else if (kind === "role" && id) openRoleSheet(id);
    };
    window.addEventListener("open-skill", onSpotlight);
    return () => window.removeEventListener("open-skill", onSpotlight);
  }, [currentUserId, openDetail, openRoleSheet]);

  /* Spotlight tab handoff: jump straight to plan / roles / skills. */
  useEffect(() => {
    const consumeStoredTab = () => {
      try {
        const tab = sessionStorage.getItem(`dev-tab:${currentUserId}`);
        if (tab && ["plan", "roles", "skills"].includes(tab)) {
          sessionStorage.removeItem(`dev-tab:${currentUserId}`);
          setTab(tab);
        }
      } catch {
        /* unavailable storage; live events still work */
      }
    };
    consumeStoredTab();
    const onDevTab = (event) => {
      const tab = event.detail;
      if (tab && ["plan", "roles", "skills"].includes(tab)) setTab(tab);
    };
    window.addEventListener("dev-tab", onDevTab);
    return () => window.removeEventListener("dev-tab", onDevTab);
  }, [currentUserId]);

  const popSheet = useCallback(() => {
    setSheetStack((stack) => stack.slice(0, -1));
  }, []);

  const handleStackSelect = useCallback(
    (groupLabel, optionLabel) => {
      if (compareStacks) {
        const currentOptions = multiPicks[groupLabel] || [];
        const nextOptions = currentOptions.includes(optionLabel)
          ? currentOptions.filter((label) => label !== optionLabel)
          : [...currentOptions, optionLabel];
        setMultiPicks({ ...multiPicks, [groupLabel]: nextOptions });
        // Keep the single-pick view (and what it persists) in step with the
        // ticks: it is what single mode restores as, and what a reload shows
        // when "multi-select" was not turned back on.
        setPlanSelection((previous) => {
          const next = { ...previous };
          if (!nextOptions.length) delete next[groupLabel];
          else if (!nextOptions.includes(previous[groupLabel])) {
            next[groupLabel] = nextOptions[0];
          }
          return next;
        });
        return;
      }
      setPlanSelection((previous) => {
        const next = { ...previous };
        if (!optionLabel) delete next[groupLabel];
        else next[groupLabel] = optionLabel;
        return next;
      });
    },
    [compareStacks, multiPicks],
  );

  /* Crossing into compare mode must never look like it wiped the pick, and
     must never destroy a restored one: multiPicks can already hold the
     options saved on the server (from another tab/session), so seed only the
     groups that have nothing ticked, or whose single pick is no longer among
     the ticked options (it was changed in single mode after those ticks). */
  const handleCompareToggle = (checked) => {
    setCompareStacks(checked);
    writeFlag(multiSelectKey(currentUserId), checked);
    if (checked) {
      setMultiPicks((previous) => {
        const seeded = { ...previous };
        for (const [group, option] of Object.entries(planSelection)) {
          if (!option) continue;
          const existing = seeded[group];
          if (!Array.isArray(existing) || !existing.length) {
            seeded[group] = [option];
          } else if (!existing.includes(option)) {
            seeded[group] = [option];
          }
        }
        return seeded;
      });
      return;
    }
    setPlanSelection((current) => {
      const next = { ...current };
      for (const [group, options] of Object.entries(multiPicks)) {
        if (!Array.isArray(options) || options.length === 0) continue;
        next[group] = options.includes(current[group])
          ? current[group]
          : options[0];
      }
      return next;
    });
  };

  /* ---- role-sheet stack picks ----
     The sheet is a controlled view over these: it unmounts on close, so
     owning the state here is what lets a pick survive the sheet closing and
     lets "Set as my target" apply it. When the sheet shows the current
     target its picks ARE the plan selection, so both stay in step (the
     plan's copy is the one persisted per role). */
  const handleSheetPick = (roleId, groupLabel, labels) => {
    setSheetPicksByRole((previous) => ({
      ...previous,
      [roleId]: { ...(previous[roleId] || {}), [groupLabel]: labels },
    }));
    if (roleId !== targetId) return;
    setPlanSelection((previous) => {
      const next = { ...previous };
      if (!labels.length) delete next[groupLabel];
      else next[groupLabel] = labels[0];
      return next;
    });
    setMultiPicks((previous) => ({ ...previous, [groupLabel]: labels }));
  };

  const handleSheetToggleMulti = (checked) => setSheetMultiSelect(checked);

  /* "Add a skill" only opens the detail sheet; nothing is modified until
     the user explicitly picks a level there. */
  const handlePickSkill = useCallback(
    (skillId) => {
      openDetail(skillId);
    },
    [openDetail],
  );

  /* Sheet exit: X / Escape / backdrop close the ENTIRE sheet (the Back
     button is what steps back one view). Closing flips the exiting flag so
     the panel springs off screen (motion), then unmounts. */
  const closeTopSheet = useCallback(() => {
    if (sheetExiting) return;
    setSheetExiting(true);
    setTimeout(() => {
      setSheetStack([]);
      setSheetExiting(false);
    }, 300);
  }, [sheetExiting]);

  const saveSkillChanges = async () => {
    if (savingSkills || !dirtyCount) return;
    setSavingSkills(true);
    setSaveError("");
    setSaveSummary("");
    try {
      // 1) Global leaf drafts go through the requires-cascade endpoint.
      if (Object.keys(draftLevels).length) {
        const result = await apiPost(
          "/analysis/cascade-batch",
          {
            changes: Object.entries(draftLevels).map(([skill, level]) => ({
              skill,
              level,
            })),
            expected_levels: globalSkills,
          },
          { accessToken: session.access_token },
        );
        const sources = { ...employee.sources };
        result.changes.forEach((change) => {
          sources[change.skill] = change.is_direct
            ? "self_assessed"
            : "cascade";
        });
        setEmployee((previous) => ({
          ...previous,
          skills: result.final_levels,
          sources,
        }));
        setDraftLevels({});
        const automatic = result.changes.filter((change) => !change.is_direct);
        pushToast(
          "success",
          automatic.length
            ? `Changes saved. Prerequisite adjustments: ${automatic
                .map(
                  (change) =>
                    `${graphData?.nodeById[change.skill]?.label || change.skill} → ${change.new_level}`,
                )
                .join(", ")}.`
            : "Your skill changes have been saved.",
        );
      }
      // 2) Contextual aspect drafts go through /aspects/levels, grouped by parent.
      if (Object.keys(aspectDrafts).length) {
        const byParent = {};
        Object.entries(aspectDrafts).forEach(([key, level]) => {
          const [parent, aspect] = key.split("::");
          if (!parent || !aspect) return;
          if (!byParent[parent]) byParent[parent] = [];
          byParent[parent].push({ aspect, level });
        });
        const failures = [];
        for (const [parent, levels] of Object.entries(byParent)) {
          try {
            await apiPost(
              "/aspects/levels",
              { parent, levels },
              { accessToken: session.access_token },
            );
          } catch (err) {
            failures.push(
              `${graphData?.nodeById[parent]?.label || parent}: ${err.message}`,
            );
          }
        }
        if (failures.length) {
          throw new Error(`Aspect save failed: ${failures.join("; ")}`);
        }
        // Refresh contextuals from the server response path: re-read rows.
        try {
          const [{ data: aspectRows }, { data: skillRows }] = await Promise.all(
            [
              supabase
                .from("employee_aspect_levels")
                .select("level, parent_skill_id, aspect_skill_id")
                .eq("employee_id", currentUserId),
              supabase.from("skills").select("id,skill_key"),
            ],
          );
          const keyById = Object.fromEntries(
            (skillRows || []).map((s) => [s.id, s.skill_key]),
          );
          const contextual = {};
          (aspectRows || []).forEach((row) => {
            const parent = keyById[row.parent_skill_id];
            const aspect = keyById[row.aspect_skill_id];
            if (parent && aspect) {
              contextual[contextualKey(parent, aspect)] =
                Number(row.level) || 0;
            }
          });
          setContextualLevels(contextual);
        } catch {
          // Table may predate migration, merge drafts locally instead.
          setContextualLevels((prev) => ({ ...prev, ...aspectDrafts }));
        }
        setAspectDrafts({});
        pushToast("success", "Aspect levels saved. Derived skills updated.");
      }
      // Per-role readiness summaries and the current plan are now stale.
      setRolePlansByRole({});
      setRolePlansStale(true);
      setPlansStale(true);
    } catch (err) {
      console.error("Skill save failed:", err);
      setSaveError(err.message);
      // Toast so a failure is never silent, even if the bar is overlooked.
      pushToast("error", `Saving failed: ${err.message}`);
      // A storage/network failure can occur after the server committed
      // writes. Refresh the baseline, retain the draft, allow safe retry.
      try {
        const { data, error } = await supabase
          .from("employee_skills")
          .select("level, source, skills(skill_key)")
          .eq("employee_id", currentUserId);
        if (error) throw error;
        const skills = {};
        const sources = {};
        (data || []).forEach((row) => {
          const key = (Array.isArray(row.skills) ? row.skills[0] : row.skills)
            ?.skill_key;
          if (key) {
            skills[key] = row.level;
            sources[key] = row.source;
          }
        });
        setEmployee((previous) => ({ ...previous, skills, sources }));
      } catch {
        setSaveError(
          `${err.message} Could not refresh saved levels; reconnect before retrying.`,
        );
      }
    } finally {
      setSavingSkills(false);
    }
  };

  /* ---- target role ---- */

  const saveTarget = async (key, sheetPicks = null) => {
    const nextId = key === "none" ? "" : String(key);
    setTargetSaving(true);
    try {
      const { data, error: failure } = await supabase
        .from("employees")
        .update({ target_role_id: nextId || null })
        .eq("id", currentUserId)
        .select("id,target_role_id")
        .single();
      if (failure) throw failure;

      // Stacks ticked in the role sheet are the selection the user just
      // made, so they win over whatever was stored for that role before.
      // appliedRoleRef is set first: hydration re-runs when targetId
      // changes and must not overwrite these with the older server row
      // (the persist effect then writes them straight back).
      const applied = nextId
        ? Object.entries(sheetPicks || {}).filter(
            ([, labels]) => Array.isArray(labels) && labels.length,
          )
        : [];
      if (applied.length) {
        const single = {};
        const multi = {};
        for (const [group, labels] of applied) {
          multi[group] = labels;
          single[group] = labels[0];
        }
        appliedRoleRef.current = nextId;
        setPlanSelection(single);
        setMultiPicks(multi);
      } else {
        appliedRoleRef.current = null;
        setPlanSelection(readPersistedSelection(currentUserId, nextId));
        setMultiPicks(readPersistedCompare(currentUserId, nextId));
      }
      setPlans([]);
      setPlansStale(true);
      onProfileUpdated?.(data);
    } catch (err) {
      pushToast("error", `Unable to save target role: ${err.message}`);
    } finally {
      setTargetSaving(false);
    }
  };

  /* ---- derived UI bits ---- */

  const skillCount = useMemo(
    () => Object.values(savedEffective).filter((v) => Number(v) > 0).length,
    [savedEffective],
  );

  const draftPreview = useMemo(() => {
    if (!graphData || !Object.keys(draftLevels).length) return null;
    // Cascade operates on GLOBAL leaf levels only (derived parents excluded).
    return previewBatchCascade(
      graphData.links,
      globalSkills,
      draftLevels,
      topoIndex,
    );
  }, [graphData, globalSkills, draftLevels, topoIndex]);

  /* Everything the employee is about to save: their own edits first, then
     the cascade effects the backend will apply on top of them. Shown in the
     confirmation dialog so nothing changes without the user seeing it. */
  const pendingChanges = useMemo(() => {
    if (!graphData || !dirtyCount) return [];
    const labelOf = (skill) => graphData.nodeById[skill]?.label || skill;
    const direct = Object.entries(draftLevels).map(([skill, level]) => ({
      skill,
      label: labelOf(skill),
      oldLevel: globalSkills[skill] || 0,
      newLevel: level,
      cascade: false,
    }));
    const aspectEdits = Object.entries(aspectDrafts).map(([key, level]) => {
      const [parent, aspect] = key.split("::");
      return {
        skill: key,
        label: `${labelOf(parent)} · ${labelOf(aspect)}`,
        oldLevel: contextualLevels[key] ?? 0,
        newLevel: level,
        cascade: false,
        isAspect: true,
      };
    });
    const effects = (draftPreview?.changes || []).map((change) => ({
      skill: change.skill,
      label: labelOf(change.skill),
      oldLevel: change.oldLevel,
      newLevel: change.newLevel,
      cascade: true,
    }));
    return [...direct, ...aspectEdits, ...effects];
  }, [
    graphData,
    dirtyCount,
    draftLevels,
    aspectDrafts,
    globalSkills,
    contextualLevels,
    draftPreview,
  ]);

  /* Drafts the backend will refuse: two edits whose prerequisites fight each
     other. Detected client-side (same rule as apply_batch_cascade) so the
     dialog can explain the conflict instead of a round-trip error. */
  const draftConflicts = useMemo(() => {
    if (!graphData) return [];
    return (draftPreview?.conflicts || []).map((conflict) => ({
      ...conflict,
      label: graphData.nodeById[conflict.skill]?.label || conflict.skill,
    }));
  }, [draftPreview, graphData]);

  /* ---- render ---- */

  if (graphError) {
    return (
      <main className="flex min-h-screen items-center justify-center p-6">
        <Notice kind="error" className="max-w-[520px]">
          Could not load your skills: {graphError}
        </Notice>
      </main>
    );
  }

  if (!graphData || (employeeLoading && !employee)) {
    return <PageLoading message="Loading your skill workspace…" />;
  }

  const handleSetTargetFromBrowser = (roleId) => {
    const picks = sheetPicksByRole[roleId] || null;
    closeTopSheet();
    saveTarget(roleId, picks);
    setTab("plan");
  };

  return (
    <div className="min-h-0 flex-1 relative overflow-y-auto bg-muted">
      <div className="mx-auto flex max-w-[1280px] flex-col gap-5 px-5 py-8 md:px-10 lg:flex-row lg:items-start lg:px-8">
        <main className="min-w-0 flex-1 space-y-5 pb-24">
          <PlanHeader
            roles={roles}
            targetId={targetId}
            savingTarget={targetSaving}
            onTargetChange={saveTarget}
            readiness={readiness}
            planIsSuggested={!compareStacks && !planMatched}
          />

          <WorkspaceTabs
            tabs={[
              { id: "plan", label: "My plan", icon: "graph" },
              {
                id: "roles",
                label: "Roles",
                icon: "role",
                count: roles.length,
              },
              {
                id: "skills",
                label: "My skills",
                icon: "strength",
                count: skillCount,
              },
            ]}
            active={tab}
            onChange={setTab}
          />

          {/* New-employee onboarding: a live checklist that ticks itself off
              as the three basics actually happen. */}
          {tab === "plan" && showChecklist && (
            <FirstSessionChecklist
              skillCount={skillCount}
              hasTargetRole={Boolean(targetId)}
              spotlightUsed={spotlightUsed}
              onGoProfile={() => navigate("/profile")}
              onGoRoles={() => setTab("roles")}
              onOpenSpotlight={onOpenSpotlight}
              onDismiss={dismissOnboarding}
            />
          )}

          {/* Keyed by tab so each panel re-runs its spring entrance. */}
          <motion.div
            key={tab}
            initial={{ opacity: 0, y: 18, scale: 0.99 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ type: "spring", stiffness: 380, damping: 32 }}
          >
            {tab === "plan" && (
              <div className="space-y-5">
                {!targetId ? (
                  <Card className="gap-2 py-4">
                    <CardHeader>
                      <CardTitle className="text-base">
                        Pick a target role to start your plan
                      </CardTitle>
                    </CardHeader>
                    <CardContent>
                      <EmptyState>
                        <strong>No target role selected</strong>
                        <span>
                          Choose one above, or compare all roles in the Roles
                          tab. You can still manage all your skills in the My
                          skills tab.
                        </span>
                      </EmptyState>
                    </CardContent>
                  </Card>
                ) : (
                  <>
                    {plansError && (
                      <Notice kind="error">
                        Could not load your learning plan: {plansError}
                      </Notice>
                    )}
                    {plansLoading && (
                      <Card className="gap-2 py-4">
                        <CardHeader>
                          <CardTitle className="text-base">
                            <span className="mr-2 inline-block h-2 w-2 animate-pulse rounded-full bg-primary align-middle" />
                            Loading your plan
                          </CardTitle>
                        </CardHeader>
                        <CardContent>
                          <div className="space-y-2">
                            <div className="h-8 w-3/4 animate-pulse rounded-md bg-muted" />
                            <div className="h-8 w-1/2 animate-pulse rounded-md bg-muted" />
                          </div>
                        </CardContent>
                      </Card>
                    )}
                    {!plansLoading && !plansError && !plans.length && (
                      <Notice kind="loading">
                        This role has no skill requirements yet. An
                        administrator can add them after uploading a job
                        description.
                      </Notice>
                    )}
                    {!plansLoading && role?.alternative_groups?.length > 0 && (
                      <Card
                        id="stack-choices"
                        className="gap-2 py-4 scroll-mt-4"
                      >
                        <CardHeader className="flex flex-row items-center justify-between gap-2">
                          <div className="min-w-0">
                            <CardTitle className="text-base">
                              Stack choices
                            </CardTitle>
                          </div>
                          <Checkbox
                            isSelected={compareStacks}
                            onChange={handleCompareToggle}
                            className="text-xs font-medium text-muted-foreground"
                          >
                            Enable multi-select
                          </Checkbox>
                        </CardHeader>
                        <CardContent>
                          <StackPicker
                            role={role}
                            plans={plans}
                            selection={
                              compareStacks ? multiPicks : planSelection
                            }
                            levels={employeeSkills}
                            graphData={graphData}
                            onSelect={handleStackSelect}
                          />
                        </CardContent>
                      </Card>
                    )}
                    <RequirementChecklist
                      graphData={graphData}
                      levels={employeeSkills}
                      roadmapNodes={roadmap.nodes}
                      draftLevels={draftLevels}
                      onSetLevel={handleSetLevel}
                      onOpen={openDetail}
                    />
                  </>
                )}
              </div>
            )}

            {tab === "roles" && (
              <RoleBrowser
                roles={roles}
                rolePlansByRole={rolePlansByRole}
                loading={rolePlansLoading}
                graphData={graphData}
                levels={employeeSkills}
                currentTargetId={targetId}
                onOpenRole={openRoleSheet}
              />
            )}

            {tab === "skills" && (
              <MySkillsSection
                graphData={graphData}
                employee={savedEmployee}
                draftLevels={draftLevels}
                contextualLevels={contextualLevels}
                aspectDrafts={aspectDrafts}
                onOpen={openDetail}
                onAddClick={() => setAddOpen(true)}
              />
            )}
          </motion.div>
        </main>

        {/* Persistent overview sidebar: OUTSIDE <main>, pinned under the
            navbar (sticky) with its own scroll on desktop, stacked above
            content on mobile. Never unmounts, detail sheets overlay above
            it and return here on close. */}
        <WorkspaceSidebar
          role={role}
          readiness={readiness}
          skillCount={skillCount}
          derivedCount={derivedCount}
          suggestions={sidebarSuggestions}
          draftCount={dirtyCount}
          onOpenSkill={openDetail}
          onAddSkill={() => setAddOpen(true)}
          onBrowseRoles={() => setTab("roles")}
        />
      </div>

      {/* Sticky draft bar: springs up from the bottom edge while a draft
          exists, and animates back down when saved or discarded. */}
      <AnimatePresence>
        {dirtyCount > 0 && (
          <motion.div
            key="save-bar"
            initial={{ y: 80, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 80, opacity: 0 }}
            transition={{ type: "spring", stiffness: 420, damping: 34 }}
            className="fixed inset-x-0 bottom-0 z-40 border-t bg-card/95 backdrop-blur"
          >
            <div className="mx-auto flex max-w-[1180px] flex-wrap items-center gap-3 px-5 py-3 md:px-10 lg:px-14">
              <div className="min-w-0 flex-1 text-sm">
                <strong>
                  {dirtyCount} unsaved change{dirtyCount === 1 ? "" : "s"}
                </strong>
                {draftPreview && draftPreview.changes.length > 0 && (
                  <span className="block text-xs text-muted-foreground">
                    Will also update:{" "}
                    {draftPreview.changes
                      .map((change) => {
                        const label =
                          graphData.nodeById[change.skill]?.label ||
                          change.skill;
                        return change.newLevel === 0
                          ? `remove ${label}`
                          : `${label} → L${change.newLevel}`;
                      })
                      .join(", ")}
                  </span>
                )}
                {saveError && (
                  <span role="alert" className="block text-xs text-destructive">
                    {saveError}
                  </span>
                )}
                {saveSummary && (
                  <span role="status" className="block text-xs text-chart-2">
                    {saveSummary}
                  </span>
                )}
              </div>
              <Button
                size="sm"
                onClick={() => setConfirmOpen(true)}
                disabled={savingSkills}
              >
                {savingSkills ? "Saving…" : "Review & save"}
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={discardSkillChanges}
                disabled={savingSkills}
              >
                Discard
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Save confirmation: itemizes every change about to be written,
          including prerequisite (cascade) effects, before anything persists.
          Conflicting drafts are detected client-side and block the save. */}
      <AlertDialog
        isOpen={confirmOpen}
        onOpenChange={(open) => !savingSkills && setConfirmOpen(open)}
      >
        <AlertDialogContent>
          <motion.div
            initial={{ opacity: 0, y: 14, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ type: "spring", stiffness: 420, damping: 30 }}
            className="grid gap-4"
          >
            <AlertDialogHeader>
              <AlertDialogTitle>Save these changes?</AlertDialogTitle>
              <AlertDialogDescription>
                {pendingChanges.length} skill level
                {pendingChanges.length === 1 ? "" : "s"} will be updated.
              </AlertDialogDescription>
            </AlertDialogHeader>
            {draftConflicts.length > 0 && (
              <div className="rounded-lg border border-destructive/50 bg-destructive/10 px-3 py-2.5 text-sm">
                <p className="font-semibold text-destructive">
                  Some changes conflict with each other
                </p>
                {draftConflicts.map((conflict) => (
                  <p key={conflict.skill} className="mt-1 text-xs">
                    <strong>{conflict.label}</strong>: you picked L
                    {conflict.requested}, but prerequisites require L
                    {conflict.final}. Adjust the levels, then save.
                  </p>
                ))}
              </div>
            )}
            <div className="max-h-[45vh] overflow-y-auto rounded-lg border">
              {pendingChanges.map((change) => {
                const removal = change.newLevel === 0;
                return (
                  <div
                    key={change.skill}
                    className="flex items-center justify-between gap-2 px-3 py-2 text-sm"
                  >
                    <div className="min-w-0">
                      <span className="block truncate font-medium">
                        {change.label}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {change.cascade
                          ? "prerequisite adjustment"
                          : removal
                            ? "you removed this skill"
                            : "you set this level"}
                      </span>
                    </div>
                    {removal ? (
                      <Badge variant="destructive">removed</Badge>
                    ) : (
                      <span className="shrink-0 font-semibold tabular-nums">
                        L{change.oldLevel} → L{change.newLevel}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
            <AlertDialogFooter>
              <AlertDialogCancel onPress={() => setConfirmOpen(false)}>
                Cancel
              </AlertDialogCancel>
              <AlertDialogAction
                className="bg-primary text-primary-foreground hover:bg-primary/90"
                isDisabled={savingSkills || draftConflicts.length > 0}
                onPress={() => {
                  setConfirmOpen(false);
                  saveSkillChanges();
                }}
              >
                Save changes
              </AlertDialogAction>
            </AlertDialogFooter>
          </motion.div>
        </AlertDialogContent>
      </AlertDialog>

      {/* Add-skill dialog renders BEFORE the sheets so a skill sheet opened
          from it stacks on top; closing the sheet returns to the dialog. */}
      <OnboardingTour
        isOpen={tourOpen}
        onOpenChange={setTourOpen}
        onComplete={finishTour}
      />
      <AddSkillDialog
        isOpen={addOpen}
        onOpenChange={setAddOpen}
        graphData={graphData}
        levels={{ ...employeeSkills, ...draftLevels }}
        onPick={handlePickSkill}
      />

      {topSheet?.type === "role" && (
        <RoleDetailSheet
          roleId={topSheet.id}
          exiting={sheetExiting}
          onClose={closeTopSheet}
          onBack={sheetStack.length > 1 ? popSheet : undefined}
          roles={roles}
          rolePlansByRole={rolePlansByRole}
          graphData={graphData}
          levels={employeeSkills}
          currentTargetId={targetId}
          onSetTarget={handleSetTargetFromBrowser}
          onOpenSkill={openDetail}
          settingTarget={targetSaving}
          session={session}
          picksByRole={sheetPicksByRole}
          multiSelect={sheetMultiSelect}
          onPick={handleSheetPick}
          onToggleMulti={handleSheetToggleMulti}
        />
      )}

      {topSheet?.type === "skill" && (
        <SkillDetailSheet
          skillId={topSheet.id}
          rootParentId={topSheet.rootParentId || null}
          exiting={sheetExiting}
          onClose={closeTopSheet}
          onBack={sheetStack.length > 1 ? popSheet : undefined}
          graphData={graphData}
          levels={employeeSkills}
          draftLevels={draftLevels}
          aspectDrafts={aspectDrafts}
          contextualLevels={previewContextual}
          sources={employee?.sources}
          targetName={role?.name}
          planNodes={roadmap.nodes}
          planLinks={roadmap.links}
          onSetLevel={handleSetLevel}
          onSetAspectLevel={handleSetAspectLevel}
          onOpenSkill={openDetail}
          session={session}
        />
      )}
    </div>
  );
}
