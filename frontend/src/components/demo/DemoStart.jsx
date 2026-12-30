import { useState } from "react";
import { Button } from "@/components/ui/button";
import Icon from "@/components/common/Icon";
import Notice from "@/components/common/Notice";
import { apiPost } from "../../api/client";
import { supabase } from "@/lib/supabaseClient";

const DEMOS = [
  {
    role: "employee",
    icon: "user",
    title: "Try it as an employee",
    text: "See your skills, what a target role needs, and what to learn next.",
  },
  {
    role: "lnd",
    icon: "chart",
    title: "Try it as the training team",
    text: "See skill gaps and priorities across 120 made-up employees.",
  },
];

/* Opens the app on a shared, made-up account. The server signs in and hands
   back a session, so no password ever reaches the browser. */
export default function DemoStart() {
  const [starting, setStarting] = useState("");
  const [error, setError] = useState("");

  const start = async (role) => {
    setStarting(role);
    setError("");
    try {
      const session = await apiPost("/demo/start", { role });
      const { error: sessionError } = await supabase.auth.setSession(session);
      if (sessionError) throw sessionError;
    } catch {
      setError("The demo could not start. Please try again in a moment.");
      setStarting("");
    }
  };

  return (
    <section aria-label="Try the demo" className="mb-6 grid gap-2.5">
      {DEMOS.map((demo) => (
        <Button
          key={demo.role}
          type="button"
          variant={demo.role === "employee" ? "default" : "outline"}
          className="h-auto w-full flex-col items-start gap-1 whitespace-normal px-4 py-3 text-left"
          disabled={Boolean(starting)}
          onClick={() => start(demo.role)}
        >
          <span className="flex items-center gap-2 text-base font-semibold">
            <Icon name={demo.icon} size={15} />
            {starting === demo.role ? "Opening the demo…" : demo.title}
          </span>
          <span className="text-sm font-normal">{demo.text}</span>
        </Button>
      ))}
      {error && <Notice kind="error">{error}</Notice>}
      <p className="text-xs text-muted-foreground">
        No account needed. The people are made up, and the demo resets each
        time it is opened.
      </p>
    </section>
  );
}
