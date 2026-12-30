import { NavLink } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import Icon from "../common/Icon";
import ThemeToggle from "./ThemeToggle";

import logo from "../../assets/mmcy_logo_3.png";

const NAV_LINK_CLASS = ({ isActive }) =>
  `relative flex h-full items-center gap-1.5 border-b-2 px-1 text-sm font-medium transition-colors ${
    isActive
      ? "border-primary text-foreground"
      : "border-transparent text-muted-foreground hover:text-foreground"
  }`;

const userTypeLabels = {
  employee: "Employee",
  lnd: "L&D",
  admin: "admin",
};

export default function AppHeader({
  profile,
  session,
  onLogout,
  onOpenSpotlight,
}) {
  return (
    <nav className="shrink-0 border-b bg-card shadow-sm">
      <div className="flex items-stretch justify-between px-5">
        <div className="flex items-stretch gap-6">
          <NavLink
            to="/"
            aria-label="MMCY Talent Intelligence home"
            className="group mr-1 flex flex-col justify-center py-2"
          >
            <img className="w-46 h-auto" src={logo} alt="mmcy-logo" />
            {/*<small className="mt-1 text-[10px] font-medium uppercase tracking-[0.10em] text-muted-foreground">
              Skill Management Platform
            </small>*/}
          </NavLink>
          {profile?.user_type === "admin" ? (
            <>
              <NavLink to="/admin" className={NAV_LINK_CLASS}>
                <Icon name="admin" size={14} /> Admin
              </NavLink>
              <NavLink to="/test-pipeline" className={NAV_LINK_CLASS}>
                <Icon name="flask" size={14} /> LLM Pipeline Tester
              </NavLink>
            </>
          ) : profile?.user_type === "lnd" ? (
            <NavLink to="/lnd" className={NAV_LINK_CLASS}>
              <Icon name="chart" size={14} /> L&amp;D Analytics
            </NavLink>
          ) : (
            <>
              <NavLink to="/" className={NAV_LINK_CLASS}>
                <Icon name="overview" size={14} /> My Development
              </NavLink>
              <NavLink to="/profile" className={NAV_LINK_CLASS}>
                <Icon name="profile" size={14} /> Profile
              </NavLink>
              {/* The quiz needs an AI model, which the public demo does not have. */}
              {!session?.user?.app_metadata?.public_demo && (
                <NavLink to="/quiz" className={NAV_LINK_CLASS}>
                  <Icon name="flask" size={14} /> Skill Quiz
                  <Badge variant="warning" className="ml-0.5">
                    Beta
                  </Badge>
                </NavLink>
              )}
            </>
          )}
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden items-center gap-2 text-sm text-muted-foreground md:flex">
            {profile?.full_name || session?.user?.email}
            {profile?.user_type && (
              <Badge variant="secondary" className="capitalize">
                {userTypeLabels[profile.user_type] || profile.user_type}
              </Badge>
            )}
          </span>
          <Separator orientation="vertical" className="hidden h-16 md:block" />
          {onOpenSpotlight && (
            <Button
              variant="outline"
              size="sm"
              onClick={onOpenSpotlight}
              title="Find skills by intent (Ctrl/⌘ K, or / anywhere)"
              className="min-w-[12rem] justify-between px-3"
            >
              <span className="inline-flex items-center gap-2">
                <Icon name="sparkles" size={13} />
                <span className="hidden lg:inline">Spotlight…</span>
              </span>
              <kbd className="hidden rounded bg-muted px-1 font-sans text-[10px] font-bold text-muted-foreground lg:inline">
                /
              </kbd>
            </Button>
          )}
          <ThemeToggle />
          <Button variant="outline" size="sm" onClick={onLogout}>
            <Icon name="logout" size={13} /> Logout
          </Button>
        </div>
      </div>
    </nav>
  );
}
