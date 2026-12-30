import { Link } from "react-router-dom";
import { buttonVariants } from "@/components/ui/button";
import Icon from "../components/common/Icon";

export default function ForbiddenPage() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-foreground px-6 py-16">
      <div className="w-full max-w-[640px] text-center">
        <div className="text-[clamp(80px,18vw,180px)] font-bold leading-none tracking-tight text-primary">
          403
        </div>
        <strong className="mt-5 inline-flex flex-wrap items-center justify-center gap-2 text-[22px] font-semibold tracking-tight text-background">
          <Icon name="lock" size={26} /> Forbidden
        </strong>
        <p className="mx-auto mt-3 max-w-[440px] text-sm leading-relaxed text-background/70">
          Your account does not have permission to view this page.
        </p>
        <Link to="/" className={buttonVariants({ className: "mt-7" })}>
          <Icon name="graph" size={13} /> Go Back
        </Link>
      </div>
    </main>
  );
}
