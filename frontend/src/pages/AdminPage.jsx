import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import usePageTitle from "../lib/usePageTitle";
import fetchAllRows from "../lib/fetchAllRows";
import BulkImport from "../components/admin/BulkImport";
import { Tabs, TabsContent } from "@/components/ui/tabs";
import WorkspaceTabs from "../components/development/WorkspaceTabs";
import { PageShell } from "../components/common/Toolbar";
import JdUpload from "../components/admin/JdUpload";
import RolesManagement from "../components/admin/RolesManagement";
import UsersManagement from "../components/admin/UsersManagement";
import LlmConfigManagement from "../components/admin/LlmConfigManagement";
import PlatformSettingsManagement from "../components/admin/PlatformSettingsManagement";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import LoadingState, { PageLoading } from "../components/common/LoadingState";
import { useToastMessages } from "../components/common/toast";
import SkillManagement from "../components/admin/SkillManagement";
import SkillGraphEditor from "../components/admin/SkillGraphEditor";
import RoleRequirementsEditor from "../components/admin/RoleRequirementsEditor";
import ForbiddenPage from "./ForbiddenPage";
import NotFoundPage from "./NotFoundPage";
import { supabase } from "../lib/supabaseClient";
import { apiGet, apiPost } from "../api/client";
import { cleanRole } from "../lib/text";

const USER_TYPES = ["employee", "lnd", "admin"];

const TABS = [
  ["users", "Users", "users"],
  ["roles", "Roles", "role"],
  ["skills", "Skills", "skill"],
  ["ai", "AI Models & Settings", "sparkles"],
];

export default function AdminPage({ profile, profileLoading, session }) {
  const { tab: tabParam } = useParams();
  const navigate = useNavigate();
  const TAB_IDS = TABS.map(([id]) => id);
  const activeTab = TAB_IDS.includes(tabParam) ? tabParam : "users";
  const activeTabLabel = TABS.find(([id]) => id === activeTab)?.[1];
  usePageTitle(activeTabLabel ? `Admin · ${activeTabLabel}` : "Admin");
  const setActiveTab = (next) => navigate(`/admin/${next}`);
  const [users, setUsers] = useState([]);
  const [roles, setRoles] = useState([]);
  // Auth ban state by user id (from the backend, which alone can read it).
  // Missing entries mean "unknown / active", actions surface errors.
  const [bannedById, setBannedById] = useState({});
  const [draftTypes, setDraftTypes] = useState({});
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  useToastMessages([
    ["error", error],
    ["success", success],
  ]);
  const [dataRevision, setDataRevision] = useState(0);

  // Spotlight deep-links here with ?search=<name> (e.g. "disable user
  // abebe"): pre-filter the directory so the person is already highlighted.
  // Read during render (not in an effect) so the first paint is already
  // filtered and a later ?search change re-syncs without a flash.
  const [searchParams] = useSearchParams();
  const searchParamQuery = searchParams.get("search") || "";
  const [userQuery, setUserQuery] = useState(searchParamQuery);
  const [syncedSearch, setSyncedSearch] = useState(searchParamQuery);
  if (searchParamQuery !== syncedSearch) {
    setSyncedSearch(searchParamQuery);
    if (searchParamQuery) setUserQuery(searchParamQuery);
  }
  const [userTypeFilter, setUserTypeFilter] = useState("all");
  const [userSort, setUserSort] = useState("name");
  const [roleQuery, setRoleQuery] = useState(() => {
    const storageKey = `admin-role-name:${session?.user?.id || ""}`;
    try {
      const name = sessionStorage.getItem(storageKey) || "";
      sessionStorage.removeItem(storageKey);
      sessionStorage.removeItem(`admin-role:${session?.user?.id || ""}`);
      return name;
    } catch {
      return "";
    }
  });
  const [roleStatusFilter, setRoleStatusFilter] = useState("all");
  const [roleSort, setRoleSort] = useState("name");
  const [createUserOpen, setCreateUserOpen] = useState(false);

  const isAdmin = profile?.user_type === "admin";

  const filteredUsers = useMemo(() => {
    const query = userQuery.trim().toLowerCase();
    let result = users.filter((user) => {
      if (userTypeFilter !== "all" && user.user_type !== userTypeFilter)
        return false;
      if (!query) return true;
      return [user.full_name, user.email].some((value) =>
        String(value || "")
          .toLowerCase()
          .includes(query),
      );
    });
    result = [...result].sort((a, b) => {
      if (userSort === "email") return a.email.localeCompare(b.email);
      if (userSort === "type") return a.user_type.localeCompare(b.user_type);
      return (a.full_name || a.email).localeCompare(b.full_name || b.email);
    });
    return result;
  }, [users, userQuery, userTypeFilter, userSort]);

  const filteredRoles = useMemo(() => {
    const query = roleQuery.trim().toLowerCase();
    let result = roles.filter((role) => {
      if (roleStatusFilter === "active" && !role.is_active) return false;
      if (roleStatusFilter === "inactive" && role.is_active) return false;
      if (!query) return true;
      return [role.name, role.role_key].some((value) =>
        String(value || "")
          .toLowerCase()
          .includes(query),
      );
    });
    result = [...result].sort((a, b) => {
      if (roleSort === "key") return a.role_key.localeCompare(b.role_key);
      if (roleSort === "status")
        return Number(b.is_active) - Number(a.is_active);
      return a.name.localeCompare(b.name);
    });
    return result;
  }, [roles, roleQuery, roleStatusFilter, roleSort]);

  useEffect(() => {
    if (!supabase || !isAdmin) return undefined;

    let active = true;
    const loadAdminData = async () => {
      const [usersResult, rolesResult, statusResult] = await Promise.all([
        // Paged to completion: a plain select stops at the server's row cap
        // and would silently hide every user/role past it from the table.
        fetchAllRows(() =>
          supabase
            .from("employees")
            .select("id, full_name, email, user_type", { count: "exact" })
            .order("full_name", { ascending: true }),
        ),
        fetchAllRows(() =>
          supabase
            .from("roles")
            .select("id, role_key, name, is_active, source_document_id", {
              count: "exact",
            })
            .order("name", { ascending: true }),
        ),
        // Best effort: ban state needs the backend (service-role key). A
        // down backend must not block the rest of the admin page.
        apiGet("/admin/users/auth-status", {
          accessToken: session?.access_token,
        }).catch(() => null),
      ]);

      if (!active) return;
      const messages = [];
      if (usersResult.error)
        messages.push(`Users: ${usersResult.error.message}`);
      if (rolesResult.error)
        messages.push(`Roles: ${rolesResult.error.message}`);
      setError(messages.join(" "));
      if (statusResult) {
        setBannedById(
          Object.fromEntries(
            Object.entries(statusResult.statuses || {}).map(([id, info]) => [
              id,
              Boolean(info?.banned),
            ]),
          ),
        );
      }

      const nextUsers = usersResult.data || [];
      setUsers(nextUsers);
      setDraftTypes(
        Object.fromEntries(nextUsers.map((user) => [user.id, user.user_type])),
      );
      setRoles((rolesResult.data || []).map(cleanRole));
      setLoading(false);
    };

    loadAdminData();
    return () => {
      active = false;
    };
  }, [isAdmin, dataRevision, session?.access_token]);

  const clearMessages = () => {
    setError("");
    setSuccess("");
  };

  const updateUserType = async (user) => {
    const nextType = draftTypes[user.id];
    if (!USER_TYPES.includes(nextType) || nextType === user.user_type) return;

    clearMessages();
    setBusyKey(`user:${user.id}`);
    const { data, error: updateError } = await supabase
      .from("employees")
      .update({ user_type: nextType })
      .eq("id", user.id)
      .select("id, full_name, email, user_type")
      .single();

    if (updateError) {
      setError(`Unable to update ${user.email}: ${updateError.message}`);
    } else {
      setUsers((current) =>
        current.map((item) => (item.id === data.id ? data : item)),
      );
      setSuccess(`${data.full_name || data.email} is now ${data.user_type}.`);
    }
    setBusyKey("");
  };

  const toggleBan = async (user) => {
    const banned = Boolean(bannedById[user.id]);
    clearMessages();
    setBusyKey(`ban:${user.id}`);
    try {
      const result = await apiPost(
        `/admin/users/${user.id}/${banned ? "unban" : "ban"}`,
        {},
        { accessToken: session?.access_token },
      );
      setBannedById((current) => ({
        ...current,
        [user.id]: Boolean(result?.banned),
      }));
      const name = user.full_name || user.email;
      setSuccess(
        result?.banned
          ? `${name} is deactivated and can no longer log in.`
          : `${name} is reactivated and can log in again.`,
      );
    } catch (requestError) {
      setError(
        `Unable to ${banned ? "reactivate" : "deactivate"} ${user.email}: ${requestError.message}`,
      );
    } finally {
      setBusyKey("");
    }
  };

  const toggleRole = async (role) => {
    clearMessages();
    setBusyKey(`role:${role.id}`);
    const { data, error: updateError } = await supabase
      .from("roles")
      .update({ is_active: !role.is_active })
      .eq("id", role.id)
      .select("id, role_key, name, is_active")
      .single();

    if (updateError) {
      setError(`Unable to update ${role.name}: ${updateError.message}`);
    } else {
      setRoles((current) =>
        current.map((item) => (item.id === data.id ? data : item)),
      );
      setSuccess(
        `${data.name} is now ${data.is_active ? "active" : "inactive"}.`,
      );
    }
    setBusyKey("");
  };

  const handleUserCreated = (created) => {
    setSuccess(
      `${created.email} was created as ${created.user_type}` +
        `${created.invited ? " and sent an invite" : ""}` +
        `${created.auto_confirmed ? " (confirmed, no email sent)" : ""}.`,
    );
    setDataRevision((current) => current + 1);
  };

  if (profileLoading) {
    return <PageLoading message="Checking administrator access…" />;
  }

  if (!isAdmin) {
    return <ForbiddenPage />;
  }

  if (tabParam && !TAB_IDS.includes(tabParam)) {
    return <NotFoundPage />;
  }

  return (
    <PageShell>
      <div className="mx-auto flex max-w-[1200px] flex-col gap-4">
        <Tabs
          selectedKey={activeTab}
          onSelectionChange={setActiveTab}
          aria-label="Admin sections"
        >
          <WorkspaceTabs
            tabs={TABS.map(([id, label, icon]) => ({ id, label, icon }))}
            active={activeTab}
            onChange={setActiveTab}
            className="w-full"
            label="Admin sections"
            rac
          />

          {loading ? (
            <LoadingState
              message="Loading management data…"
              centered
              className="py-16"
            />
          ) : (
            <>
              {/* Deeplinkable tabs, URL is /admin/:tab, content still lives here for data sharing. */}
              <TabsContent id="users">
                <UsersManagement
                  users={users}
                  filteredUsers={filteredUsers}
                  draftTypes={draftTypes}
                  setDraftTypes={setDraftTypes}
                  busyKey={busyKey}
                  query={userQuery}
                  onQuery={setUserQuery}
                  filter={userTypeFilter}
                  onFilter={setUserTypeFilter}
                  sort={userSort}
                  onSort={setUserSort}
                  onUpdateUserType={updateUserType}
                  clearMessages={clearMessages}
                  bannedById={bannedById}
                  currentUserId={profile?.id}
                  onToggleBan={toggleBan}
                  onCreateUser={() => setCreateUserOpen(true)}
                />
              </TabsContent>

              <TabsContent id="roles">
                <div className="flex flex-col gap-4">
                  <RolesManagement
                    roles={roles}
                    filteredRoles={filteredRoles}
                    busyKey={busyKey}
                    query={roleQuery}
                    onQuery={setRoleQuery}
                    filter={roleStatusFilter}
                    onFilter={setRoleStatusFilter}
                    sort={roleSort}
                    onSort={setRoleSort}
                    onToggleRole={toggleRole}
                  />
                  <RoleRequirementsEditor
                    session={session}
                    onRolesChanged={() => setDataRevision((current) => current + 1)}
                  />
                  <JdUpload
                    session={session}
                    onRolePublished={() => setDataRevision((current) => current + 1)}
                  />
                </div>
              </TabsContent>

              <TabsContent id="skills">
                <div className="flex flex-col gap-4">
                  <SkillManagement session={session} />
                  <SkillGraphEditor session={session} />
                  <BulkImport session={session} />
                </div>
              </TabsContent>

              <TabsContent id="ai">
                {/* AI config on top, platform settings below. */}
                <div className="flex flex-col gap-4">
                  <LlmConfigManagement session={session} />
                  <PlatformSettingsManagement session={session} />
                </div>
              </TabsContent>
            </>
          )}
        </Tabs>
      </div>

      {createUserOpen && (
        <CreateUserDialog
          accessToken={session?.access_token}
          onClose={() => setCreateUserOpen(false)}
          onCreated={(created) => {
            setCreateUserOpen(false);
            handleUserCreated(created);
          }}
        />
      )}
    </PageShell>
  );
}

function CreateUserDialog({ accessToken, onClose, onCreated }) {
  const [form, setForm] = useState({
    email: "",
    full_name: "",
    password: "",
    user_type: "employee",
    invite: true,
    auto_confirm: false,
  });
  const [saving, setSaving] = useState(false);
  const [localError, setLocalError] = useState("");

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setLocalError("");
    if (form.auto_confirm && !form.password) {
      setLocalError("Auto-confirm needs an initial password to be set.");
      setSaving(false);
      return;
    }
    try {
      const created = await apiPost(
        "/admin/users",
        {
          email: form.email.trim(),
          full_name: form.full_name.trim(),
          password: form.password || undefined,
          user_type: form.user_type,
          invite: form.invite,
          auto_confirm: form.auto_confirm,
          // Invite links must land on the confirm page: that is where the
          // invited user is asked to choose a password.
          redirect_to: form.invite
            ? `${window.location.origin}/auth/confirm`
            : undefined,
        },
        { accessToken },
      );
      onCreated(created);
    } catch (createError) {
      setLocalError(createError.message);
      setSaving(false);
    }
  };

  return (
    <DialogContent
      isOpen
      onOpenChange={(open) => !open && onClose()}
      className="max-w-[480px]"
    >
      <DialogHeader>
        <DialogTitle>Create user</DialogTitle>
      </DialogHeader>
      <form className="grid gap-3" onSubmit={submit}>
        <div className="grid gap-1.5">
          <Label htmlFor="create-user-email">Email</Label>
          <Input
            id="create-user-email"
            type="email"
            required
            value={form.email}
            onChange={(event) =>
              setForm((c) => ({ ...c, email: event.target.value }))
            }
            autoComplete="off"
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="create-user-name">Full name</Label>
          <Input
            id="create-user-name"
            value={form.full_name}
            onChange={(event) =>
              setForm((c) => ({ ...c, full_name: event.target.value }))
            }
            autoComplete="off"
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="create-user-type">User type</Label>
          <Select
            selectedKey={form.user_type}
            onSelectionChange={(key) =>
              setForm((c) => ({ ...c, user_type: key }))
            }
            aria-label="User type"
          >
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem id="employee">Employee</SelectItem>
              <SelectItem id="lnd">L&amp;D admin</SelectItem>
              <SelectItem id="admin">Platform admin</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="create-user-password">
            Initial password{" "}
            <span className="text-xs text-muted-foreground">
              (optional when inviting, required for auto-confirm)
            </span>
          </Label>
          <Input
            id="create-user-password"
            type="password"
            value={form.password}
            onChange={(event) =>
              setForm((c) => ({ ...c, password: event.target.value }))
            }
            autoComplete="new-password"
            minLength={8}
          />
        </div>
        <Checkbox
          isSelected={form.invite}
          isDisabled={form.auto_confirm}
          onChange={(next) =>
            setForm((c) => ({
              ...c,
              invite: next,
              // The two ways of creating an account are mutually exclusive:
              // one emails the user, the other must not.
              auto_confirm: next ? false : c.auto_confirm,
            }))
          }
        >
          <span className="text-sm">
            Send an invite email so the user can set their own password
          </span>
        </Checkbox>
        <Checkbox
          isSelected={form.auto_confirm}
          onChange={(next) =>
            setForm((c) => ({
              ...c,
              auto_confirm: next,
              invite: next ? false : c.invite,
            }))
          }
        >
          <span className="text-sm">
            Auto-confirm: activate the account immediately and send no email
            or invitation
          </span>
        </Checkbox>
        {localError && <p className="text-sm text-destructive">{localError}</p>}
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            disabled={saving}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={saving}>
            {saving ? "Creating…" : "Create user"}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
