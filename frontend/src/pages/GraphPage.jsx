import { useState } from "react";
import LndDashboard from "../components/lnd/LndDashboard";
import LndGraphOverlay from "../components/lnd/LndGraphOverlay";

/* L&D analytics host. Employees no longer reach this page, the skill graph
   for employees was replaced by the DevelopmentPage workspace; the D3 graph
   survives only as this dashboard's overlay. */
export default function GraphPage({ session }) {
  const [overlaySpec, setOverlaySpec] = useState(null);

  return (
    <>
      <LndDashboard
        session={session}
        onOpenGraph={(spec) => setOverlaySpec(spec)}
      />
      <LndGraphOverlay spec={overlaySpec} onClose={() => setOverlaySpec(null)} />
    </>
  );
}
