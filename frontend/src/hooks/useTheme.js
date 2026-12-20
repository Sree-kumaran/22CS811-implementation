import { useCallback, useEffect, useState } from "react";

export const THEME_STORAGE_KEY = "aqi-theme";

export function resolveInitialTheme(storedValue, prefersDark = false) {
  if (storedValue === "light" || storedValue === "dark") {
    return storedValue;
  }
  return prefersDark ? "dark" : "light";
}

function getInitialTheme() {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    const prefersDark =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches;
    return resolveInitialTheme(stored, prefersDark);
  } catch {
    return "light";
  }
}

export function useTheme() {
  const [theme, setTheme] = useState(getInitialTheme);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage quota or private-browsing write errors.
    }
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((current) => (current === "dark" ? "light" : "dark"));
  }, []);

  return { theme, toggleTheme };
}
