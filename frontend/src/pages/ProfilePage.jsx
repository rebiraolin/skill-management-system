import Notice from "@/components/common/Notice";
import { useEffect, useState } from "react";
import usePageTitle from "../lib/usePageTitle";
import fetchAllRows from "../lib/fetchAllRows";
import { cleanRole } from "../lib/text";
import HighlightsSection from "../components/profile/HighlightsSection";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import LoadingState from "../components/common/LoadingState";
import { useToastMessages } from "../components/common/toast";
import Icon from "../components/common/Icon";
import CertificationsSection from "../components/profile/CertificationsSection";
import EducationSection from "../components/profile/EducationSection";
import ExperienceSection from "../components/profile/ExperienceSection";
import ResumeUpload from "../components/upload/ResumeUpload";
import { supabase } from "../lib/supabaseClient";
import { apiPost } from "../api/client";
import { pushToast } from "../components/common/toast";

const EMPTY_PROFILE = {
  full_name: "",
  bio: "",
  location: "",
  linkedin_url: "",
  target_role_id: "",
};

/* No resume at hand? Assess the structured profile itself (experience,
   education, certifications…) as skill evidence, saved with source
   'resume' exactly like a resume parse. Manually set levels are kept. */
function DeriveFromProfileCard({ session, onSkillsUpdated }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");

  const derive = async () => {
    if (busy) return;
    setBusy(true);
    setResult("");
    try {
      const res = await apiPost(
        "/analysis/derive-from-profile",
        {},
        { accessToken: session?.access_token },
      );
      const bits = [
        `${res.skills_added} skill${res.skills_added === 1 ? "" : "s"}`,
      ];
      if (res.aspects_added) {
        bits.push(
          `${res.aspects_added} aspect level${res.aspects_added === 1 ? "" : "s"}`,
        );
      }
      setResult(`Derived ${bits.join(" and ")} from your profile.`);
      pushToast("success", "Profile-derived skills saved.");
      onSkillsUpdated?.();
    } catch (err) {
      setResult(err.message || "Derivation failed.");
      pushToast("error", `Derivation failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="gap-2 py-4 lg:col-span-2">
      <CardHeader className="flex flex-row items-center justify-between gap-2 px-6">
        <CardTitle className="text-base">Skills from profile</CardTitle>
        <Button size="sm" onClick={derive} disabled={busy}>
          {busy ? "Deriving…" : "Derive skills from profile"}
        </Button>
      </CardHeader>
      <CardContent className="px-6">
        <p className="text-sm text-muted-foreground">
          Estimate skills based on current profile with AI.
        </p>
        {result && (
          <p role="status" className="mt-2 text-sm font-medium">
            {result}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export default function ProfilePage({
  session,
  onProfileUpdated,
  onSkillsUpdated,
}) {
  const [form, setForm] = useState(EMPTY_PROFILE);
  const [profileRefreshKey, setProfileRefreshKey] = useState(0);
  usePageTitle("My profile");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingTargetRole, setSavingTargetRole] = useState(false);
  const [roles, setRoles] = useState([]);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  useToastMessages([
    ["error", error],
    ["success", success],
  ]);

  const userId = session?.user?.id;
  // Current skill levels keyed by skill_key, for the resume-upload diff.
  const [skillLevels, setSkillLevels] = useState({});

  useEffect(() => {
    if (!supabase || !userId) return undefined;
    let active = true;
    supabase
      .from("employee_skills")
      .select("level, skills(skill_key)")
      .eq("employee_id", userId)
      .then(({ data }) => {
        if (!active || !data) return;
        const levels = {};
        data.forEach((row) => {
          const skill = Array.isArray(row.skills) ? row.skills[0] : row.skills;
          if (skill?.skill_key) levels[skill.skill_key] = row.level;
        });
        setSkillLevels(levels);
      });
    return () => {
      active = false;
    };
  }, [userId, profileRefreshKey]);

  useEffect(() => {
    if (!supabase || !userId) return undefined;

    let active = true;
    const loadProfile = async () => {
      setLoading(true);
      const [profileResult, rolesResult] = await Promise.all([
        supabase
          .from("employees")
          .select("full_name, bio, location, linkedin_url, target_role_id")
          .eq("id", userId)
          .single(),
        // Paged to completion: the target-role picker must list every active
        // role, not just the first page the server returns.
        fetchAllRows(() =>
          supabase
            .from("roles")
            .select("id, role_key, name", { count: "exact" })
            .eq("is_active", true)
            .order("name", { ascending: true }),
        ),
      ]);

      if (!active) return;
      if (profileResult.error) {
        setError(`Unable to load your profile: ${profileResult.error.message}`);
      } else {
        const data = profileResult.data;
        setForm({
          full_name: data.full_name || "",
          bio: data.bio || "",
          location: data.location || "",
          linkedin_url: data.linkedin_url || "",
          target_role_id: data.target_role_id || "",
        });
      }
      if (rolesResult.error) {
        setError((current) =>
          `${current} Unable to load active roles: ${rolesResult.error.message}`.trim(),
        );
      }
      setRoles((rolesResult.data || []).map(cleanRole));
      setLoading(false);
    };

    loadProfile();
    return () => {
      active = false;
    };
  }, [userId, profileRefreshKey]);

  const updateField = (field, value) => {
    setForm((current) => ({ ...current, [field]: value }));
    setError("");
    setSuccess("");
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!supabase || !userId) return;

    setSaving(true);
    setError("");
    setSuccess("");

    const payload = {
      full_name: form.full_name.trim(),
      bio: form.bio.trim() || null,
      location: form.location.trim() || null,
      linkedin_url: form.linkedin_url.trim() || null,
    };
    const { data, error: saveError } = await supabase
      .from("employees")
      .update(payload)
      .eq("id", userId)
      .select(
        "id, full_name, email, user_type, bio, location, linkedin_url, target_role_id",
      )
      .single();

    if (saveError) {
      setError(`Unable to save your profile: ${saveError.message}`);
    } else {
      setForm({
        full_name: data.full_name || "",
        bio: data.bio || "",
        location: data.location || "",
        linkedin_url: data.linkedin_url || "",
        target_role_id: data.target_role_id || "",
      });
      onProfileUpdated?.(data);
      setSuccess("Your profile has been saved.");
    }
    setSaving(false);
  };

  const updateTargetRole = async (nextValue) => {
    if (!supabase || !userId) return;

    const previousValue = form.target_role_id;
    setForm((current) => ({ ...current, target_role_id: nextValue }));
    setSavingTargetRole(true);
    setError("");
    setSuccess("");

    const { data, error: updateError } = await supabase
      .from("employees")
      .update({ target_role_id: nextValue || null })
      .eq("id", userId)
      .select(
        "id, full_name, email, user_type, bio, location, linkedin_url, target_role_id",
      )
      .single();

    if (updateError) {
      setForm((current) => ({ ...current, target_role_id: previousValue }));
      setError(`Unable to update your target role: ${updateError.message}`);
    } else {
      onProfileUpdated?.(data);
      const selectedRole = roles.find(
        (role) => role.id === data.target_role_id,
      );
      setSuccess(
        selectedRole
          ? `Target role set to ${selectedRole.name}.`
          : "Target role cleared.",
      );
    }
    setSavingTargetRole(false);
  };

  if (loading) {
    return (
      <div className="h-full w-full overflow-y-auto bg-muted px-5 py-12 md:px-10 lg:px-14">
        <div className="mx-auto max-w-[1480px]">
          <LoadingState
            message="Loading your profile…"
            centered
            className="py-16"
          />
        </div>
      </div>
    );
  }

  return (
    <main className="h-full w-full relative overflow-y-auto bg-muted px-5 py-8 pb-16 md:px-10 lg:px-14">
      <div className="mx-auto mt-3 grid max-w-[1480px] grid-cols-1 items-stretch gap-4 lg:grid-cols-2">
        <div className="lg:col-span-2 mb-5">
          {session?.user?.app_metadata?.public_demo ? (
            <Notice kind="info">
              Résumé upload is off in the public demo, because every visitor
              shares this account. In the full app, a résumé is read into a
              draft that the employee checks before anything is saved.
            </Notice>
          ) : (
            <ResumeUpload
              session={session}
              onSkillsUpdated={onSkillsUpdated}
              onProfileFilled={() =>
                setProfileRefreshKey((current) => current + 1)
              }
              currentLevels={skillLevels}
            />
          )}
        </div>

        {!session?.user?.app_metadata?.public_demo && (
          <div className="lg:col-span-2 mb-5">
            <DeriveFromProfileCard
              session={session}
              onSkillsUpdated={onSkillsUpdated}
            />
          </div>
        )}

        <Card className="gap-4 py-4 lg:col-span-2">
          <CardHeader className="px-6">
            <CardTitle className="text-base">Profile</CardTitle>
          </CardHeader>
          <CardContent className="px-6">
            <form className="grid gap-4 sm:grid-cols-2" onSubmit={handleSubmit}>
              <div className="grid gap-1.5">
                <Label htmlFor="profile-name">
                  <span className="inline-flex items-center gap-1.5">
                    <Icon name="user" size={12} /> Full name
                  </span>
                </Label>
                <Input
                  id="profile-name"
                  type="text"
                  value={form.full_name}
                  onChange={(event) =>
                    updateField("full_name", event.target.value)
                  }
                  autoComplete="name"
                  required
                />
              </div>

              <div className="grid gap-1.5">
                <Label htmlFor="profile-location">
                  <span className="inline-flex items-center gap-1.5">
                    <Icon name="location" size={12} /> Location
                  </span>
                </Label>
                <Input
                  id="profile-location"
                  type="text"
                  value={form.location}
                  onChange={(event) =>
                    updateField("location", event.target.value)
                  }
                  autoComplete="address-level2"
                  placeholder="City, Country"
                />
              </div>

              <div className="grid gap-1.5">
                <Label>
                  <span className="inline-flex items-center gap-1.5">
                    <Icon name="target" size={12} /> Target role{" "}
                    {savingTargetRole && (
                      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />{" "}
                        Saving…
                      </span>
                    )}
                  </span>
                </Label>
                <Select
                  selectedKey={form.target_role_id || "none"}
                  onSelectionChange={(key) =>
                    updateTargetRole(key === "none" ? "" : key)
                  }
                  isDisabled={savingTargetRole}
                  aria-label="Target role"
                >
                  <SelectTrigger>
                    <SelectValue>
                      {roles.find((role) => role.id === form.target_role_id)
                        ?.name ?? "No target role selected"}
                    </SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem id="none">No target role selected</SelectItem>
                    {roles.map((role) => (
                      <SelectItem key={role.id} id={role.id}>
                        {role.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="grid gap-1.5">
                <Label htmlFor="profile-linkedin">
                  <span className="inline-flex items-center gap-1.5">
                    <Icon name="link" size={12} /> LinkedIn URL
                  </span>
                </Label>
                <Input
                  id="profile-linkedin"
                  type="url"
                  value={form.linkedin_url}
                  onChange={(event) =>
                    updateField("linkedin_url", event.target.value)
                  }
                  placeholder="https://www.linkedin.com/in/your-name"
                />
              </div>

              <div className="grid gap-1.5 sm:col-span-2">
                <Label htmlFor="profile-bio">
                  <span className="inline-flex items-center gap-1.5">
                    <Icon name="bio" size={12} /> Bio
                  </span>
                </Label>
                <Textarea
                  id="profile-bio"
                  value={form.bio}
                  onChange={(event) => updateField("bio", event.target.value)}
                  rows={4}
                  placeholder="Describe your experience, interests, and development goals."
                />
              </div>

              <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
                <Button type="submit" disabled={saving}>
                  {saving ? (
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" />{" "}
                      Saving…
                    </span>
                  ) : (
                    <>
                      <Icon name="save" size={13} /> Save changes
                    </>
                  )}
                </Button>
                {saving && (
                  <span className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />{" "}
                    Saving your profile…
                  </span>
                )}
              </div>
            </form>
          </CardContent>
        </Card>

        <ExperienceSection userId={userId} refreshKey={profileRefreshKey} />
        <EducationSection userId={userId} refreshKey={profileRefreshKey} />
        <CertificationsSection userId={userId} refreshKey={profileRefreshKey} />
        <HighlightsSection userId={userId} refreshKey={profileRefreshKey} />
      </div>
    </main>
  );
}
