import { useCallback, useEffect, useState } from "react";
import { ThemeContext } from "./themeContext";

function getInitialTheme() {
  if (typeof window === "undefined") return "light";
  const stored = localStorage.getItem("theme");
  // Light is the platform default: an OS-level dark preference must not
  // flip the app before the user has explicitly chosen a theme.
  return stored === "dark" ? "dark" : "light";
}

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(getInitialTheme);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") root.classList.add("dark");
    else root.classList.remove("dark");
    localStorage.setItem("theme", theme);
  }, [theme]);

  const toggle = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const value = { theme, setTheme, toggle, isDark: theme === "dark" };
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}
