import { useState } from "react";
import { useNavigate } from "react-router-dom";
import Icon from "../common/Icon";
import { useToastMessages } from "../common/toast";
import { apiDelete, apiPost } from "../../api/client";

/* Floating demo-mode control: "Viewing as: Admin ▾".

   Only rendered for a REAL admin while the demo_mode platform setting is
   on (the backend tells us both), so it stays visible even when the admin
   is currently viewing as another role - that is what guarantees they can
   always escalate back, on any page, without re-authenticating. */

const CHOICES = [
  { id: "admin", label: "Admin" },
  { id: "lnd", label: "L&D admin" },
  { id: "employee", label: "Employee" },
];

export default function DemoViewAsBar({ session, demoState, onDemoState }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useToastMessages([["error", error]]);

  if (!demoState?.demo_mode || demoState?.real_user_type !== "admin") {
    return null;
  }

  const current = demoState.viewing_as || "admin";
  const currentLabel =
    CHOICES.find((choice) => choice.id === current)?.label || "Admin";

  const pick = async (id) => {
    setOpen(false);
    if (busy || id === current) return;
    setBusy(true);
    setError("");
    try {
      const accessToken = session?.access_token;
      const state =
        id === "admin"
          ? await apiDelete("/admin/demo/view-as", { accessToken })
          : await apiPost("/admin/demo/view-as", { user_type: id }, {
              accessToken,
            });
      onDemoState?.(state);
      // Land on the chosen role's home page so the swap is immediately
      // visible (the "/" route redirects per effective role).
      navigate("/");
    } catch (switchError) {
      setError(switchError.message || "Could not switch view.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {open && (
        <button
          type="button"
          aria-label="Close the demo view menu"
          className="fixed inset-0 z-[44] cursor-default"
          onClick={() => setOpen(false)}
        />
      )}
      <div className="fixed bottom-4 left-1/2 z-[45] -translate-x-1/2">
        <div className="relative">
          <button
            type="button"
            onClick={() => setOpen((value) => !value)}
            disabled={busy}
            aria-haspopup="menu"
            aria-expanded={open}
            title="Demo mode: view the platform as another user type"
            className="flex items-center gap-2 rounded-full border border-amber-500/60 bg-card px-3 py-1.5 text-xs font-medium shadow-lg transition-colors hover:bg-accent disabled:opacity-60"
          >
            <span
              className="inline-block h-2 w-2 rounded-full bg-amber-500"
              aria-hidden="true"
            />
            Viewing as:
            <strong className="capitalize">{busy ? "…" : currentLabel}</strong>
            <Icon name="chevronDown" size={13} />
          </button>
          {open && (
            <ul
              role="menu"
              aria-label="View as user type"
              className="absolute bottom-full left-1/2 mb-2 w-44 -translate-x-1/2 overflow-hidden rounded-md border bg-popover py-1 shadow-xl"
            >
              {CHOICES.map((choice) => (
                <li key={choice.id} role="none">
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={choice.id === current}
                    disabled={busy}
                    onClick={() => pick(choice.id)}
                    className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm transition-colors hover:bg-accent disabled:opacity-60"
                  >
                    <span className="flex w-3 justify-center">
                      {choice.id === current && (
                        <Icon name="check" size={13} />
                      )}
                    </span>
                    {choice.label}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </>
  );
}
