import { useEffect } from "react";

/* Per-route document titles: the browser tab and history entries show where
   the user is ("My plan · Skill Management Platform") instead of the same
   generic title everywhere. Titles include the platform name so history
   dropdowns stay meaningful across sessions. */
const APP_NAME = "Skill Management Platform";

export default function usePageTitle(title) {
  useEffect(() => {
    document.title = title ? `${title} · ${APP_NAME}` : APP_NAME;
    return () => {
      document.title = APP_NAME;
    };
  }, [title]);
}
