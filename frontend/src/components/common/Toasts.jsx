import { Toaster } from "@/components/ui/sonner";

/* Single host for the app's toasts (sonner). Mount once, near the
   app root. */
export default function Toasts() {
  return <Toaster />;
}
